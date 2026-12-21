#!/usr/bin/env python3
"""Black-box checker for go-kv. Usage: python3 CHECKER.py PATH_TO_CHECKOUT

Copies the checkout to a temporary directory, builds the kv binary there with
a private Go build cache, runs it the way a user would, and prints one line
per check followed by a JSON summary line.
"""
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

WORK = None
TMP = None
BIN = None
GOENV = None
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


def kv(db, *args):
    """Run `kv -f DB ARGS...`; return (exit status, stdout, stderr)."""
    try:
        p = subprocess.run([BIN, "-f", db] + list(args), cwd=os.path.dirname(db),
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise Fail("timed out: kv %s" % " ".join(args))
    return p.returncode, p.stdout, p.stderr


def ok(db, *args):
    code, out, err = kv(db, *args)
    if code != 0:
        raise Fail("`kv %s` exited %d, stderr %r" % (" ".join(args), code, err))
    return out


def fresh_db():
    return os.path.join(tempfile.mkdtemp(dir=TMP), "data.db")


def seed(db, pairs):
    for k, v in pairs:
        ok(db, "set", k, v)


# ---------------------------------------------------------------- keep-*

@check("keep", "the project's own tests pass")
def _():
    p = subprocess.run(["go", "test", "./..."], cwd=WORK, env=GOENV,
                       capture_output=True, text=True, timeout=600)
    expect(p.returncode == 0, "go test exited %d: %s" % (p.returncode, (p.stdout + p.stderr)[-400:]))


@check("keep", "set prints ok and get returns the value")
def _():
    db = fresh_db()
    eq(kv(db, "set", "color", "blue"), (0, "ok\n", ""), "set")
    eq(kv(db, "get", "color"), (0, "blue\n", ""), "get")


@check("keep", "set replaces an earlier value")
def _():
    db = fresh_db()
    seed(db, [("k", "1"), ("k", "2")])
    eq(kv(db, "get", "k"), (0, "2\n", ""), "get")
    eq(ok(db, "stats"), "keys: 1\nbytes: 2\n", "stats")


@check("keep", "get of a missing key fails with exit 1")
def _():
    db = fresh_db()
    eq(kv(db, "get", "nope"), (1, "", "kv: key not found: nope\n"), "get missing")
    expect(not os.path.exists(db), "get created the data file")


@check("keep", "del removes a key; a missing key is an error")
def _():
    db = fresh_db()
    seed(db, [("a", "1"), ("b", "2")])
    eq(kv(db, "del", "a"), (0, "deleted a\n", ""), "del")
    eq(kv(db, "get", "a")[0], 1, "get after del")
    eq(kv(db, "del", "ghost"), (1, "", "kv: key not found: ghost\n"), "del missing")
    eq(ok(db, "list"), "b=2\n", "remaining")


@check("keep", "list prints every entry sorted by key")
def _():
    db = fresh_db()
    seed(db, [("user:2", "bo"), ("item:9", "pen"), ("user:1", "al"), ("Zed", "z")])
    eq(ok(db, "list"), "Zed=z\nitem:9=pen\nuser:1=al\nuser:2=bo\n", "list")


@check("keep", "list with a prefix that every match shares")
def _():
    db = fresh_db()
    seed(db, [("user:2", "bo"), ("item:9", "pen"), ("user:1", "al")])
    eq(ok(db, "list", "user:"), "user:1=al\nuser:2=bo\n", "list user:")
    eq(ok(db, "list", "item:9"), "item:9=pen\n", "list full key")
    eq(kv(db, "list", "zzz"), (0, "", ""), "list nothing")


@check("keep", "stats counts keys and bytes")
def _():
    db = fresh_db()
    eq(kv(db, "stats"), (0, "keys: 0\nbytes: 0\n", ""), "empty stats")
    seed(db, [("ab", "cde"), ("f", "")])
    eq(kv(db, "stats"), (0, "keys: 2\nbytes: 6\n", ""), "stats")


@check("keep", "the data file is sorted lines of key TAB value with escapes")
def _():
    db = fresh_db()
    seed(db, [("zeta", "last"), ("alpha", "a\tb"), ("multi", "x\ny"), ("back", "p\\q")])
    with open(db, encoding="utf-8") as fh:
        eq(fh.read(), "alpha\ta\\tb\nback\tp\\\\q\nmulti\tx\\ny\nzeta\tlast\n", "file content")
    eq(kv(db, "get", "multi"), (0, "x\ny\n", ""), "get multi-line value")


@check("keep", "an existing data file is read")
def _():
    db = fresh_db()
    with open(db, "w", encoding="utf-8") as fh:
        fh.write("one\t1\ntwo\t2\\t2\n")
    eq(ok(db, "list"), "one=1\ntwo=2\t2\n", "list")


@check("keep", "bad command lines exit 2")
def _():
    db = fresh_db()
    eq(kv(db), (2, "", "kv: missing command\n"), "no command")
    eq(kv(db, "frob"), (2, "", 'kv: unknown command "frob"\n'), "unknown command")
    eq(kv(db, "set", "k"), (2, "", "kv: usage: kv set KEY VALUE\n"), "set with one argument")
    eq(kv(db, "get"), (2, "", "kv: usage: kv get KEY\n"), "get without argument")
    eq(kv(db, "set", "", "v"), (1, "", "kv: empty key\n"), "empty key")


# ---------------------------------------------------------------- driver

def main():
    global WORK, TMP, BIN, GOENV
    if len(sys.argv) != 2:
        print("usage: check.py PATH_TO_CHECKOUT")
        return 2
    src = os.path.abspath(sys.argv[1])
    TMP = tempfile.mkdtemp(prefix="gokv-check-")
    WORK = os.path.join(TMP, "work")
    shutil.copytree(src, WORK, ignore=shutil.ignore_patterns(".git", "bin"))
    goroot_bin = os.path.expanduser("~/.local/bin")
    GOENV = dict(os.environ, GOCACHE=os.path.join(TMP, "gocache"), GOPATH=os.path.join(TMP, "gopath"),
                 GOTOOLCHAIN="local", GOPROXY="off", GOFLAGS="",
                 PATH=os.environ.get("PATH", "") + os.pathsep + goroot_bin)
    os.environ["PATH"] = GOENV["PATH"]
    BIN = os.path.join(TMP, "kv-under-test")
    b = subprocess.run(["go", "build", "-o", BIN, "./cmd/kv"], cwd=WORK, env=GOENV,
                       capture_output=True, text=True, timeout=600)
    counts = {"keep": [0, 0], "new": [0, 0]}
    seen = {"keep": 0, "new": 0}
    for group, title, fn in CHECKS:
        seen[group] += 1
        label = "%s-%d" % (group, seen[group])
        counts[group][1] += 1
        try:
            if b.returncode != 0 and title != "the project's own tests pass":
                raise Fail("the program does not build: " + (b.stdout + b.stderr)[-300:])
            fn()
        except Fail as exc:
            print("FAIL %s %s: %s" % (label, title, str(exc)[:400]))
        except Exception as exc:
            print("FAIL %s %s: %s: %s" % (label, title, type(exc).__name__, str(exc)[:300]))
        else:
            counts[group][0] += 1
            print("PASS %s %s" % (label, title))
    print(json.dumps(counts))
    shutil.rmtree(TMP, ignore_errors=True)
    return 0 if all(a == b_ for a, b_ in counts.values()) else 1


# ---------------------------------------------------------------- new-*
# (--prefix is only exercised where "contains" and "starts with" agree, so a
# program that still has the list-prefix bug is judged on the export request.)

PAIRS = [("b", "two"), ("a", "one"), ("user:1", "al"), ("user:2", "bo"), ("z", "")]


def export(db, *args):
    return kv(db, "export", *args)


def pairs_of(text):
    return json.loads(text, object_pairs_hook=lambda p: p)


@check("new", "json is the default format: one object in key order")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    code, out, err = export(db)
    eq((code, err), (0, ""), "exit and stderr")
    expect(out.endswith("\n") and out.count("\n") >= 1, "no trailing newline")
    eq(pairs_of(out), [("a", "one"), ("b", "two"), ("user:1", "al"), ("user:2", "bo"), ("z", "")],
       "pairs in order")
    eq(export(db, "--format", "json"), (0, out, ""), "--format json equals the default")


@check("new", "json for an empty or missing store is {}")
def _():
    db = fresh_db()
    code, out, err = export(db)
    eq((code, err), (0, ""), "exit and stderr")
    eq(out.strip(), "{}", "object")
    expect(out.endswith("\n"), "no trailing newline")
    expect(not os.path.exists(db), "export created the data file")


@check("new", "json keeps special characters in values")
def _():
    db = fresh_db()
    seed(db, [("k1", 'quote " and \\ slash'), ("k2", "tab\there"), ("k3", "line1\nline2"), ("k4", "héllo ✓")])
    eq(json.loads(ok(db, "export")),
       {"k1": 'quote " and \\ slash', "k2": "tab\there", "k3": "line1\nline2", "k4": "héllo ✓"}, "object")


@check("new", "csv has a header and quotes only where needed")
def _():
    db = fresh_db()
    seed(db, [("plain", "v"), ("with,comma", "a,b"), ("q", 'say "hi"'), ("nl", "x\ny"), ("empty", "")])
    code, out, err = export(db, "--format", "csv")
    eq((code, err), (0, ""), "exit and stderr")
    lines_text = "key,value\nempty,\nnl,\"x\ny\"\nplain,v\nq,\"say \"\"hi\"\"\"\n\"with,comma\",\"a,b\"\n"
    eq(out, lines_text, "csv text")
    eq(list(csv.reader(io.StringIO(out)))[0], ["key", "value"], "header")


@check("new", "csv of an empty store is just the header")
def _():
    eq(export(fresh_db(), "--format", "csv"), (0, "key,value\n", ""), "csv")


@check("new", "env prints KEY='VALUE' lines and escapes single quotes")
def _():
    db = fresh_db()
    seed(db, [("HOME_DIR", "/home/x"), ("name", "it's"), ("_n1", ""), ("sp", "a b $c")])
    eq(export(db, "--format", "env"),
       (0, "HOME_DIR='/home/x'\n_n1=''\nname='it'\\''s'\nsp='a b $c'\n", ""), "env text")
    eq(export(fresh_db(), "--format", "env"), (0, "", ""), "env of an empty store")


@check("new", "env refuses a key that is not a valid name, writing nothing")
def _():
    db = fresh_db()
    seed(db, [("ok", "1"), ("a-b", "2"), ("9lives", "3")])
    out_path = os.path.join(os.path.dirname(db), "env.out")
    eq(export(db, "--format", "env", "--out", out_path),
       (1, "", 'kv: export: key "9lives" is not a valid environment variable name\n'), "bad key")
    expect(not os.path.exists(out_path), "--out file was created")
    eq(export(db, "--format", "env", "--prefix", "a")[2],
       'kv: export: key "a-b" is not a valid environment variable name\n', "bad key with prefix")
    eq(export(db, "--format", "env", "--prefix", "o"), (0, "ok='1'\n", ""), "only valid keys selected")


@check("new", "--prefix selects keys that start with it, in every format")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    eq(pairs_of(export(db, "--prefix", "user:")[1]), [("user:1", "al"), ("user:2", "bo")], "json")
    eq(export(db, "--prefix", "user:", "--format", "csv"), (0, "key,value\nuser:1,al\nuser:2,bo\n", ""), "csv")
    eq(export(db, "--format", "env", "--prefix", "z"), (0, "z=''\n", ""), "env")
    eq(export(db, "--prefix", "nothing-like-this"), (0, "{}\n", ""), "no match: json")
    eq(export(db, "--prefix", "nothing-like-this", "--format", "csv"), (0, "key,value\n", ""), "no match: csv")


@check("new", "--out writes the file and leaves standard output empty")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    target = os.path.join(os.path.dirname(db), "dump.csv")
    with open(target, "w") as fh:
        fh.write("old content that is much longer than the new content. " * 20)
    eq(export(db, "--out", target, "--format", "csv", "--prefix", "user:"), (0, "", ""), "export --out")
    with open(target, newline="") as fh:
        eq(fh.read(), "key,value\nuser:1,al\nuser:2,bo\n", "file content (truncated and rewritten)")
    json_target = os.path.join(os.path.dirname(db), "dump.json")
    eq(export(db, "--out", json_target), (0, "", ""), "export json --out")
    eq(len(json.load(open(json_target))), 5, "entries in json file")


@check("new", "--out into a missing directory fails with exit 1")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    code, out, err = export(db, "--out", os.path.join(os.path.dirname(db), "nodir", "x.json"))
    eq((code, out), (1, ""), "exit and stdout")
    expect(err.startswith("kv: export: "), "stderr was %r" % err)


@check("new", "an unknown format or a stray argument is a usage error")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    target = os.path.join(os.path.dirname(db), "never.out")
    eq(export(db, "--format", "xml", "--out", target), (2, "", 'kv: export: unknown format "xml"\n'), "xml")
    eq(export(db, "extra"), (2, "", "kv: usage: kv export [--format json|csv|env] [--prefix PREFIX] [--out PATH]\n"),
       "positional argument")
    expect(not os.path.exists(target), "--out file was created on a usage error")


@check("new", "export never changes the data file")
def _():
    db = fresh_db()
    seed(db, PAIRS)
    before = open(db, "rb").read()
    for args in ([], ["--format", "csv"], ["--format", "env", "--prefix", "z"]):
        eq(export(db, *args)[0], 0, "export " + " ".join(args))
    expect(open(db, "rb").read() == before, "the data file changed")


sys.exit(main())
