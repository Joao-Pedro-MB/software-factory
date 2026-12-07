"""Reference implementation of bench/ideas/inventory/idea.md (standard library only), written from the brief.

REF_BREAK=<name> makes it wrong in one way: dup, dup_overwrite, partial, asof_exclusive, no_tiebreak, negative_every, pair_by_ref,
same_wh_missing, export_unsorted, text_time, exit0.
"""
import csv
import datetime
import io
import os
import re
import sqlite3
import sys

BREAK = os.environ.get("REF_BREAK", "")
HEADER = ["movement_id", "sku", "warehouse", "kind", "quantity", "occurred_at", "transfer_ref"]
KINDS = {"RECEIPT": 1, "SHIPMENT": -1, "TRANSFER_OUT": -1, "TRANSFER_IN": 1, "ADJUSTMENT": 1}
TS = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})")
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def parse_ts(text):
    m = TS.fullmatch(text)
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    try:
        dt = datetime.datetime(y, mo, d, h, mi, s, tzinfo=datetime.timezone.utc)
    except ValueError:
        return None
    off, zone = 0, m.group(7)
    if zone != "Z":
        oh, om = int(zone[1:3]), int(zone[4:6])
        if oh > 23 or om > 59:
            return None
        off = (oh * 3600 + om * 60) * (1 if zone[0] == "+" else -1)
    return int((dt - EPOCH).total_seconds()) - off


