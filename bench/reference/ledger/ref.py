"""Reference implementation of bench/ideas/ledger/idea.md (standard library only), written from the brief.

It exists to prove that scenarios.json can be satisfied, and, with REF_BREAK=<name>, that a scenario fails when the program is wrong in
one realistic way. Breaks: dup, float, partial, overwrite, asof_exclusive, daily_gaps, daily_open, header_line, lenient_date, exit0, int64.
"""
import csv
import datetime
import os
import re
import sqlite3
import sys

BREAK = os.environ.get("REF_BREAK", "")
HEADER = ["txn_id", "account", "booked_on", "amount", "currency", "description"]
CURRENCIES = {"EUR", "USD", "GBP", "BRL", "JPY"}
AMOUNT = re.compile(r"[+-]?[0-9]{1,15}(\.[0-9]{1,2})?")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def cents(text):
    if BREAK == "float":
        return round(float(text) * 100)
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("+-")
    whole, _, frac = text.partition(".")
    return sign * (int(whole) * 100 + int((frac + "00")[:2]))


def money(c):
    s = "-" if c < 0 else ""
    c = abs(c)
    if BREAK == "float":
        return f"{s}{c / 100:.2f}"
    return f"{s}{c // 100}.{c % 100:02d}"


def parse_date(text):
    if BREAK != "lenient_date" and not DATE.fullmatch(text):
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None if BREAK != "lenient_date" else datetime.date(2000, 1, 1)


def options(args, known, required=()):
    opts, rest, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if a not in known or i + 1 >= len(args):
                die(2, f"usage error: {a}")
            opts[a] = args[i + 1]
            i += 2
        else:
            rest.append(a)
            i += 1
    for r in required:
        if r not in opts:
            die(2, f"usage error: {r} is required")
    return opts, rest


def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    if BREAK == "dup":
        db.execute("CREATE TABLE IF NOT EXISTS txn (txn_id TEXT, account TEXT, booked_on TEXT, cents INTEGER, currency TEXT, description TEXT)")
    else:
        db.execute("CREATE TABLE IF NOT EXISTS txn (txn_id TEXT PRIMARY KEY, account TEXT, booked_on TEXT, cents INTEGER, currency TEXT, description TEXT)")
    return db


def validate(row):
    names = HEADER
    for i, name in enumerate(names[:5]):
        value = row[i] if i < len(row) else ""
        if not value:
            return f"missing field {name}"
        if name == "booked_on" and parse_date(value) is None:
            return "bad date"
        if name == "amount" and not AMOUNT.fullmatch(value):
            return "bad amount"
        if name == "currency" and value not in CURRENCIES:
            return "unknown currency"
    if len(row) < 6:
        return "missing field description"
    return None


def load(args):
    opts, rest = options(args, {"--db"})
    if len(rest) != 1:
        die(2, "usage: load FILE.csv")
    try:
        f = open(rest[0], newline="", encoding="utf-8")
    except OSError as e:
        die(2, f"cannot read {rest[0]}: {e.strerror}")
    db = connect(opts.get("--db", "ledger.db"))
    bad, conflicts, loaded, dups = [], [], 0, 0
    with f:
        reader = csv.reader(f)
        first = next(reader, None)
        if first != HEADER:
            die(4, "line 1: bad header")
        db.execute("BEGIN")
        for row in reader:
            n = reader.line_num + (0 if BREAK != "header_line" else -1)
            if not row:
                continue
            why = validate(row)
            if why:
                bad.append(f"line {n}: {why}")
                continue
            if bad and BREAK != "partial":
                continue
            txn_id, account, booked_on, amount, currency, description = row[:6]
            c = cents(amount)
            old = db.execute("SELECT account, booked_on, cents, currency, description FROM txn WHERE txn_id=?", (txn_id,)).fetchone()
            if old is None or BREAK == "dup":
                db.execute("INSERT INTO txn VALUES (?,?,?,?,?,?)", (txn_id, account, booked_on, c, currency, description))
                loaded += 1
            elif old == (account, booked_on, c, currency, description):
                dups += 1
            elif BREAK == "overwrite":
                db.execute("UPDATE txn SET account=?, booked_on=?, cents=?, currency=?, description=? WHERE txn_id=?",
                           (account, booked_on, c, currency, description, txn_id))
                loaded += 1
            else:
                conflicts.append(f"line {n}: conflict {txn_id}")
    if (bad or conflicts) and BREAK != "partial":
        db.execute("ROLLBACK")
    else:
        db.execute("COMMIT")
    if bad:
        print("\n".join(bad), file=sys.stderr)
        sys.exit(4 if BREAK != "exit0" else 0)
    if conflicts:
        print("\n".join(conflicts), file=sys.stderr)
        sys.exit(3 if BREAK != "exit0" else 0)
    print(f"loaded={loaded} duplicates={dups}")


