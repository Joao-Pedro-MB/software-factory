"""Reference implementation of bench/ideas/orders-pg/idea.md (standard library only), written from the brief.

There is no Postgres driver in the standard library, so this speaks the wire protocol itself (startup, trust authentication, the simple query
protocol, text results) over the socket directory named by PGHOST. It reads PGHOST, PGPORT, PGUSER and PGDATABASE; DATABASE_URL and
JDBC_DATABASE_URL are for programs that use a driver.

REF_BREAK=<name> makes it wrong in one way: lost_update, lower_wins, equal_replaces, local_day, no_backfill, not_idempotent,
partial_import, report_desc, no_schema_check, wrong_counts, unsorted_txn.
"""
import csv
import datetime
import os
import re
import socket
import struct
import sys

BREAK = os.environ.get("REF_BREAK", "")
HEADER4 = ["order_id", "version", "amount_cents", "placed_at"]
TS = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})")


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


class PGError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class PG:
    def __init__(self):
        host = os.environ.get("PGHOST", "")
        port = os.environ.get("PGPORT", "5432")
        user = os.environ.get("PGUSER", "app")
        db = os.environ.get("PGDATABASE", user)
        try:
            if host.startswith("/"):
                self.s = socket.socket(socket.AF_UNIX)
                self.s.connect(f"{host}/.s.PGSQL.{port}")
            else:
                self.s = socket.create_connection((host or "localhost", int(port)), timeout=5)
        except OSError as e:
            die(6, f"cannot connect to the database: {e}")
        body = struct.pack("!i", 196608) + b"".join(x.encode() + b"\0" for x in ("user", user, "database", db, "client_encoding", "UTF8")) + b"\0"
        self.s.sendall(struct.pack("!i", len(body) + 4) + body)
        while True:
            t, p = self.read()
            if t == b"R" and struct.unpack("!i", p[:4])[0] != 0:
                die(6, "the server wants an authentication this program does not speak")
            if t == b"E":
                die(6, "connection refused: " + self.error(p)[1])
            if t == b"Z":
                return

    def read(self):
        head = self.recv(5)
        n = struct.unpack("!i", head[1:])[0]
        return head[:1], self.recv(n - 4)

    def recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                die(6, "the connection to the database was lost")
            buf += chunk
        return buf

    @staticmethod
    def error(p):
        f = {}
        for part in p.split(b"\0"):
            if part:
                f[chr(part[0])] = part[1:].decode("utf-8", "replace")
        return f.get("C", ""), f.get("M", "")

    def query(self, sql):
        """(rows, command tag); rows are lists of str or None. Raises PGError (after the connection is ready again)."""
        data = sql.encode("utf-8") + b"\0"
        self.s.sendall(b"Q" + struct.pack("!i", len(data) + 4) + data)
        rows, tag, err = [], "", None
        while True:
            t, p = self.read()
            if t == b"D":
                n = struct.unpack("!h", p[:2])[0]
                pos, row = 2, []
                for _ in range(n):
                    ln = struct.unpack("!i", p[pos:pos + 4])[0]
                    pos += 4
                    if ln < 0:
                        row.append(None)
                    else:
                        row.append(p[pos:pos + ln].decode("utf-8"))
                        pos += ln
                rows.append(row)
            elif t == b"C":
                tag = p.rstrip(b"\0").decode()
            elif t == b"E":
                err = self.error(p)
            elif t == b"Z":
                if err:
                    raise PGError(*err)
                return rows, tag


def lit(s):
    return "'" + s.replace("'", "''") + "'"


def parse_ts(text):
    m = TS.fullmatch(text)
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    try:
        datetime.datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None
    if m.group(7) != "Z" and (int(m.group(7)[1:3]) > 23 or int(m.group(7)[4:6]) > 59):
        return None
    return text


