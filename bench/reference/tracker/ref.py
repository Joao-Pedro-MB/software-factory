"""Reference implementation of bench/ideas/tracker/idea.md (standard library only), written from the brief.

It exists to prove that scenarios.json can be satisfied, and, with REF_BREAK=<name>, that a scenario fails when the program is wrong in
one realistic way. Breaks: cycle_direct, done_open_dep, touch_overlap, iso_week, no_midnight_split, flat_precedence, partial_import,
crlf_csv, byte_id_order, undo_counter, undo_reads, undo_unbounded, overdue_inclusive, blocked_any, missing_first, notfound_exit4,
title_case, percent_round.
"""
import datetime
import json
import os
import re
import sys

BREAK = os.environ.get("REF_BREAK", "")
STATES = ("todo", "doing", "review", "done", "blocked")
STATE_RANK = {"todo": 0, "doing": 1, "review": 2, "blocked": 3, "done": 4}
MOVES = {"todo": ("doing", "blocked"), "doing": ("todo", "review", "blocked"), "review": ("doing", "done", "blocked"), "done": ()}
KEY = re.compile(r"[A-Z][A-Z0-9]{1,9}")
TASK_ID = re.compile(r"([A-Z][A-Z0-9]{1,9})-([1-9][0-9]*)")
PERSON = re.compile(r"[a-z][a-z0-9_]{0,19}")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2})")
DIGITS = re.compile(r"[0-9]+")
WEEK = re.compile(r"([0-9]{4})-W([0-9]{2})")
MAGIC = "tracker-store/1"
DEPTH = 3
TASK_KEYS = ["id", "title", "state", "assignee", "priority", "estimate", "due", "created", "moved", "done", "blocked_from", "reason",
             "depends"]