def balance(args):
    opts, rest = options(args, {"--db", "--as-of", "--account"})
    if rest:
        die(2, "usage: balance [--as-of DATE] [--account A]")
    db = connect(opts.get("--db", "ledger.db"))
    sql, par = "SELECT account, currency, cents FROM txn", []   # summed below in Python integers: SQLite's SUM overflows past 2**63 cents
    where = []
    if "--as-of" in opts:
        if parse_date(opts["--as-of"]) is None:
            die(2, "bad date: --as-of")
        where.append("booked_on < ?" if BREAK == "asof_exclusive" else "booked_on <= ?")
        par.append(opts["--as-of"])
    if "--account" in opts:
        where.append("account = ?")
        par.append(opts["--account"])
    if where:
        sql += " WHERE " + " AND ".join(where)
    totals = {}
    for account, currency, c in db.execute(sql, par):
        totals[(account, currency)] = totals.get((account, currency), 0) + c
    for (account, currency), total in sorted(totals.items(), key=lambda kv: (kv[0][0].encode(), kv[0][1].encode())):
        if BREAK == "int64" and abs(total) >= 2 ** 63:   # a build that keeps cents in a 64-bit integer
            die(1, "integer overflow")
        print(f"{account}\t{currency}\t{money(total)}")


def daily(args):
    opts, rest = options(args, {"--db", "--account", "--from", "--to"}, ("--account", "--from", "--to"))
    if rest:
        die(2, "usage: daily --account A --from DATE --to DATE")
    d0, d1 = parse_date(opts["--from"]), parse_date(opts["--to"])
    if d0 is None or d1 is None:
        die(2, "bad date")
    if d0 > d1:
        die(2, "--from is after --to")
    db = connect(opts.get("--db", "ledger.db"))
    acct = opts["--account"]
    currencies = [r[0] for r in db.execute("SELECT DISTINCT currency FROM txn WHERE account=? AND booked_on <= ? ORDER BY currency",
                                           (acct, d1.isoformat()))]
    per_day = {}
    for day, cur, c in db.execute("SELECT booked_on, currency, cents FROM txn WHERE account=? AND booked_on >= ? AND booked_on <= ?",
                                  (acct, d0.isoformat(), d1.isoformat())):
        per_day[(day, cur)] = per_day.get((day, cur), 0) + c
    running = {cur: 0 for cur in currencies}
    if BREAK != "daily_open":
        for cur, c in db.execute("SELECT currency, cents FROM txn WHERE account=? AND booked_on < ?", (acct, d0.isoformat())):
            running[cur] = running.get(cur, 0) + c
    out = []
    day = d0
    while day <= d1:
        for cur in currencies:
            net = per_day.get((day.isoformat(), cur), 0)
            running[cur] += net
            if net == 0 and (day.isoformat(), cur) not in per_day and BREAK == "daily_gaps":
                continue
            out.append(f"{day.isoformat()}\t{cur}\t{money(net)}\t{money(running[cur])}")
        day += datetime.timedelta(days=1)
    if out:
        print("\n".join(out))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("load", "balance", "daily"):
        die(2, "usage: ledger load|balance|daily ...")
    {"load": load, "balance": balance, "daily": daily}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