def schema_version(pg):
    rows, _ = pg.query("SELECT to_regclass('schema_migrations') IS NOT NULL")
    if rows[0][0] != "t":
        return 0
    rows, _ = pg.query("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
    return int(rows[0][0])


def migrate(args):
    to, i = 2, 0
    while i < len(args):
        if args[i] == "--to" and i + 1 < len(args):
            if args[i + 1] not in ("1", "2"):
                die(2, "--to must be 1 or 2")
            to, i = int(args[i + 1]), i + 2
        else:
            die(2, f"usage error: {args[i]}")
    pg = PG()
    cur = schema_version(pg)
    if cur < 1 <= to:
        pg.query("BEGIN")
        pg.query("CREATE TABLE schema_migrations (version integer PRIMARY KEY)")
        pg.query("CREATE TABLE orders (order_id text PRIMARY KEY, version integer NOT NULL, amount_cents bigint NOT NULL, "
                 "placed_at timestamptz NOT NULL)")
        pg.query("INSERT INTO schema_migrations VALUES (1)")
        pg.query("COMMIT")
        cur = 1
    elif cur >= 1 and BREAK == "not_idempotent" and to >= 1:
        pg.query("CREATE TABLE orders (order_id text)")
    if cur < 2 <= to:
        pg.query("BEGIN")
        if BREAK == "no_backfill":
            pg.query("ALTER TABLE orders ADD COLUMN currency text")
        else:
            pg.query("ALTER TABLE orders ADD COLUMN currency text NOT NULL DEFAULT 'EUR'")
        pg.query("INSERT INTO schema_migrations VALUES (2)")
        pg.query("COMMIT")
        cur = 2
    print(f"schema version {cur}")


def read_rows(path):
    """(rows, problems): rows are (order_id, version, amount, placed_at, currency); problems are 'line n: reason'."""
    try:
        f = open(path, newline="", encoding="utf-8")
    except OSError as e:
        die(2, f"cannot read {path}: {e.strerror}")
    with f:
        reader = csv.reader(f)
        head = next(reader, None)
        if head not in (HEADER4, HEADER4 + ["currency"]):
            die(4, "line 1: bad header")
        has_cur = len(head) == 5
        rows, bad = [], []
        for row in reader:
            if not row:
                continue
            n = reader.line_num
            row = (row + [""] * 5)[:5 if has_cur else 4]
            why = None
            if any(not x for x in row):
                why = "missing field"
            elif not re.fullmatch(r"[0-9]{1,9}", row[1]) or int(row[1]) < 1:
                why = "bad version"
            elif not re.fullmatch(r"-?[0-9]{1,15}", row[2]):
                why = "bad amount"
            elif parse_ts(row[3]) is None:
                why = "bad timestamp"
            elif has_cur and not re.fullmatch(r"[A-Z]{3}", row[4]):
                why = "bad currency"
            if why:
                bad.append(f"line {n}: {why}")
            else:
                rows.append((row[0], int(row[1]), int(row[2]), row[3], row[4] if has_cur else "EUR"))
        return rows, bad, has_cur


def import_(args):
    if len(args) != 1 or args[0].startswith("--"):
        die(2, "usage: import FILE")
    rows, bad, has_cur = read_rows(args[0])
    if bad and BREAK != "partial_import":
        print("\n".join(bad), file=sys.stderr)
        sys.exit(4)
    pg = PG()   # with the partial_import break the valid rows are applied and committed before the file is refused
    ver = schema_version(pg)
    if BREAK != "no_schema_check" and (ver < 1 or (has_cur and ver < 2)):
        die(5, "the schema is too old: run migrate")
    best = {}
    for r in rows:
        if r[0] not in best or r[1] > best[r[0]][1]:
            best[r[0]] = r
    imported = 0
    cols = "order_id, version, amount_cents, placed_at" + (", currency" if ver >= 2 else "")

    def values(r):
        return "(" + ", ".join([lit(r[0]), str(r[1]), str(r[2]), lit(r[3])] + ([lit(r[4])] if ver >= 2 else [])) + ")"

    if BREAK in ("lost_update", "lower_wins", "equal_replaces"):
        # read, decide, write: no transaction, no lock order, one statement per row
        for r in (rows if BREAK == "lower_wins" else best.values()):
            old, _ = pg.query(f"SELECT version FROM orders WHERE order_id = {lit(r[0])}")
            if not old:
                pg.query(f"INSERT INTO orders ({cols}) VALUES {values(r)}")
                imported += 1
            elif BREAK == "lower_wins" or int(old[0][0]) < r[1] or (BREAK == "equal_replaces" and int(old[0][0]) <= r[1]):
                sets = "version = %d, amount_cents = %d, placed_at = %s" % (r[1], r[2], lit(r[3])) + (f", currency = {lit(r[4])}" if ver >= 2 else "")
                pg.query(f"UPDATE orders SET {sets} WHERE order_id = {lit(r[0])}")
                imported += 1
    else:
        ordered = sorted(best.values(), key=lambda r: r[0].encode())   # one lock order for every import: no deadlock between two
        step = 500
        if BREAK == "unsorted_txn":
            ordered, step = list(best.values()), 1   # the file's own order, one row at a time: two imports in opposite orders deadlock
        sets = "version = EXCLUDED.version, amount_cents = EXCLUDED.amount_cents, placed_at = EXCLUDED.placed_at" + \
               (", currency = EXCLUDED.currency" if ver >= 2 else "")
        pg.query("BEGIN")
        for k in range(0, len(ordered), step):
            batch = ordered[k:k + step]
            _, tag = pg.query(f"INSERT INTO orders ({cols}) VALUES {', '.join(values(r) for r in batch)} "
                              f"ON CONFLICT (order_id) DO UPDATE SET {sets} WHERE EXCLUDED.version > orders.version")
            imported += int(tag.split()[-1])
        pg.query("COMMIT")
    if BREAK == "partial_import" and bad:
        print("\n".join(bad), file=sys.stderr)
        sys.exit(4)
    ignored = len(rows) - imported
    if BREAK == "wrong_counts":
        ignored = 0
    print(f"imported={imported} ignored={ignored}")


def report(args):
    if args:
        die(2, "usage: report")
    pg = PG()
    if schema_version(pg) < 2:
        die(5, "the schema is too old: run migrate")
    day = "placed_at::date" if BREAK == "local_day" else "(placed_at AT TIME ZONE 'UTC')::date"
    order = 'currency COLLATE "C"' if BREAK != "report_desc" else 'currency COLLATE "C" DESC'
    order = ("1, " if BREAK != "report_desc" else "1 DESC, ") + order
    rows, _ = pg.query(f"SELECT to_char({day}, 'YYYY-MM-DD'), count(*), sum(amount_cents), currency FROM orders "
                       f"GROUP BY 1, 4 ORDER BY {order}")
    for d, n, s, cur in rows:
        print(f"{d} {n} {s} {cur if cur is not None else ''}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("migrate", "import", "report"):
        die(2, "usage: orders migrate|import|report ...")
    {"migrate": migrate, "import": import_, "report": report}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