def die(code, msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(code)


def usage(msg):
    die(2, msg)


# ---------------------------------------------------------------------------------------------------------------- values

def is_date(text):
    if not isinstance(text, str) or not DATE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
        return True
    except ValueError:
        return False


def parse_time(text):
    if not isinstance(text, str):
        return None
    m = TIME.fullmatch(text)
    if not m or not is_date(m.group(1)):
        return None
    h, mi = int(m.group(2)), int(m.group(3))
    if h > 23 or mi > 59:
        return None
    return datetime.datetime.fromisoformat(m.group(1)).replace(hour=h, minute=mi)


def fmt_time(dt):
    return dt.strftime("%Y-%m-%dT%H:%M")


def is_title(text):
    return (isinstance(text, str) and 1 <= len(text) <= 200 and not text.startswith(" ") and not text.endswith(" ")
            and not any(ord(c) < 32 or ord(c) == 127 for c in text))


def number(text, lo, hi):
    if not DIGITS.fullmatch(text):
        return None
    n = int(text)
    return n if lo <= n <= hi else None


def is_int(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def id_key(tid):
    m = TASK_ID.fullmatch(tid)
    if BREAK == "byte_id_order" or not m:
        return (tid.encode(), 0)
    return (m.group(1).encode(), int(m.group(2)))


# ---------------------------------------------------------------------------------------------------------------- the command line

SPEC = {   # words: (positionals, options, required options)
    ("project", "add"): (1, {"--name"}, {"--name"}),
    ("task", "add"): (1, {"--title", "--on", "--assignee", "--priority", "--estimate", "--due"}, {"--title", "--on"}),
    ("edit",): (1, {"--title", "--assignee", "--priority", "--estimate", "--due"}, set()),
    ("show",): (1, set(), set()),
    ("list",): (0, {"--where", "--sort"}, set()),
    ("move",): (2, {"--on", "--reason"}, {"--on"}),
    ("depend",): (2, set(), set()),
    ("undepend",): (2, set(), set()),
    ("log",): (1, {"--who", "--start", "--minutes"}, {"--who", "--start", "--minutes"}),
    ("report", "workload"): (0, {"--week", "--format"}, {"--week"}),
    ("report", "progress"): (0, {"--on", "--format"}, {"--on"}),
    ("export",): (0, {"--format", "--out"}, set()),
    ("import",): (1, set(), set()),
    ("undo",): (0, set(), set()),
}
CHANGES = {("project", "add"), ("task", "add"), ("edit",), ("move",), ("depend",), ("undepend",), ("log",), ("import",)}


def parse_args(argv):
    if not argv:
        usage("no subcommand")
    words = (argv[0],) if (argv[0],) in SPEC else tuple(argv[:2])
    if words not in SPEC:
        usage(f"unknown subcommand {' '.join(argv[:2])}")
    npos, known, required = SPEC[words]
    known = known | {"--store"}
    opts, pos, i, rest = {}, [], 0, argv[len(words):]
    while i < len(rest):
        a = rest[i]
        if a.startswith("--"):
            if a not in known:
                usage(f"unknown option {a}")
            if i + 1 >= len(rest):
                usage(f"{a} needs a value")
            if a in opts:
                usage(f"{a} given twice")
            opts[a] = rest[i + 1]
            i += 2
        else:
            pos.append(a)
            i += 1
    if len(pos) != npos:
        usage(f"{' '.join(words)} takes {npos} argument(s)")
    for r in sorted(required | {"--store"}):
        if r not in opts:
            usage(f"{r} is required")
    return words, pos, opts


def check_opts(opts, empty_ok=()):
    """Every option value in its form (usage error otherwise); returns them converted."""
    out = {}
    for k, v in opts.items():
        if v == "" and k in empty_ok:
            out[k] = None
            continue
        if k in ("--where", "--sort", "--format", "--week"):   # checked by their own readers
            out[k] = v
        elif k in ("--store", "--out"):
            if v == "":
                usage(f"{k} is empty")
            out[k] = v
        elif k in ("--title", "--name", "--reason"):
            if not is_title(v):
                usage(f"bad {k[2:]}")
            out[k] = v
        elif k in ("--assignee", "--who"):
            if not PERSON.fullmatch(v):
                usage(f"bad person {v}")
            out[k] = v
        elif k in ("--on", "--due"):
            if not is_date(v):
                usage(f"bad date {v}")
            out[k] = v
        elif k == "--start":
            if parse_time(v) is None:
                usage(f"bad time {v}")
            out[k] = v
        else:
            lo, hi = {"--priority": (1, 4), "--estimate": (1, 100000), "--minutes": (1, 1440)}[k]
            n = number(v, lo, hi)
            if n is None:
                usage(f"bad {k[2:]} {v}")
            out[k] = n
    return out


# ---------------------------------------------------------------------------------------------------------------- the store

def empty_data():
    return {"projects": {}, "tasks": {}, "entries": []}


def load(path):
    if not os.path.exists(path):
        return {"magic": MAGIC, "data": empty_data(), "journal": []}, False
    try:
        with open(path, "rb") as f:
            obj = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        die(5, f"store: {path}: {e.__class__.__name__}")
    if not isinstance(obj, dict) or obj.get("magic") != MAGIC:
        die(5, f"store: {path} is not a tracker store")
    return obj, True


def save(path, store):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(store, f)
        os.replace(tmp, path)
    except OSError as e:
        die(5, f"store: {path}: {e.strerror}")


def commit(path, store, before, label):
    journal = store["journal"] + [{"label": label, "data": before}]
    if BREAK != "undo_unbounded":
        journal = journal[-DEPTH:]
    store["journal"] = journal
    save(path, store)


def get_task(data, tid):
    t = data["tasks"].get(tid)
    if t is None:
        die(3 if BREAK != "notfound_exit4" else 4, f"no task {tid}")
    return t


def ordered(tasks):
    return sorted(tasks, key=lambda t: id_key(t["id"]))


def spent(data, tid):
    return sum(e["minutes"] for e in data["entries"] if e["task"] == tid)


def last_change(t):
    return t["moved"] or t["created"]


def depends_on(data, start, target):
    """Whether `start` depends on `target`, directly or through other tasks."""
    if BREAK == "cycle_direct":
        return target in data["tasks"][start]["depends"]
    seen, todo = set(), [start]
    while todo:
        cur = todo.pop()
        for d in data["tasks"][cur]["depends"]:
            if d == target:
                return True
            if d not in seen:
                seen.add(d)
                todo.append(d)
    return False


def overlapping(entries, who, start, minutes):
    s, e = start, start + datetime.timedelta(minutes=minutes)
    found = []
    for x in entries:
        if x["who"] != who:
            continue
        xs = parse_time(x["start"])
        xe = xs + datetime.timedelta(minutes=x["minutes"])
        hit = (s <= xe and xs <= e) if BREAK == "touch_overlap" else (s < xe and xs < e)
        if hit:
            found.append((xs, xe))
    return min(found) if found else None


# ---------------------------------------------------------------------------------------------------------------- queries

class Query:
    NUMBERS = ("priority", "estimate", "spent")
    DATES = ("due", "created", "done")
    TEXTS = ("id", "project", "assignee", "state", "title")
    NONE = ("assignee", "estimate", "due", "done")

    def __init__(self, text):
        self.toks = self.tokens(text)
        self.i = 0

    @staticmethod
    def tokens(text):
        toks, word = [], ""
        for c in text:
            if c in " ()":
                if word:
                    toks.append(word)
                    word = ""
                if c != " ":
                    toks.append(c)
            else:
                word += c
        if word:
            toks.append(word)
        return toks

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def fail(self, tok):
        usage("query: unexpected end" if tok is None else f"query: unexpected {tok}")

    def parse(self):
        e = self.flat() if BREAK == "flat_precedence" else self.or_()
        if self.peek() is not None:
            self.fail(self.peek())
        return e

    def flat(self):
        e = self.not_()
        while self.peek() in ("and", "or"):
            op = self.peek()
            self.i += 1
            e = (op, e, self.not_())
        return e

    def or_(self):
        e = self.and_()
        while self.peek() == "or":
            self.i += 1
            e = ("or", e, self.and_())
        return e

    def and_(self):
        e = self.not_()
        while self.peek() == "and":
            self.i += 1
            e = ("and", e, self.not_())
        return e

    def not_(self):
        tok = self.peek()
        if tok is None or tok in ("and", "or", ")"):
            self.fail(tok)
        self.i += 1
        if tok == "not":
            return ("not", self.not_())
        if tok == "(":
            e = self.flat() if BREAK == "flat_precedence" else self.or_()
            if self.peek() != ")":
                self.fail(self.peek())
            self.i += 1
            return e
        return self.term(tok)

    def term(self, word):
        m = re.match(r"[a-z]+", word)
        rest = word[m.end():] if m else ""
        op = next((o for o in ("<=", ">=", "<", ">", ":") if rest.startswith(o)), None)
        if not m or op is None or rest == op:
            usage(f"query: bad term {word}")
        field, value = m.group(0), rest[len(op):]
        if field not in self.NUMBERS + self.DATES + self.TEXTS:
            usage(f"query: unknown field {field}")
        if op != ":" and field in self.TEXTS:
            usage(f"query: operator {op} not allowed for {field}")
        ok = True
        if value == "none" and field in self.NONE:
            ok = op == ":"
        elif field in self.NUMBERS:
            ok = bool(DIGITS.fullmatch(value))
        elif field in self.DATES:
            ok = is_date(value)
        elif field == "state":
            ok = value in STATES
        if not ok:
            usage(f"query: bad value for {field}: {value}")
        if field in self.NUMBERS and value != "none":
            value = int(value)
        return ("term", field, op, value)

    @staticmethod
    def matches(e, t, data):
        kind = e[0]
        if kind == "and":
            return Query.matches(e[1], t, data) and Query.matches(e[2], t, data)
        if kind == "or":
            return Query.matches(e[1], t, data) or Query.matches(e[2], t, data)
        if kind == "not":
            return not Query.matches(e[1], t, data)
        _, field, op, value = e
        have = spent(data, t["id"]) if field == "spent" else t["id"].split("-")[0] if field == "project" else t[field]
        if value == "none" and field in Query.NONE:
            return have is None
        if field == "title":
            if BREAK == "title_case":
                return value in have
            return ascii_lower(value) in ascii_lower(have)
        if have is None:
            return False
        if op == ":":
            return have == value
        return {"<": have < value, "<=": have <= value, ">": have > value, ">=": have >= value}[op]


def ascii_lower(s):
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


# ---------------------------------------------------------------------------------------------------------------- commands

def do_project_add(data, pos, o):
    key = pos[0]
    if key in data["projects"]:
        die(4, f"project {key} exists")
    data["projects"][key] = {"name": o["--name"], "next": 1}


def do_task_add(data, pos, o):
    key = pos[0]
    p = data["projects"].get(key)
    if p is None:
        die(3 if BREAK != "notfound_exit4" else 4, f"no project {key}")
    tid = f"{key}-{p['next']}"
    p["next"] += 1
    data["tasks"][tid] = {"id": tid, "title": o["--title"], "state": "todo", "assignee": o.get("--assignee"),
                          "priority": o.get("--priority", 3), "estimate": o.get("--estimate"), "due": o.get("--due"),
                          "created": o["--on"], "moved": None, "done": None, "blocked_from": None, "reason": None, "depends": []}
    return tid + "\n"


def do_edit(data, pos, o):
    t = get_task(data, pos[0])
    if "--assignee" in o and o["--assignee"] is None and t["state"] in ("doing", "review"):
        die(4, f"{t['id']} needs an assignee")
    for k in ("--title", "--assignee", "--priority", "--estimate", "--due"):
        if k in o:
            t[k[2:]] = o[k]


def do_move(data, pos, o):
    t = get_task(data, pos[0])
    tid, frm, to = t["id"], t["state"], pos[1]
    if frm == "blocked":
        allowed = ("todo", "doing", "review") if BREAK == "blocked_any" else (t["blocked_from"],)
    else:
        allowed = MOVES[frm]
    if to not in allowed:
        die(4, f"cannot move {tid} from {frm} to {to}")
    if o["--on"] < last_change(t):
        die(4, f"date before the last change of {tid}")
    if to in ("doing", "review") and t["assignee"] is None:
        die(4, f"{tid} needs an assignee")
    if to == "done" and BREAK != "done_open_dep":
        for d in sorted(t["depends"], key=id_key):
            if data["tasks"][d]["state"] != "done":
                die(4, f"{tid} depends on {d}, which is not done")
    t["state"], t["moved"] = to, o["--on"]
    if to == "done":
        t["done"] = o["--on"]
    if to == "blocked":
        t["blocked_from"], t["reason"] = frm, o["--reason"]
    else:
        t["blocked_from"], t["reason"] = None, None


def do_depend(data, pos, o):
    t, d = get_task(data, pos[0]), get_task(data, pos[1])
    tid, did = t["id"], d["id"]
    if tid == did:
        die(4, f"{tid} cannot depend on itself")
    if t["state"] == "done":
        die(4, f"{tid} is done")
    if did in t["depends"]:
        die(4, f"{tid} already depends on {did}")
    if depends_on(data, did, tid):
        die(4, f"{tid} -> {did} makes a cycle")
    t["depends"].append(did)


def do_undepend(data, pos, o):
    t, d = get_task(data, pos[0]), get_task(data, pos[1])
    if d["id"] not in t["depends"]:
        die(4, f"{t['id']} does not depend on {d['id']}")
    t["depends"].remove(d["id"])


def do_log(data, pos, o):
    t = get_task(data, pos[0])
    if t["state"] not in ("doing", "review"):
        die(4, f"cannot log time on {t['id']} in state {t['state']}")
    start = parse_time(o["--start"])
    hit = overlapping(data["entries"], o["--who"], start, o["--minutes"])
    if hit:
        die(4, f"{o['--who']} already has time from {fmt_time(hit[0])} to {fmt_time(hit[1])}")
    data["entries"].append({"task": t["id"], "who": o["--who"], "start": o["--start"], "minutes": o["--minutes"]})


def show(data, pos, o):
    t = get_task(data, pos[0])
    v = lambda x: "-" if x is None else str(x)   # noqa: E731
    lines = [f"id: {t['id']}", f"title: {t['title']}", f"state: {t['state']}", f"assignee: {v(t['assignee'])}",
             f"priority: {t['priority']}", f"estimate: {v(t['estimate'])}", f"due: {v(t['due'])}", f"created: {t['created']}",
             f"moved: {v(t['moved'])}", f"done: {v(t['done'])}",
             f"blocked: {t['reason']} (was {t['blocked_from']})" if t["state"] == "blocked" else "blocked: -",
             f"depends: {' '.join(sorted(t['depends'], key=id_key)) or '-'}", f"spent: {spent(data, t['id'])}"]
    for e in sorted((e for e in data["entries"] if e["task"] == t["id"]), key=lambda e: (e["start"], e["who"].encode())):
        lines.append(f"log: {e['start']} {e['who']} {e['minutes']}")
    print("\n".join(lines))


SORT_FIELDS = ("id", "state", "assignee", "priority", "estimate", "spent", "due", "created", "done", "title")


def list_tasks(data, pos, o):
    expr = Query(o["--where"]).parse() if "--where" in o else None
    sort, desc = o.get("--sort"), False
    if sort is not None:
        if sort.endswith(":desc"):
            sort, desc = sort[:-5], True
        if sort not in SORT_FIELDS:
            usage(f"unknown sort field {sort}")
    tasks = ordered(data["tasks"].values())
    if expr is not None:
        tasks = [t for t in tasks if Query.matches(expr, t, data)]
    if sort is not None:
        def value(t):
            if sort == "id":
                return id_key(t["id"])
            if sort == "spent":
                return spent(data, t["id"])
            if sort == "state":
                return STATE_RANK[t["state"]]
            x = t[sort]
            return x.encode() if isinstance(x, str) else x
        have = [t for t in tasks if sort == "spent" or t.get(sort) is not None]
        none = [t for t in tasks if not (sort == "spent" or t.get(sort) is not None)]
        have = sorted(have, key=value, reverse=desc)
        tasks = none + have if BREAK == "missing_first" else have + none
    for t in tasks:
        print("\t".join([t["id"], t["state"], t["assignee"] or "-", str(t["priority"]), t["due"] or "-", t["title"]]))


def week_days(text):
    m = WEEK.fullmatch(text)
    if not m:
        usage("bad week")
    y, w = int(m.group(1)), int(m.group(2))
    if BREAK == "iso_week":   # week 1 taken as the week of the year's first Monday
        if not 1 <= w <= 53:
            usage("bad week")
        jan1 = datetime.date(y, 1, 1)
        monday = jan1 + datetime.timedelta(days=(7 - jan1.weekday()) % 7) + datetime.timedelta(weeks=w - 1)
    else:
        try:
            monday = datetime.date.fromisocalendar(y, w, 1)
        except ValueError:
            usage("bad week")
    return [monday + datetime.timedelta(days=i) for i in range(7)]


def report_workload(data, o):
    days = week_days(o["--week"])
    index = {d: i for i, d in enumerate(days)}
    people = {}
    for e in data["entries"]:
        cur = parse_time(e["start"])
        end = cur + datetime.timedelta(minutes=e["minutes"])
        if BREAK == "no_midnight_split":
            if cur.date() in index:
                people.setdefault(e["who"], [0] * 7)[index[cur.date()]] += e["minutes"]
            continue
        while cur < end:
            nxt = min(end, datetime.datetime.combine(cur.date() + datetime.timedelta(days=1), datetime.time()))
            if cur.date() in index:
                people.setdefault(e["who"], [0] * 7)[index[cur.date()]] += int((nxt - cur).total_seconds() // 60)
            cur = nxt
    names = sorted((p for p, m in people.items() if sum(m)), key=str.encode)
    totals = [sum(people[p][i] for p in names) for i in range(7)]
    if o.get("--format", "text") == "json":
        print(json.dumps({"week": o["--week"], "days": [d.isoformat() for d in days],
                          "people": [{"person": p, "minutes": people[p], "total": sum(people[p])} for p in names],
                          "totals": totals, "total": sum(totals)}))
        return
    print("\t".join(["person", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "total"]))
    for p in names:
        print("\t".join([p] + [str(x) for x in people[p]] + [str(sum(people[p]))]))
    print("\t".join(["TOTAL"] + [str(x) for x in totals] + [str(sum(totals))]))


def report_progress(data, o):
    on = o["--on"]
    rows = []
    for key in sorted(data["projects"], key=str.encode):
        tasks = [t for t in data["tasks"].values() if t["id"].split("-")[0] == key]
        n = len(tasks)
        count = {s: sum(t["state"] == s for t in tasks) for s in STATES}
        if not n:
            pct = 0
        elif BREAK == "percent_round":
            pct = round(count["done"] * 100 / n)
        else:
            pct = count["done"] * 100 // n
        late = sum(1 for t in tasks if t["state"] != "done" and t["due"] is not None
                   and (t["due"] <= on if BREAK == "overdue_inclusive" else t["due"] < on))
        rows.append({"project": key, "tasks": n, "todo": count["todo"], "doing": count["doing"], "review": count["review"],
                     "blocked": count["blocked"], "done": count["done"], "percent": pct,
                     "spent": sum(spent(data, t["id"]) for t in tasks), "overdue": late})
    if o.get("--format", "text") == "json":
        print(json.dumps({"on": on, "projects": rows}))
        return
    cols = ["project", "tasks", "todo", "doing", "review", "blocked", "done", "percent", "spent", "overdue"]
    print("\t".join(cols))
    for r in rows:
        print("\t".join(str(r[c]) for c in cols))


def export_doc(data):
    tasks = []
    for t in ordered(data["tasks"].values()):
        tasks.append({k: (sorted(t[k], key=id_key) if k == "depends" else t[k]) for k in TASK_KEYS})
    entries = sorted(data["entries"], key=lambda e: (e["start"], e["who"].encode(), id_key(e["task"])))
    return {"format": "tracker/1",
            "projects": [{"key": k, "name": data["projects"][k]["name"], "next": data["projects"][k]["next"]}
                         for k in sorted(data["projects"], key=str.encode)],
            "tasks": tasks, "entries": [dict(e) for e in entries]}


def csv_field(x):
    x = "" if x is None else str(x)
    return '"' + x.replace('"', '""') + '"' if ("," in x or '"' in x) else x


def export(data, o):
    fmt = o.get("--format", "json")
    if fmt == "json":
        text = json.dumps(export_doc(data), indent=2, ensure_ascii=False) + "\n"
    else:
        end = "\r\n" if BREAK == "crlf_csv" else "\n"
        lines = ["id,project,title,state,assignee,priority,estimate,due,created,done,spent,depends"]
        for t in ordered(data["tasks"].values()):
            lines.append(",".join(csv_field(x) for x in (
                t["id"], t["id"].split("-")[0], t["title"], t["state"], t["assignee"], t["priority"], t["estimate"], t["due"],
                t["created"], t["done"], spent(data, t["id"]), " ".join(sorted(t["depends"], key=id_key)))))
        text = end.join(lines) + end
    if "--out" in o:
        try:
            with open(o["--out"], "w", encoding="utf-8", newline="") as f:
                f.write(text)
        except OSError as e:
            usage(f"cannot write {o['--out']}: {e.strerror}")
    else:
        sys.stdout.write(text)


class Bad(Exception):
    pass


def name_of(rec, field, n):
    v = rec.get(field) if isinstance(rec, dict) else None
    return v if isinstance(v, str) else f"#{n}"


def import_doc(doc, data):
    """Fills `data` from `doc`, raising Bad with the message's tail at the first problem."""
    if not (isinstance(doc, dict) and set(doc) == {"format", "projects", "tasks", "entries"} and doc["format"] == "tracker/1"
            and all(isinstance(doc[k], list) for k in ("projects", "tasks", "entries"))):
        raise Bad("not a tracker export")
    for n, p in enumerate(doc["projects"], 1):
        name = name_of(p, "key", n)
        if not (isinstance(p, dict) and set(p) == {"key", "name", "next"} and isinstance(p["key"], str) and KEY.fullmatch(p["key"])
                and is_title(p["name"]) and is_int(p["next"], 1, 10 ** 9)):
            raise Bad(f"bad project {name}")
        if p["key"] in data["projects"]:
            raise Bad(f"duplicate project {name}")
        data["projects"][p["key"]] = {"name": p["name"], "next": p["next"]}
    listed = {t.get("id") for t in doc["tasks"] if isinstance(t, dict) and isinstance(t.get("id"), str)}
    for n, t in enumerate(doc["tasks"], 1):
        name = name_of(t, "id", n)
        opt = lambda v, test: v is None or test(v)   # noqa: E731
        if not (isinstance(t, dict) and set(t) == set(TASK_KEYS) and isinstance(t["id"], str) and is_title(t["title"])
                and t["state"] in STATES and opt(t["assignee"], lambda v: isinstance(v, str) and PERSON.fullmatch(v))
                and is_int(t["priority"], 1, 4) and opt(t["estimate"], lambda v: is_int(v, 1, 100000)) and opt(t["due"], is_date)
                and is_date(t["created"]) and opt(t["moved"], is_date) and opt(t["done"], is_date)
                and opt(t["blocked_from"], lambda v: v in STATES) and opt(t["reason"], is_title)
                and isinstance(t["depends"], list) and all(isinstance(d, str) for d in t["depends"])):
            raise Bad(f"bad task {name}")
        if t["id"] in data["tasks"]:
            raise Bad(f"duplicate task {name}")
        m = TASK_ID.fullmatch(t["id"])
        ok = bool(m) and m.group(1) in data["projects"] and int(m.group(2)) < data["projects"][m.group(1)]["next"]
        blocked = t["state"] == "blocked"
        ok = ok and ((t["blocked_from"] is not None) == blocked) and ((t["reason"] is not None) == blocked)
        ok = ok and (not blocked or t["blocked_from"] in ("todo", "doing", "review"))
        ok = ok and ((t["done"] is not None) == (t["state"] == "done"))
        ok = ok and (t["state"] not in ("doing", "review") or t["assignee"] is not None)
        ok = ok and len(set(t["depends"])) == len(t["depends"]) and all(d in listed and d != t["id"] for d in t["depends"])
        if not ok:
            raise Bad(f"bad task {name}")
        data["tasks"][t["id"]] = {k: (list(t[k]) if k == "depends" else t[k]) for k in TASK_KEYS}
    for tid in data["tasks"]:
        if depends_on(data, tid, tid):
            raise Bad("dependencies make a cycle")
    for n, e in enumerate(doc["entries"], 1):
        if not (isinstance(e, dict) and set(e) == {"task", "who", "start", "minutes"} and isinstance(e["task"], str)
                and isinstance(e["who"], str) and PERSON.fullmatch(e["who"]) and parse_time(e["start"]) is not None
                and is_int(e["minutes"], 1, 1440)):
            raise Bad(f"bad entry {n}")
        if e["task"] not in data["tasks"] or overlapping(data["entries"], e["who"], parse_time(e["start"]), e["minutes"]):
            raise Bad(f"bad entry {n}")
        data["entries"].append(dict(e))


# ---------------------------------------------------------------------------------------------------------------- main

def main(argv):
    words, pos, raw = parse_args(argv)
    o = check_opts(raw, empty_ok=("--assignee", "--estimate", "--due") if words == ("edit",) else ())
    if words == ("edit",) and len(o) == 1:
        usage("edit needs at least one field")
    if words == ("project", "add") and not KEY.fullmatch(pos[0]):
        usage(f"bad key {pos[0]}")
    if words == ("move",):
        if pos[1] not in STATES:
            usage(f"unknown state {pos[1]}")
        if (pos[1] == "blocked") != ("--reason" in o):
            usage("--reason goes with blocked, and only with it")
    if words == ("list",) and "--where" in o:
        Query(o["--where"]).parse()
    if words == ("list",) and "--sort" in o:
        s = o["--sort"][:-5] if o["--sort"].endswith(":desc") else o["--sort"]
        if s not in SORT_FIELDS:
            usage(f"unknown sort field {s}")
    if "--format" in o and o["--format"] not in (("json", "csv") if words == ("export",) else ("text", "json")):
        usage(f"unknown format {o['--format']}")
    if words == ("report", "workload"):
        week_days(o["--week"])
    doc = None
    if words == ("import",):
        try:
            with open(pos[0], "rb") as f:
                raw_doc = f.read()
        except OSError as e:
            usage(f"cannot read {pos[0]}: {e.strerror}")
        try:
            doc = json.loads(raw_doc.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            doc = None

    path = o["--store"]
    store, _ = load(path)
    data = store["data"]

    if words == ("undo",):
        if not store["journal"]:
            die(4, "nothing to undo")
        last = store["journal"].pop()
        if BREAK == "undo_counter":
            nexts = {k: p["next"] for k, p in data["projects"].items()}
            for k, p in last["data"]["projects"].items():
                p["next"] = nexts.get(k, p["next"])
        store["data"] = last["data"]
        save(path, store)
        print(f"undone: {last['label']}")
        return 0

    label = " ".join(list(words) + pos)
    if words not in CHANGES:
        {("show",): lambda: show(data, pos, o), ("list",): lambda: list_tasks(data, pos, o),
         ("report", "workload"): lambda: report_workload(data, o), ("report", "progress"): lambda: report_progress(data, o),
         ("export",): lambda: export(data, o)}[words]()
        if BREAK == "undo_reads":
            commit(path, store, json.loads(json.dumps(data)), label)
        return 0

    before = json.loads(json.dumps(data))
    if words == ("import",):
        if data["projects"]:
            die(4, "store is not empty")
        try:
            if doc is None:
                raise Bad("not a tracker export")
            import_doc(doc, data)
        except Bad as e:
            if BREAK == "partial_import" and (data["projects"] or data["tasks"]):
                commit(path, store, before, label)
            die(4, f"import: {e}")
        commit(path, store, before, label)
        print(f"imported projects={len(data['projects'])} tasks={len(data['tasks'])} entries={len(data['entries'])}")
        return 0
    out = {("project", "add"): do_project_add, ("task", "add"): do_task_add, ("edit",): do_edit, ("move",): do_move,
           ("depend",): do_depend, ("undepend",): do_undepend, ("log",): do_log}[words](data, pos, o)
    commit(path, store, before, label)
    sys.stdout.write(out or "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
