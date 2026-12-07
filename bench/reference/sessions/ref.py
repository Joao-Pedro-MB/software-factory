"""Reference implementation of bench/ideas/sessions/idea.md (standard library only), written from the brief.

REF_BREAK=<name> makes it wrong in one way: first_copy, gap_ge, arrival_order, tz_naive, no_reject_file, abort_on_reject, tie_rowid,
median_mean, p95_interp, dup_ingested, csv_always_quote, accept_fraction.
"""
import csv
import datetime
import io
import json
import os
import re
import sqlite3
import sys

BREAK = os.environ.get("REF_BREAK", "")
TS = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})")
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def options(args, known):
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
    if "--store" not in opts:
        die(2, "usage error: --store is required")
    return opts, rest


def parse_ts(text):
    if BREAK == "accept_fraction":
        text = re.sub(r"\.\d+(?=Z|[+-]\d\d:\d\d$)", "", text)
    m = TS.fullmatch(text)
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    zone = m.group(7)
    try:
        dt = datetime.datetime(y, mo, d, h, mi, s, tzinfo=datetime.timezone.utc)
    except ValueError:
        return None
    off = 0
    if zone != "Z":
        oh, om = int(zone[1:3]), int(zone[4:6])
        if oh > 23 or om > 59:
            return None
        off = (oh * 3600 + om * 60) * (1 if zone[0] == "+" else -1)
    if BREAK == "tz_naive":
        off = 0
    return int((dt - EPOCH).total_seconds()) - off


