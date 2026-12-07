"""Reference implementation of bench/ideas/ingest-retry/idea.md (standard library only), written from the brief.

REF_BREAK=<name> makes it wrong in one way: no_retry, retry_permanent, extra_attempt, partial_page, no_resume, dup_stored,
no_backoff_growth, retries_reset, retries_lost_on_error, malformed_commits, end_counted, keep_cr.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

BREAK = os.environ.get("REF_BREAK", "")


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def options(args, known, required):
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
    if rest:
        die(2, "usage error: unexpected argument")
    for r in required:
        if r not in opts:
            die(2, f"usage error: {r} is required")
    return opts


def whole(opts, name, default, low):
    v = opts.get(name, default)
    if not re.fullmatch(r"[0-9]+", str(v)) or int(v) < low:
        die(2, f"usage error: {name} must be an integer of at least {low}")
    return int(v)


def open_store(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS page (n INTEGER PRIMARY KEY)")
    uniq = "" if BREAK == "dup_stored" else " UNIQUE"
    db.execute(f"CREATE TABLE IF NOT EXISTS rec (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT{uniq}, line TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v INTEGER)")
    db.execute("INSERT OR IGNORE INTO meta VALUES ('retries', 0)")
    return db


def parse(output, page):
    """(lines, None) for a usable page or (None, message)."""
    lines = []
    for n, raw in enumerate(output.split("\n"), 1):
        if raw.endswith("\r") and BREAK != "keep_cr":   # the carriage return of a CRLF belongs to the terminator
            raw = raw[:-1]
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            return None, (n, "not JSON")
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str) or not obj["id"]:
            return None, (n, "no id")
        lines.append((obj["id"], raw))
    return lines, None


def ingest(args):
    opts = options(args, {"--source-cmd", "--store", "--max-attempts", "--backoff-ms"}, ("--source-cmd", "--store"))
    attempts = whole(opts, "--max-attempts", 3, 1)
    backoff = whole(opts, "--backoff-ms", 100, 0)
    db = open_store(opts["--store"])
    if BREAK == "retries_reset":
        db.execute("UPDATE meta SET v=0 WHERE k='retries'")
    last = db.execute("SELECT COALESCE(MAX(n), 0) FROM page").fetchone()[0]
    page = 1 if BREAK == "no_resume" else last + 1
    local_retries = 0
    while True:
        tries = 0
        max_tries = attempts + (1 if BREAK == "extra_attempt" else 0)
        while True:
            tries += 1
            r = subprocess.run(["/bin/sh", "-c", f"{opts['--source-cmd']} {page}"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            out = r.stdout.decode("utf-8", errors="replace")
            if r.returncode == 75 and BREAK != "no_retry":
                if tries >= max_tries:
                    die(3, f"page {page}: transient failure, gave up after {tries} attempts")
                delay = backoff if BREAK == "no_backoff_growth" else backoff * 2 ** (tries - 1)
                time.sleep(delay / 1000)
                local_retries += 1
                if BREAK != "retries_lost_on_error":
                    db.execute("UPDATE meta SET v = v + 1 WHERE k='retries'")
                continue
            if r.returncode != 0:
                if BREAK == "partial_page":
                    lines, _ = parse(out, page)
                    commit(db, page, lines or [])
                if BREAK == "retry_permanent" and tries < max_tries:
                    continue
                die(3, f"page {page}: exit status {r.returncode}")
            break
        if not out.strip():
            if BREAK == "end_counted":
                db.execute("INSERT OR IGNORE INTO page VALUES (?)", (page,))
            if BREAK == "retries_lost_on_error":   # the counter is only written when the run succeeds
                db.execute("UPDATE meta SET v = v + ? WHERE k='retries'", (local_retries,))
            return
        lines, bad = parse(out, page)
        if bad:
            if BREAK == "malformed_commits":
                good = []
                for n, raw in enumerate(out.split("\n"), 1):
                    try:
                        o = json.loads(raw)
                        good.append((o["id"], raw))
                    except Exception:
                        break
                commit(db, page, good)
            die(4, f"page {page} line {bad[0]}: {bad[1]}")
        commit(db, page, lines)
        page += 1


def commit(db, page, lines):
    db.execute("BEGIN")
    for rid, raw in lines:
        db.execute("INSERT OR IGNORE INTO rec (id, line) VALUES (?,?)", (rid, raw))
    db.execute("INSERT OR IGNORE INTO page VALUES (?)", (page,))
    db.execute("COMMIT")


def stats(args):
    opts = options(args, {"--store"}, ("--store",))
    if not os.path.exists(opts["--store"]):
        print("pages=0 records=0 retries=0")
        return
    db = open_store(opts["--store"])
    pages = db.execute("SELECT COUNT(*) FROM page").fetchone()[0]
    records = db.execute("SELECT COUNT(DISTINCT id) FROM rec").fetchone()[0]
    retries = db.execute("SELECT v FROM meta WHERE k='retries'").fetchone()[0]
    print(f"pages={pages} records={records} retries={retries}")


def records(args):
    opts = options(args, {"--store"}, ("--store",))
    if not os.path.exists(opts["--store"]):
        return
    db = open_store(opts["--store"])
    out = sys.stdout
    for (line,) in db.execute("SELECT line FROM rec ORDER BY seq"):
        out.write(line + "\n")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("ingest", "stats", "records"):
        die(2, "usage: ingestor ingest|stats|records ...")
    {"ingest": ingest, "stats": stats, "records": records}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
