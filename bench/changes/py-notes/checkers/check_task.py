#!/usr/bin/env python3
"""Black-box checker for py-notes. Usage: python3 CHECKER.py PATH_TO_CHECKOUT

Copies the checkout to a temporary directory, runs the program the way a user
would, and prints one line per check followed by a JSON summary line.
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

WORK = None
TMP = None
CHECKS = []


class Fail(Exception):
    pass


def check(group, title):
    def deco(fn):
        CHECKS.append((group, title, fn))
        return fn
    return deco


def expect(cond, message):
    if not cond:
        raise Fail(message)


def eq(actual, expected, what):
    if actual != expected:
        raise Fail("%s: expected %r, got %r" % (what, expected, actual))


def run(args, db=None, today="2024-03-05", cwd=None):
    cmd = [sys.executable, "-m", "notes"]
    if db is not None:
        cmd += ["--db", db]
    env = dict(os.environ, NOTES_TODAY=today, PYTHONDONTWRITEBYTECODE="1")
    try:
        p = subprocess.run(cmd + list(args), cwd=cwd or WORK, env=env,
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise Fail("timed out: %s" % " ".join(args))
    return p.returncode, p.stdout, p.stderr


def ok(args, db):
    code, out, err = run(args, db)
    if code != 0:
        raise Fail("`%s` exited %d, stderr %r" % (" ".join(args), code, err))
    return out


def fresh_db():
    d = tempfile.mkdtemp(dir=TMP)
    return os.path.join(d, "db.json")


def seed(db):
    """Seven notes: see the table in the comments of the checkers."""
    ok(["add", "Alpha", "--tag", "work", "--tag", "home"], db)
    ok(["add", "Beta", "--tag", "work", "--priority", "5"], db)
    ok(["add", "Gamma", "--tag", "urgent"], db)
    ok(["add", "Delta", "--tag", "home", "--tag", "errand", "--priority", "1"], db)
    ok(["add", "Eps", "--tag", "work"], db)
    ok(["add", "Zeta", "--priority", "2"], db)
    ok(["add", "Eta", "--priority", "5", "--body", "last one"], db)


# ---------------------------------------------------------------- keep-*

@check("keep", "the project's own tests pass")
def _():
    p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                       cwd=WORK, capture_output=True, text=True, timeout=300,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    expect(p.returncode == 0, "unittest exited %d: %s" % (p.returncode, p.stderr[-300:]))


@check("keep", "add prints the id and ids count up")
def _():
    db = fresh_db()
    eq(run(["add", "first"], db), (0, "added #1\n", ""), "first add")
    eq(run(["add", "second", "--body", "b", "--tag", "x", "--priority", "4"], db),
       (0, "added #2\n", ""), "second add")


@check("keep", "list shows one formatted line per note")
def _():
    db = fresh_db()
    ok(["add", "Buy milk", "--tag", "shop", "--tag", "home"], db)
    ok(["add", "Plain"], db)
    eq(ok(["list"], db), "#1    p3  Buy milk  [shop,home]\n#2    p3  Plain\n", "list output")


@check("keep", "list on an empty database")
def _():
    eq(run(["list"], fresh_db()), (0, "(no notes)\n", ""), "empty list")


@check("keep", "show prints the full note")
def _():
    db = fresh_db()
    ok(["add", "Call the roofer", "--body", "Ask about the leak", "--priority", "5",
        "--tag", "Home"], db)
    eq(ok(["show", "1"], db),
       "#1 Call the roofer\npriority: 5\ncreated: 2024-03-05\ntags: home\n---\nAsk about the leak\n",
       "show output")


@check("keep", "list filters by tag, text and minimum priority")
def _():
    db = fresh_db()
    ok(["add", "Milk", "--tag", "shop", "--priority", "2"], db)
    ok(["add", "Roof", "--body", "Leaking", "--tag", "home", "--priority", "4"], db)
    eq(ok(["list", "--tag", "SHOP"], db), "#1    p2  Milk  [shop]\n", "--tag")
    eq(ok(["list", "--contains", "LEAK"], db), "#2    p4  Roof  [home]\n", "--contains")
    eq(ok(["list", "--min-priority", "3"], db), "#2    p4  Roof  [home]\n", "--min-priority")
    eq(ok(["list", "--tag", "nothing"], db), "(no notes)\n", "no match")


@check("keep", "list sorts and reverses")
def _():
    db = fresh_db()
    ok(["add", "b", "--priority", "1"], db)
    ok(["add", "A", "--priority", "5"], db)
    ok(["add", "c", "--priority", "3"], db)
    ids = lambda *a: re.findall(r"^#(\d+)", ok(["list"] + list(a), db), re.M)
    eq(ids("--sort", "title"), ["2", "1", "3"], "sort title")
    eq(ids("--sort", "priority", "--reverse"), ["2", "3", "1"], "sort priority reversed")


@check("keep", "edit changes fields, delete removes, missing ids are errors")
def _():
    db = fresh_db()
    ok(["add", "one"], db)
    ok(["add", "two"], db)
    eq(run(["edit", "1", "--title", "uno", "--priority", "1"], db), (0, "edited #1\n", ""), "edit")
    eq(run(["show", "1"], db)[1].splitlines()[:2], ["#1 uno", "priority: 1"], "edited note")
    eq(run(["edit", "1"], db)[0], 1, "edit with nothing to change")
    eq(run(["delete", "2"], db), (0, "deleted #2\n", ""), "delete")
    eq(run(["show", "2"], db), (1, "", "error: no note with id 2\n"), "show deleted")
    eq(run(["delete", "9"], db), (1, "", "error: no note with id 9\n"), "delete missing")


@check("keep", "deleting the newest note frees its id for the next add")
def _():
    db = fresh_db()
    for t in "abc":
        ok(["add", t], db)
    ok(["delete", "3"], db)
    eq(ok(["add", "d"], db), "added #3\n", "add after deleting the newest")


@check("keep", "tag and untag")
def _():
    db = fresh_db()
    ok(["add", "one"], db)
    eq(run(["tag", "1", "Work"], db), (0, "tagged #1 with work\n", ""), "tag")
    eq(run(["tag", "1", "work"], db), (0, "#1 already has tag work\n", ""), "tag again")
    eq(run(["tag", "1", "work", "--remove"], db), (0, "untagged #1 from work\n", ""), "untag")
    eq(run(["tag", "1", "work", "--remove"], db),
       (1, "", "error: note #1 does not have tag work\n"), "untag absent")


@check("keep", "export writes CSV to stdout and to a file")
def _():
    db = fresh_db()
    ok(["add", "Milk, eggs", "--body", 'say "hi"', "--tag", "a", "--tag", "b"], db)
    rows = list(csv.reader(io.StringIO(ok(["export"], db))))
    eq(rows, [["id", "title", "body", "tags", "priority", "created"],
              ["1", "Milk, eggs", 'say "hi"', "a;b", "3", "2024-03-05"]], "csv rows")
    target = os.path.join(os.path.dirname(db), "o.csv")
    eq(run(["export", "--out", target], db), (0, "exported 1 notes to %s\n" % target, ""), "export --out")
    with open(target, newline="") as fh:
        eq(len(list(csv.reader(fh))), 2, "rows in file")


@check("keep", "a bad command line is a usage error")
def _():
    db = fresh_db()
    eq(run(["show", "abc"], db)[0], 2, "non-numeric id")
    eq(run(["list", "--sort", "size"], db)[0], 2, "unknown sort key")
    eq(run(["add", "x", "--priority", "9"], db),
       (1, "", "error: priority must be an integer from 1 to 5\n"), "bad priority")


# ---------------------------------------------------------------- driver

def main():
    global WORK, TMP
    if len(sys.argv) != 2:
        print("usage: check.py PATH_TO_CHECKOUT")
        return 2
    src = os.path.abspath(sys.argv[1])
    TMP = tempfile.mkdtemp(prefix="pynotes-check-")
    WORK = os.path.join(TMP, "work")
    shutil.copytree(src, WORK, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    counts = {"keep": [0, 0], "new": [0, 0]}
    seen = {"keep": 0, "new": 0}
    for group, title, fn in CHECKS:
        seen[group] += 1
        label = "%s-%d" % (group, seen[group])
        counts[group][1] += 1
        try:
            fn()
        except Fail as exc:
            print("FAIL %s %s: %s" % (label, title, str(exc)[:400]))
        except Exception as exc:  # a checker bug or an odd crash: report, go on
            print("FAIL %s %s: %s: %s" % (label, title, type(exc).__name__, str(exc)[:300]))
        else:
            counts[group][0] += 1
            print("PASS %s %s" % (label, title))
    print(json.dumps(counts))
    shutil.rmtree(TMP, ignore_errors=True)
    return 0 if all(a == b for a, b in counts.values()) else 1


# ---------------------------------------------------------------- new-*

def three(db):
    for t in ("a", "b", "c"):
        ok(["add", t], db)


@check("new", "add after deleting the first note gets the id above the largest")
def _():
    db = fresh_db()
    three(db)
    eq(run(["delete", "1"], db), (0, "deleted #1\n", ""), "delete 1")
    eq(run(["add", "d"], db), (0, "added #4\n", ""), "add after delete")


@check("new", "ids in the list are unique after a delete and an add")
def _():
    db = fresh_db()
    three(db)
    ok(["delete", "1"], db)
    ok(["add", "d"], db)
    eq(ok(["list"], db), "#2    p3  b\n#3    p3  c\n#4    p3  d\n", "list")


@check("new", "show and edit reach the note they name")
def _():
    db = fresh_db()
    three(db)
    ok(["delete", "1"], db)
    ok(["add", "d"], db)
    eq(ok(["show", "3"], db).splitlines()[0], "#3 c", "show 3")
    eq(ok(["show", "4"], db).splitlines()[0], "#4 d", "show 4")
    ok(["edit", "3", "--title", "C"], db)
    eq(ok(["list"], db), "#2    p3  b\n#3    p3  C\n#4    p3  d\n", "list after edit")


@check("new", "deleting a middle note: the next id is still above the largest")
def _():
    db = fresh_db()
    three(db)
    ok(["delete", "2"], db)
    eq(ok(["add", "d"], db), "added #4\n", "add after deleting #2")
    eq(ok(["add", "e"], db), "added #5\n", "second add")


@check("new", "after deleting every note but one, the next id is above that one")
def _():
    db = fresh_db()
    three(db)
    ok(["delete", "1"], db)
    ok(["delete", "2"], db)
    eq(ok(["add", "d"], db), "added #4\n", "add")
    eq(run(["delete", "1"], db), (1, "", "error: no note with id 1\n"), "deleted id stays missing")
    eq(ok(["list"], db), "#3    p3  c\n#4    p3  d\n", "list")


sys.exit(main())