def fmt(t):
    return (EPOCH + datetime.timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%SZ")


def open_store(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS ev (event_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, ts INTEGER NOT NULL, url TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v INTEGER)")
    db.execute("INSERT OR IGNORE INTO meta VALUES ('rejects', 0)")
    return db


def validate(line):
    try:
        obj = json.loads(line)
    except ValueError:
        return None, "invalid json"
    if not isinstance(obj, dict):
        return None, "invalid json"
    for name in ("event_id", "user_id", "ts", "url"):
        v = obj.get(name)
        if not isinstance(v, str) or not v:
            return None, f"missing field {name}"
    t = parse_ts(obj["ts"])
    if t is None:
        return None, "bad timestamp"
    return (obj["event_id"], obj["user_id"], t, obj["url"]), None


def ingest(args):
    opts, rest = options(args, {"--store", "--rejects"})
    if len(rest) != 1:
        die(2, "usage: ingest FILE.jsonl --store PATH")
    try:
        f = open(rest[0], "rb")
    except OSError as e:
        die(2, f"cannot read {rest[0]}: {e.strerror}")
    db = open_store(opts["--store"])
    rejects_path = opts.get("--rejects", opts["--store"] + ".rejects")
    new = dup = rej = 0
    rej_lines = []
    db.execute("BEGIN")
    with f:
        for n, raw in enumerate(f, 1):
            line = raw.decode("utf-8", errors="replace")
            if not line.strip():
                continue
            ev, why = validate(line)
            if why:
                rej += 1
                rej_lines.append(f"line {n}: {why}\n")
                if BREAK == "abort_on_reject":
                    break
                continue
            eid, uid, ts, url = ev
            old = db.execute("SELECT user_id, ts, url FROM ev WHERE event_id=?", (eid,)).fetchone()
            if old is None:
                db.execute("INSERT INTO ev VALUES (?,?,?,?)", ev)
                new += 1
                continue
            dup += 1
            if BREAK == "dup_ingested":
                new, dup = new + 1, dup - 1
            better = (ts, uid.encode(), url.encode()) < (old[1], old[0].encode(), old[2].encode())
            if BREAK == "first_copy":
                better = False
            if better:
                db.execute("UPDATE ev SET user_id=?, ts=?, url=? WHERE event_id=?", (uid, ts, url, eid))
    db.execute("UPDATE meta SET v = v + ? WHERE k='rejects'", (rej,))
    db.execute("COMMIT")
    if rej_lines and BREAK != "no_reject_file":
        with open(rejects_path, "a", encoding="utf-8") as r:
            r.writelines(rej_lines)
    print(f"ingested={new} duplicates={dup} rejected={rej}")


def sessions(db, gap):
    """(user, start, end, count, first_url, last_url) per session, in user then start order."""
    order = "user_id, ts, event_id"
    if BREAK == "arrival_order":
        order = "user_id, rowid"
    if BREAK == "tie_rowid":
        order = "user_id, ts, rowid"
    cur, out = None, []
    for uid, ts, url in db.execute(f"SELECT user_id, ts, url FROM ev ORDER BY {order}"):
        close = cur is not None and cur[0] == uid and (ts - cur[2] >= gap if BREAK == "gap_ge" else ts - cur[2] > gap)
        if cur is not None and (cur[0] != uid or close):
            out.append(cur)
            cur = None
        if cur is None:
            cur = [uid, ts, ts, 1, url, url]
        else:
            cur[2], cur[3], cur[5] = ts, cur[3] + 1, url
    if cur is not None:
        out.append(cur)
    out.sort(key=lambda s: (s[0].encode(), s[1]))
    return out


def gap_of(opts):
    g = opts.get("--gap", "1800")
    if not re.fullmatch(r"[0-9]+", g) or int(g) < 1:
        die(2, "--gap must be a positive integer")
    return int(g)


def report(args):
    opts, rest = options(args, {"--store", "--gap", "--format"})
    if rest:
        die(2, "usage: report --store PATH")
    gap = gap_of(opts)
    form = opts.get("--format", "csv")
    if form not in ("csv", "json"):
        die(2, "--format must be csv or json")
    db = open_store(opts["--store"])
    ss = sessions(db, gap)
    if form == "json":
        print(json.dumps([{"user_id": s[0], "start": fmt(s[1]), "end": fmt(s[2]), "events": s[3], "first_url": s[4], "last_url": s[5]}
                          for s in ss], ensure_ascii=False))
        return
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_ALL if BREAK == "csv_always_quote" else csv.QUOTE_MINIMAL)
    w.writerow(["user_id", "start", "end", "events", "first_url", "last_url"])
    for s in ss:
        w.writerow([s[0], fmt(s[1]), fmt(s[2]), s[3], s[4], s[5]])
    sys.stdout.write(buf.getvalue())


def rank(vals, p):
    n = len(vals)
    if not n:
        return 0
    if BREAK == "median_mean" and p == 50 and n % 2 == 0:
        return (vals[n // 2 - 1] + vals[n // 2]) // 2
    if BREAK == "p95_interp" and p == 95 and n > 1:
        pos = 0.95 * (n - 1)
        lo = int(pos)
        return int(vals[lo] + (pos - lo) * (vals[min(lo + 1, n - 1)] - vals[lo]))
    return vals[(p * n + 99) // 100 - 1]


def stats(args):
    opts, rest = options(args, {"--store", "--gap"})
    if rest:
        die(2, "usage: stats --store PATH")
    gap = gap_of(opts)
    db = open_store(opts["--store"])
    ss = sessions(db, gap)
    lengths = sorted(s[2] - s[1] for s in ss)
    users = db.execute("SELECT COUNT(DISTINCT user_id) FROM ev").fetchone()[0]
    events = db.execute("SELECT COUNT(*) FROM ev").fetchone()[0]
    rejects = db.execute("SELECT v FROM meta WHERE k='rejects'").fetchone()[0]
    print(f"users={users}\nsessions={len(ss)}\nevents={events}\nrejects={rejects}\n"
          f"median_session_seconds={rank(lengths, 50)}\np95_session_seconds={rank(lengths, 95)}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("ingest", "report", "stats"):
        die(2, "usage: sessionize ingest|report|stats ...")
    {"ingest": ingest, "report": report, "stats": stats}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