def fmt(t):
    return (EPOCH + datetime.timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    pk = "" if BREAK == "dup" else " PRIMARY KEY"
    db.execute(f"CREATE TABLE IF NOT EXISTS mv (movement_id TEXT{pk}, sku TEXT, warehouse TEXT, kind TEXT, qty INTEGER, at INTEGER, "
               "at_text TEXT, ref TEXT)")
    return db


def validate(row):
    def get(i):
        return row[i] if i < len(row) else ""
    for i in range(3):
        if not get(i):
            return None, f"missing field {HEADER[i]}"
    kind = get(3)
    if not kind:
        return None, "missing field kind"
    if kind not in KINDS:
        return None, "unknown kind"
    q = get(4)
    if not q:
        return None, "missing field quantity"
    pat = r"-?[0-9]{1,9}" if kind == "ADJUSTMENT" else r"[0-9]{1,9}"
    if not re.fullmatch(pat, q) or int(q) == 0:
        return None, "bad quantity"
    if not get(5):
        return None, "missing field occurred_at"
    t = parse_ts(get(5))
    if t is None:
        return None, "bad instant"
    if kind.startswith("TRANSFER") and not get(6):
        return None, "missing field transfer_ref"
    return (get(0), get(1), get(2), kind, int(q), t, get(5), get(6) if kind.startswith("TRANSFER") else ""), None


def load(args):
    opts, rest = options(args, {"--db"})
    if len(rest) != 1:
        die(2, "usage: load FILE.csv")
    try:
        f = open(rest[0], newline="", encoding="utf-8")
    except OSError as e:
        die(2, f"cannot read {rest[0]}: {e.strerror}")
    db = connect(opts.get("--db", "inventory.db"))
    bad, loaded, dups = [], 0, 0
    with f:
        reader = csv.reader(f)
        if next(reader, None) != HEADER:
            die(4, "line 1: bad header")
        db.execute("BEGIN")
        for row in reader:
            if not row:
                continue
            mv, why = validate(row)
            if why:
                bad.append(f"line {reader.line_num}: {why}")
                continue
            if bad and BREAK != "partial":
                continue
            old = db.execute("SELECT 1 FROM mv WHERE movement_id=?", (mv[0],)).fetchone()
            if old is None or BREAK == "dup":
                db.execute("INSERT INTO mv VALUES (?,?,?,?,?,?,?,?)", mv)
                loaded += 1
            else:
                dups += 1
                if BREAK == "dup_overwrite":
                    db.execute("UPDATE mv SET sku=?, warehouse=?, kind=?, qty=?, at=?, at_text=?, ref=? WHERE movement_id=?", mv[1:] + (mv[0],))
    if bad and BREAK != "partial":
        db.execute("ROLLBACK")
    else:
        db.execute("COMMIT")
    if bad:
        print("\n".join(bad), file=sys.stderr)
        sys.exit(4 if BREAK != "exit0" else 0)
    print(f"loaded={loaded} duplicates={dups}")


def at_key():
    return "at_text" if BREAK == "text_time" else "at"


def level_rows(db, as_of=None):
    sql = "SELECT sku, warehouse, kind, qty FROM mv"
    par = []
    if as_of is not None:
        sql += f" WHERE at {'<' if BREAK == 'asof_exclusive' else '<='} ?"
        par.append(as_of)
    totals = {}
    for sku, wh, kind, q in db.execute(sql, par):
        eff = q if kind == "ADJUSTMENT" else KINDS[kind] * q
        totals[(sku.encode(), wh.encode(), sku, wh)] = totals.get((sku.encode(), wh.encode(), sku, wh), 0) + eff
    return [(k[2], k[3], v) for k, v in sorted(totals.items())]


def csv_line(fields):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(fields)
    return buf.getvalue()


def levels(args):
    opts, rest = options(args, {"--db", "--as-of"})
    if rest:
        die(2, "usage: levels [--as-of INSTANT]")
    as_of = None
    if "--as-of" in opts:
        as_of = parse_ts(opts["--as-of"])
        if as_of is None:
            die(2, "--as-of is not an instant")
    db = connect(opts.get("--db", "inventory.db"))
    for sku, wh, q in level_rows(db, as_of):
        print(f"{sku}\t{wh}\t{q}")


def export(args):
    opts, rest = options(args, {"--db", "--out"}, ("--out",))
    if rest:
        die(2, "usage: export --out FILE.csv")
    db = connect(opts.get("--db", "inventory.db"))
    rows = level_rows(db)
    if BREAK == "export_unsorted":
        rows = rows[::-1]
    try:
        with open(opts["--out"], "w", newline="", encoding="utf-8") as f:
            f.write(csv_line(["sku", "warehouse", "quantity"]))
            for r in rows:
                f.write(csv_line(r))
    except OSError as e:
        die(2, f"cannot write {opts['--out']}: {e.strerror}")


def anomalies(args):
    opts, rest = options(args, {"--db"})
    if rest:
        die(2, "usage: anomalies")
    db = connect(opts.get("--db", "inventory.db"))
    neg, outs, ins = [], [], []
    order = f"sku, warehouse, {at_key()}, movement_id"
    if BREAK == "no_tiebreak":
        order = f"sku, warehouse, {at_key()}, rowid"
    level, key = 0, None
    for mid, sku, wh, kind, q, at, ref in db.execute(f"SELECT movement_id, sku, warehouse, kind, qty, at, ref FROM mv ORDER BY {order}"):
        if (sku, wh) != key:
            key, level = (sku, wh), 0
        before = level
        level += q if kind == "ADJUSTMENT" else KINDS[kind] * q
        if level < 0 and (before >= 0 or BREAK == "negative_every"):
            neg.append((sku.encode(), wh.encode(), at, mid.encode(), sku, wh, fmt(at), mid, level))
        if kind == "TRANSFER_OUT":
            outs.append((ref, sku, q, at, mid, wh))
        elif kind == "TRANSFER_IN":
            ins.append((ref, sku, q, at, mid, wh))
    lines = [("NEGATIVE_STOCK", "\t".join(str(x) for x in (r[4], r[5], r[6], r[7], r[8]))) for r in sorted(neg)]

    def group(items):
        g = {}
        for it in items:
            k = (it[0], it[1], it[2]) if BREAK != "pair_by_ref" else (it[0],)
            g.setdefault(k, []).append(it)
        for v in g.values():
            v.sort(key=lambda it: (it[3], it[4].encode()))
        return g
    go, gi = group(outs), group(ins)
    uo, ui, same = [], [], []
    for k in set(go) | set(gi):
        o, i = go.get(k, []), gi.get(k, [])
        n = min(len(o), len(i))
        uo += o[n:]
        ui += i[n:]
        for a, b in zip(o[:n], i[:n]):
            if a[5] == b[5] and BREAK != "same_wh_missing":
                same.append((a[0], a[1], a[2], a[5]))

    def un(items, kind):
        items = sorted(items, key=lambda it: (it[0].encode(), it[1].encode(), it[2], it[4].encode()))
        return [(kind, f"{it[0]}\t{it[1]}\t{it[2]}\t{it[4]}") for it in items]
    lines += un(uo, "UNMATCHED_TRANSFER_OUT") + un(ui, "UNMATCHED_TRANSFER_IN")
    same.sort(key=lambda s: (s[0].encode(), s[1].encode(), s[2], s[3].encode()))
    lines += [("SAME_WAREHOUSE_TRANSFER", "\t".join(str(x) for x in s)) for s in same]
    for kind, rest_ in lines:
        print(f"{kind}\t{rest_}")
    if lines and BREAK != "exit0":
        sys.exit(1)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("load", "levels", "anomalies", "export"):
        die(2, "usage: inventory load|levels|anomalies|export ...")
    {"load": load, "levels": levels, "anomalies": anomalies, "export": export}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
