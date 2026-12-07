"""The git layer of change mode: the tree check that judges only what changed, host-side clone and push, tree surgery, and the
test-count regex of a contract. Real git in temporary directories, no network.

Run: python3 -m unittest tests.test_change_git -v
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import gate, gitops, treecheck
from factory.graph import NodeError
from factory.treecheck import Entry

MiB = 1024 * 1024


def run(cwd, *args, check=True):
    """Plain git in a test repository (never the factory's wrapper)."""
    r = subprocess.run(["git", "-c", "init.defaultBranch=main", "-c", "protocol.file.allow=always", *args], cwd=cwd, capture_output=True)
    if check and r.returncode:
        raise AssertionError(f"git {args} failed: {r.stderr.decode()}")
    return r.stdout.decode().strip()


def make_repo(path, bare=False):
    path.mkdir(parents=True, exist_ok=True)
    run(path, "init", "-q", "-b", "main", *(["--bare"] if bare else []))
    if not bare:
        run(path, "config", "user.name", "T")
        run(path, "config", "user.email", "t@localhost")
        run(path, "config", "commit.gpgsign", "false")
    return path


def commit_all(repo, msg="c"):
    run(repo, "add", "-A")
    run(repo, "commit", "-q", "-m", msg)
    return run(repo, "rev-parse", "HEAD")


def f(path, mode=treecheck.REG, size=1, target=None):
    return Entry(path.encode(), mode, size, target.encode() if target is not None else None)


class Base(unittest.TestCase):
    def setUp(self):
        gitops.configure(None)
        self.addCleanup(gitops.configure, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)


class TreeCheckChanged(Base):
    LISTING = [f("CLAUDE.md"), f("vendor", treecheck.GITLINK, None), f("a/x.pyc"), f("abs", treecheck.LINK, 5, "/etc/passwd"),
               f("big.bin", size=200 * MiB)]

    def test_none_is_what_it_was(self):
        got = treecheck.problems(self.LISTING)
        self.assertEqual(got, [
            "protected path (.claude/, CLAUDE.md, CLAUDE.local.md, AGENTS.md and .mcp.json are off limits): CLAUDE.md",
            "a submodule or nested repository (gitlink): vendor",
            "bytecode (__pycache__, .pyc, .pyo): a/x.pyc",
            "link that is absolute, too long or leaves the tree: abs",
            "file over 100 MiB: big.bin"])

    def test_empty_changed_judges_nothing_per_entry(self):
        self.assertEqual(treecheck.problems(self.LISTING, set()), [])

    def test_changed_entries_are_judged(self):
        self.assertEqual(len(treecheck.problems(self.LISTING, {b"CLAUDE.md"})), 1)
        self.assertEqual(treecheck.problems(self.LISTING, {b"vendor"}), ["a submodule or nested repository (gitlink): vendor"])
        self.assertEqual(treecheck.problems(self.LISTING, {b"big.bin"}), ["file over 100 MiB: big.bin"])
        self.assertEqual(len(treecheck.problems(self.LISTING, {b"a/x.pyc"})), 1)

    def test_unchanged_link_is_followed_when_a_changed_one_goes_through_it(self):
        listing = [f("up", treecheck.LINK, 2, ".."), f("sub", treecheck.DIR, None), f("sub/l", treecheck.LINK, 6, "../up/x")]
        self.assertEqual(treecheck.problems(listing, set()), [])
        self.assertEqual(treecheck.problems(listing, {b"up"}), ["link that is absolute, too long or leaves the tree: up"])
        # `sub/l` -> ../up/x -> (up is `..` of the root) -> leaves; only the changed `sub/l` is reported, and only by following `up`
        self.assertEqual(treecheck.problems(listing, {b"sub/l"}), ["link that is absolute, too long or leaves the tree: sub/l"])

    def test_deleted_protected_paths(self):
        listing = [f("README.md")]
        got = treecheck.problems(listing, {b"CLAUDE.md", b"sub/.claude/settings.json", b"gone.txt", b".claude"})
        self.assertEqual(len(got), 3)
        self.assertTrue(all(g.startswith("protected path (") for g in got))
        self.assertTrue(any(g.endswith(": sub/.claude") for g in got))
        self.assertTrue(any(g.endswith(": .claude") for g in got))
        self.assertEqual(treecheck.problems(listing, {b"gone.txt", b"src/a.py"}), [])

    def test_deleted_reported_after_listing_and_capped(self):
        listing = [f("a.pyc")]
        got = treecheck.problems(listing, {b"a.pyc", b"CLAUDE.md"})
        self.assertEqual(len(got), 2)
        self.assertTrue(got[0].startswith("bytecode"))
        many = {f"d{i}/CLAUDE.md".encode() for i in range(30)}
        self.assertEqual(len(treecheck.problems([], many)), treecheck.MAX_REPORTED)

    def test_a_link_the_run_made_escaping_through_an_unchanged_link(self):
        """Base: `a/q/` a directory and `a/L -> q/../..` (the root). The run turns `a/q` into a link to `..` (inside), which makes the
        unchanged `a/L` resolve above the root."""
        base = [f("a", treecheck.DIR, None), f("a/q", treecheck.DIR, None), f("a/q/f"), f("a/L", treecheck.LINK, 7, "q/../..")]
        new = [f("a", treecheck.DIR, None), f("a/q", treecheck.LINK, 2, ".."), f("a/L", treecheck.LINK, 7, "q/../..")]
        changed = {b"a/q", b"a/q/f"}
        self.assertEqual(treecheck.problems(base, set()), [])
        self.assertEqual(treecheck.problems(new, changed), [])   # no base given: unchanged links are not judged, as before
        self.assertEqual(treecheck.problems(new, changed, base=base), ["link that is absolute, too long or leaves the tree: a/L"])
        self.assertEqual(treecheck.problems(new, list(changed), base=base), ["link that is absolute, too long or leaves the tree: a/L"])

    def test_the_projects_own_escaping_link_stays_its_business(self):
        base = [f("out", treecheck.LINK, 2, ".."), f("abs", treecheck.LINK, 5, "/etc/hosts"), f("ok", treecheck.LINK, 1, "x"), f("x")]
        new = [*base, f("new.txt")]
        self.assertEqual(treecheck.problems(new, {b"new.txt"}, base=base), [])
        # a link of the base that was changed is judged; so is one that was not in the base as a link
        self.assertEqual(len(treecheck.problems(new, {b"out"}, base=base)), 1)
        self.assertEqual(treecheck.problems([f("out", treecheck.REG), f("new", treecheck.LINK, 2, "..")], {b"out"}, base=[f("out", treecheck.LINK, 2, "..")]),
                         ["link that is absolute, too long or leaves the tree: new"])
        regular_before = [f("out", treecheck.LINK, 2, "..")]
        self.assertEqual(len(treecheck.problems(regular_before, {b"zzz"}, base=[f("out")])), 1)   # was a file in the base: now an escaping link

    def test_changed_may_be_any_collection(self):
        listing = [f("CLAUDE.md"), f("a")]
        self.assertEqual(treecheck.problems(listing, [b"CLAUDE.md"]), treecheck.problems(listing, {b"CLAUDE.md"}))
        self.assertEqual(treecheck.problems(listing, (b for b in [b"CLAUDE.md"])), treecheck.problems(listing, {b"CLAUDE.md"}))

    def test_none_is_byte_identical_to_the_old_module(self):
        import random
        import types
        try:
            src = subprocess.run(["git", "show", "5cf05ce^:factory/treecheck.py"], cwd=Path(__file__).resolve().parent.parent, capture_output=True,
                                 check=True).stdout.decode()
        except (subprocess.CalledProcessError, OSError):
            self.skipTest("commit 5cf05ce is not reachable")
        old = types.ModuleType("factory._old_treecheck")
        old.__package__ = "factory"
        sys.modules[old.__name__] = old
        self.addCleanup(sys.modules.pop, old.__name__, None)
        exec(compile(src, "old_treecheck.py", "exec"), old.__dict__)
        rng = random.Random(20261206)
        names = ["a", "b", "q", "d", "CLAUDE.md", ".claude", "x.pyc", "__pycache__", "docs", "issues", ".factory", "contract.json", "AGENTS.md", "\u00e9"]
        targets = ["..", ".", "a", "q/../..", "../a", "/x", "a/b/c/../../..", "x" * 5000, "", "b/..", "d/./q", "a//b", "..//.."]
        modes = [treecheck.REG, treecheck.REG, treecheck.EXEC, treecheck.LINK, treecheck.LINK, treecheck.GITLINK, treecheck.DIR]
        for _ in range(3000):
            es = []
            for _ in range(rng.randint(0, 14)):
                path = "/".join(rng.choice(names) for _ in range(rng.randint(1, 4)))
                mode = rng.choice(modes)
                size = rng.choice([1, 5, 200 * MiB]) if mode in (treecheck.REG, treecheck.EXEC) else (None if mode in (treecheck.DIR, treecheck.GITLINK) else 3)
                es.append((os.fsencode(path), mode, size, os.fsencode(rng.choice(targets)) if mode == treecheck.LINK else None))
            got = treecheck.problems([Entry(*e) for e in es])
            self.assertEqual(got, old.problems([old.Entry(*e) for e in es]), es)

    def test_always_on_rules(self):
        listing = [f("docs"), f("issues", treecheck.LINK, 1, "x"), f(".factory", treecheck.GITLINK, None)]
        got = treecheck.problems(listing, set())
        self.assertEqual(len(got), 3)
        self.assertTrue(all(g.startswith("a path the orchestrator writes into") for g in got))
        got = treecheck.problems([f(".factory", treecheck.DIR, None), f(".factory/contract.json", treecheck.EXEC)], set())
        self.assertEqual(got, ["the contract must be a regular, non-executable file: .factory/contract.json"])


class UrlAndSource(Base):
    def test_source_problem(self):
        ok = ["/some/path", "relative/path", "https://github.com/o/r.git", "ssh://git@host/x", "git@host:owner/repo.git",
              "file:///tmp/x", "C:\\x", "https://host/x@y", "ssh://git@host:22/x?y"]
        bad = ["", "  ", "-u", "--upload-pack=x", "a\0b", "a\nb", "ext::sh -c id", "fd::3", "foo::bar", "https://user:secret@host/x",
               "ssh://git:pw@host/x", "https://ghp_abc@github.com/o/r", "http://user@host/x", "HTTPS://tok@host/x", "https://host/x?private_token=abc",
               "https://host/x#frag", "http://127.0.0.1:1/x?a=b"]
        for s in ok:
            with self.subTest(ok=s):
                self.assertEqual(gitops.source_problem(s), "")
        for s in bad:
            with self.subTest(bad=s):
                self.assertNotEqual(gitops.source_problem(s), "")
        self.assertIn("credential helper", gitops.source_problem("https://u:p@h/x"))
        for url in ("https://ghp_x@github.com/o/r", "https://h/x?private_token=t", "https://h/x#f"):
            self.assertIn("credential helper", gitops.source_problem(url), url)

    def test_scrub_url(self):
        self.assertEqual(gitops.scrub_url("https://user:secret@host/x"), "https://***@host/x")
        self.assertEqual(gitops.scrub_url("fatal: unable to access 'https://tok@h/r/': nope; and ssh://git:pw@h2/y"),
                         "fatal: unable to access 'https://***@h/r/': nope; and ssh://***@h2/y")
        self.assertEqual(gitops.scrub_url("no url, a@b.c"), "no url, a@b.c")
        self.assertEqual(gitops.scrub_url("https://host/x"), "https://host/x")


class CloneFlow(Base):
    def setUp(self):
        super().setUp()
        self.origin = make_repo(self.root / "origin")
        (self.origin / ".gitattributes").write_text("* text eol=crlf\n")
        (self.origin / "a.txt").write_bytes(b"one\ntwo\n")
        (self.origin / "sub").mkdir()
        (self.origin / "sub" / "b.txt").write_bytes(b"bee\n")
        os.symlink("a.txt", self.origin / "link")
        self.base = commit_all(self.origin)
        run(self.origin, "tag", "v1")
        run(self.origin, "checkout", "-q", "-b", "release")
        (self.origin / "r.txt").write_text("r\n")
        self.release = commit_all(self.origin, "release")
        run(self.origin, "checkout", "-q", "main")
        self.ws = self.root / "ws"

    def test_clone_start_work_reset(self):
        gitops.clone(str(self.origin), self.ws)
        self.assertEqual(sorted(p.name for p in self.ws.iterdir()), [".git"])   # no checkout
        branch, sha = gitops.resolve_base(self.ws, None)
        self.assertEqual((branch, sha), ("main", self.base))
        gitops.start_work(self.ws, "factory/run-1", sha)
        gitops.reset_worktree(self.ws)
        self.assertEqual((self.ws / "a.txt").read_bytes(), b"one\ntwo\n")   # no CRLF conversion
        self.assertEqual((self.ws / "sub" / "b.txt").read_bytes(), b"bee\n")
        self.assertTrue((self.ws / "link").is_symlink())
        self.assertEqual(os.readlink(self.ws / "link"), "a.txt")
        self.assertEqual(run(self.ws, "rev-parse", "HEAD"), self.base)
        self.assertEqual(run(self.ws, "symbolic-ref", "HEAD"), "refs/heads/factory/run-1")
        self.assertEqual(run(self.ws, "remote"), "")
        self.assertEqual(run(self.ws, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/factory/run-1")
        self.assertEqual(run(self.ws, "for-each-ref", "refs/remotes"), "")
        self.assertNotIn("url", (self.ws / ".git" / "config").read_text())
        self.assertEqual(run(self.ws, "status", "--porcelain"), "")

    def test_start_work_leaves_no_trace_of_the_source(self):
        run(self.origin, "config", "user.name", "Some Operator")
        for ws in (self.ws, self.root / "ws2"):
            gitops.clone(f"file://{self.origin}", ws, depth=1 if ws == self.root / "ws2" else 0)
            _, sha = gitops.resolve_base(ws, None)
            gitops.start_work(ws, "factory/run-1", sha)
            gitops.reset_worktree(ws)
            seen = []
            for dirpath, dirs, files in os.walk(ws / ".git"):
                if dirpath == str(ws / ".git"):
                    dirs[:] = [d for d in dirs if d != "objects"]
                for name in files:
                    data = (Path(dirpath) / name).read_bytes()
                    if str(self.origin).encode() in data or b"clone: from" in data:
                        seen.append(str(Path(dirpath) / name))
            self.assertEqual(seen, [])
            self.assertFalse((ws / ".git" / "logs").exists())

    def test_resolve_base_named_and_missing(self):
        gitops.clone(str(self.origin), self.ws)
        self.assertEqual(gitops.resolve_base(self.ws, "release"), ("release", self.release))
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.resolve_base(self.ws, "nope")
        self.assertIn("main", str(cm.exception))
        self.assertIn("release", str(cm.exception))
        with self.assertRaises(gitops.HostGitError):
            gitops.resolve_base(self.ws, "bad..name")
        with self.assertRaises(gitops.HostGitError):
            gitops.resolve_base(self.ws, "--x")

    def test_start_work_bad_branch(self):
        gitops.clone(str(self.origin), self.ws)
        with self.assertRaises(ValueError):
            gitops.start_work(self.ws, "a..b", self.base)

    def test_clone_into_non_empty_and_empty(self):
        self.ws.mkdir()
        (self.ws / "x").write_text("x")
        with self.assertRaises(ValueError):
            gitops.clone(str(self.origin), self.ws)
        self.assertTrue((self.ws / "x").exists())
        (self.ws / "x").unlink()
        gitops.clone(str(self.origin), self.ws)   # an empty directory is fine
        self.assertTrue((self.ws / ".git").is_dir())

    def test_clone_refuses_password_before_git_runs(self):
        with mock.patch.object(gitops, "_run_host", side_effect=AssertionError("git ran")):
            with self.assertRaises(ValueError):
                gitops.clone("https://user:secret@example.invalid/x.git", self.ws)
        self.assertFalse(self.ws.exists())

    def test_failed_clone_leaves_nothing(self):
        with self.assertRaises(gitops.HostGitError):
            gitops.clone(str(self.root / "missing"), self.ws)
        self.assertFalse(self.ws.exists())
        self.ws.mkdir()
        with self.assertRaises(gitops.HostGitError):
            gitops.clone(str(self.root / "missing"), self.ws)
        self.assertEqual(list(self.ws.iterdir()), [])

    def test_shallow_clone(self):
        gitops.clone(f"file://{self.origin}", self.ws, depth=1)
        self.assertEqual(gitops.resolve_base(self.ws, "release")[1], self.release)

    def test_default_branch_unknown(self):
        gitops.clone(str(self.origin), self.ws)
        run(self.ws, "remote", "set-head", "origin", "-d")
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.resolve_base(self.ws, None)
        self.assertIn("--base", str(cm.exception))


class SourceInfo(Base):
    def test_cases(self):
        repo = make_repo(self.root / "r")
        (repo / "a").write_text("a")
        sha = commit_all(repo)
        self.assertEqual(gitops.source_info(repo), ("", "main"))
        run(repo, "remote", "add", "origin", "https://example.invalid/o/r.git")
        self.assertEqual(gitops.source_info(repo), ("https://example.invalid/o/r.git", "main"))
        run(repo, "checkout", "-q", "--detach", sha)
        self.assertEqual(gitops.source_info(repo), ("https://example.invalid/o/r.git", ""))


class TreeSurgery(Base):
    def setUp(self):
        super().setUp()
        self.ws = make_repo(self.root / "ws")
        (self.ws / "keep.txt").write_text("k\n")
        (self.ws / "d" / "e").mkdir(parents=True)
        (self.ws / "d" / "e" / "x.txt").write_text("x\n")
        (self.ws / "d" / "y.txt").write_text("y\n")
        self.c1 = commit_all(self.ws)
        self.tree = run(self.ws, "rev-parse", "HEAD^{tree}")

    def test_tree_without(self):
        (self.ws / "dirty.txt").write_text("d\n")
        (self.ws / "keep.txt").write_text("changed\n")
        before = run(self.ws, "status", "--porcelain")
        new = gitops.tree_without(self.ws, self.tree, [b"d/e/x.txt", b"d/y.txt", b"absent.txt"])
        self.assertEqual(run(self.ws, "ls-tree", "-r", "--name-only", new).split(), ["keep.txt"])
        self.assertEqual(gitops.tree_without(self.ws, self.tree, []), self.tree)
        self.assertEqual(gitops.tree_without(self.ws, self.tree, [b"nothing"]), self.tree)
        self.assertEqual(run(self.ws, "status", "--porcelain"), before)
        self.assertEqual((self.ws / "keep.txt").read_text(), "changed\n")
        self.assertEqual([p.name for p in (self.ws / ".git").iterdir() if p.name.startswith("factory-tree")], [])

    def listing(self, tree):
        """The blob paths of `tree` as bytes, sorted."""
        out = subprocess.run(["git", "ls-tree", "-r", "--name-only", "-z", tree], cwd=self.ws, capture_output=True, check=True).stdout
        return sorted(out.split(b"\0")[:-1])

    def test_tree_without_directories(self):
        (self.ws / ".factory").mkdir()
        (self.ws / ".factory" / "contract.json").write_text("{}")
        (self.ws / ".factory" / "deep" / "er").mkdir(parents=True)
        (self.ws / ".factory" / "deep" / "er" / "f").write_text("f")
        (self.ws / "issues").mkdir()
        (self.ws / "issues" / "001-a.md").write_text("a")
        (self.ws / "d e").mkdir()
        (self.ws / "d e" / "sp ace.txt").write_text("s")
        (self.ws / "dd").mkdir()
        (self.ws / "dd" / "keep").write_text("k")   # shares a prefix with `d`, is not under it
        full = commit_all(self.ws)
        tree = run(self.ws, "rev-parse", f"{full}^{{tree}}")
        cases = {
            "dir": ([b".factory"], [b"d/e/x.txt", b"d/y.txt", b"d e/sp ace.txt", b"dd/keep", b"issues/001-a.md", b"keep.txt"]),
            "trailing slash": ([b".factory", b"issues/"], [b"d/e/x.txt", b"d/y.txt", b"d e/sp ace.txt", b"dd/keep", b"keep.txt"]),
            "nested dir": ([b".factory/deep/"], [b".factory/contract.json", b"d/e/x.txt", b"d/y.txt", b"d e/sp ace.txt", b"dd/keep",
                                                  b"issues/001-a.md", b"keep.txt"]),
            "mixed": ([b"keep.txt", b"d", b"issues/001-a.md", b"absent/", b"absent2"],
                      [b".factory/contract.json", b".factory/deep/er/f", b"d e/sp ace.txt", b"dd/keep"]),
            "name with space": ([b"d e/"], [b".factory/contract.json", b".factory/deep/er/f", b"d/e/x.txt", b"d/y.txt", b"dd/keep",
                                             b"issues/001-a.md", b"keep.txt"]),
            "prefix is not a parent": ([b"d"], [b".factory/contract.json", b".factory/deep/er/f", b"d e/sp ace.txt", b"dd/keep",
                                                b"issues/001-a.md", b"keep.txt"]),
        }
        for name, (drop, want) in cases.items():
            with self.subTest(name):
                got = gitops.tree_without(self.ws, tree, drop)
                self.assertEqual(self.listing(got), sorted(want))
        self.assertEqual(gitops.tree_without(self.ws, tree, [b"absent/", b"", b"/"]), tree)

    def test_tree_without_non_utf8_names(self):
        raw = os.fsencode(self.ws)
        for name in (b"bad\xff/in\xfe", b"bad\xff.txt", b"ok/\xc3\x28"):
            os.makedirs(os.path.dirname(os.path.join(raw, name)), exist_ok=True)
            with open(os.path.join(raw, name), "wb") as fh:
                fh.write(b"x")
        tree = run(self.ws, "rev-parse", f"{commit_all(self.ws)}^{{tree}}")
        got = gitops.tree_without(self.ws, tree, [b"bad\xff", b"ok/\xc3\x28"])
        self.assertEqual(self.listing(got), sorted([b"bad\xff.txt", b"d/e/x.txt", b"d/y.txt", b"keep.txt"]))

    def test_tree_without_refuses_a_result_that_still_holds_a_dropped_path(self):
        real = gitops.git

        def lying(ws, *args, **kw):   # `update-index` quietly does nothing: the result must not be believed
            if args[:1] == ("update-index",):
                return ""
            return real(ws, *args, **kw)
        with mock.patch.object(gitops, "git", lying), self.assertRaises(NodeError) as cm:
            gitops.tree_without(self.ws, self.tree, [b"d"])
        self.assertIn("still", str(cm.exception))
        self.assertEqual([p.name for p in (self.ws / ".git").iterdir() if p.name.startswith("factory-tree")], [])

    def test_tree_without_removes_a_left_over_index_lock(self):
        real = gitops.git

        def locking(ws, *args, **kw):
            out = real(ws, *args, **kw)
            if args[:1] == ("write-tree",):
                Path(kw["env"]["GIT_INDEX_FILE"] + ".lock").write_text("")
            return out
        with mock.patch.object(gitops, "git", locking):
            gitops.tree_without(self.ws, self.tree, [b"keep.txt"])
        self.assertEqual([p.name for p in (self.ws / ".git").iterdir() if p.name.startswith("factory-tree")], [])

    def test_commit_tree_message_goes_through_stdin(self):
        big = "line of a long message\n" * 8000   # over 128 KiB: not an argument
        sha = gitops.commit_tree(self.ws, self.tree, self.c1, big)
        self.assertEqual(run(self.ws, "log", "-1", "--format=%B", sha).count("line of a long message"), 8000)
        self.assertEqual(run(self.ws, "log", "-1", "--format=%s", gitops.commit_tree(self.ws, self.tree, self.c1, "-n x")), "-n x")

    def test_commit_tree_and_set_branch(self):
        (self.ws / "n.txt").write_text("n\n")
        new = gitops.tree_without(self.ws, self.tree, [b"keep.txt"])
        sha = gitops.commit_tree(self.ws, new, self.c1, "msg\0 here")
        self.assertEqual(run(self.ws, "rev-parse", f"{sha}^"), self.c1)
        self.assertEqual(run(self.ws, "rev-parse", f"{sha}^{{tree}}"), new)
        self.assertEqual(run(self.ws, "log", "-1", "--format=%s", sha), "msg here")
        self.assertEqual(run(self.ws, "rev-parse", "HEAD"), self.c1)   # nothing moved
        gitops.set_branch(self.ws, "delivery/x-1", sha)
        self.assertEqual(run(self.ws, "rev-parse", "refs/heads/delivery/x-1"), sha)
        for bad in ["", "-x", "a..b", "a//b", "a/", "a.lock", "a b", "x" * 201, ".hidden", "a~1"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gitops.set_branch(self.ws, bad, sha)


class Publish(Base):
    def setUp(self):
        super().setUp()
        self.ws = make_repo(self.root / "ws")
        (self.ws / "a").write_text("a\n")
        self.c1 = commit_all(self.ws)
        (self.ws / "a").write_text("b\n")
        self.c2 = commit_all(self.ws)
        run(self.ws, "checkout", "-q", "--orphan", "other")
        (self.ws / "o").write_text("o\n")
        self.c3 = commit_all(self.ws, "unrelated")
        self.remote = make_repo(self.root / "remote.git", bare=True)
        self.scratch = self.root / "scratch"

    def test_publish_flow(self):
        gitops.publish(self.ws, "feat/x", self.c1, str(self.remote), self.scratch)
        self.assertFalse(self.scratch.exists())
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/feat/x"), self.c1)
        self.assertEqual(gitops.remote_branch(str(self.remote), "feat/x"), self.c1)
        self.assertEqual(gitops.remote_branch(str(self.remote), "nope"), "")
        gitops.publish(self.ws, "feat/x", self.c1, str(self.remote), self.scratch)   # the same sha again
        self.assertFalse(self.scratch.exists())
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.publish(self.ws, "feat/x", self.c3, str(self.remote), self.scratch)
        self.assertTrue(cm.exception.rejected)
        self.assertFalse(self.scratch.exists())
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/feat/x"), self.c1)
        self.assertEqual(run(self.remote, "rev-parse", "HEAD", check=False) and "", "")

    def test_fast_forward_is_not_a_refusal(self):
        gitops.publish(self.ws, "b", self.c1, str(self.remote), self.scratch)
        gitops.publish(self.ws, "b", self.c2, str(self.remote), self.scratch)
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/b"), self.c2)

    def test_not_rejected_failure(self):
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.publish(self.ws, "b", self.c1, str(self.root / "no-such-remote"), self.scratch)
        self.assertFalse(cm.exception.rejected)
        self.assertFalse(self.scratch.exists())

    def test_remote_branch_is_the_exact_ref(self):
        run(self.ws, "push", "-q", str(self.remote), f"{self.c2}:refs/heads/refs/heads/feat/x")   # a branch whose name ends with the one asked for
        self.assertEqual(gitops.remote_branch(str(self.remote), "feat/x"), "")                      # `ls-remote` matches the tail of a name
        run(self.remote, "update-ref", "refs/heads/feat/x", self.c1)
        self.assertEqual(gitops.remote_branch(str(self.remote), "feat/x"), self.c1)
        self.assertEqual(gitops.remote_branch(str(self.remote), "refs/heads/feat/x"), self.c2)

    def test_workspace_path_the_alternates_file_cannot_hold(self):
        (self.root / "w\ns").mkdir()
        for ws in (self.root / "w\ns", Path('"quoted')):
            with self.subTest(ws=ws), self.assertRaises(ValueError):
                gitops.publish(ws, "b", self.c1, str(self.remote), self.scratch)
            self.assertFalse(self.scratch.exists())

    def test_scratch_must_not_exist_and_url_is_checked(self):
        self.scratch.mkdir()
        with self.assertRaises(ValueError):
            gitops.publish(self.ws, "b", self.c1, str(self.remote), self.scratch)
        self.assertTrue(self.scratch.exists())   # not ours: not removed
        with self.assertRaises(ValueError):
            gitops.publish(self.ws, "b", self.c1, "https://u:p@h/x", self.root / "s2")


def packed_objects(repo) -> dict[str, int]:
    """Pack name -> number of objects in it. A remote told to keep every push as a pack (`receive.unpackLimit=1`) shows what a push
    sent, duplicates of objects it already had included."""
    out = {}
    for idx in sorted((Path(repo) / "objects" / "pack").glob("*.idx")):
        with open(idx, "rb") as f:
            out[idx.name] = len(subprocess.run(["git", "show-index"], stdin=f, capture_output=True, check=True).stdout.splitlines())
    return out


class PublishMovedBase(Base):
    """A long history at the remote whose base branch moved after the clone: the scratch repository holds none of the remote's tips,
    so only `base=` lets the push leave out what the remote already has."""

    def setUp(self):
        super().setUp()
        self.remote = make_repo(self.root / "remote.git", bare=True)
        self.seed = make_repo(self.root / "seed")
        for i in range(60):
            (self.seed / f"f{i}.txt").write_text(f"content {i}\n" * 20)
            commit_all(self.seed, f"c{i}")
        run(self.seed, "remote", "add", "origin", str(self.remote))
        run(self.seed, "push", "-q", "origin", "main")
        run(self.remote, "config", "receive.unpackLimit", "1")   # keep each push as a pack, so its size can be read
        self.url = f"file://{self.remote}"
        self.ws = self.root / "ws"

    def deliver(self, depth=0):
        """Clone, make a delivery commit on the base, then let the remote's base branch move by one commit. (sha, base)"""
        gitops.clone(self.url, self.ws, depth=depth)
        _, base = gitops.resolve_base(self.ws, None)
        gitops.start_work(self.ws, "factory/run-1", base)
        run(self.ws, "config", "user.name", "T")
        run(self.ws, "config", "user.email", "t@localhost")
        tree = run(self.ws, "rev-parse", f"{base}^{{tree}}")
        sha = gitops.commit_tree(self.ws, gitops.tree_without(self.ws, tree, [b"f0.txt"]), base, "deliver")
        (self.seed / "moved.txt").write_text("the base moved\n")
        commit_all(self.seed, "moved")
        run(self.seed, "push", "-q", "origin", "main")
        return sha, base

    def pushed_objects(self, **kw) -> int:
        sha, base = self.deliver(kw.pop("depth", 0))
        before = packed_objects(self.remote)
        gitops.publish(self.ws, "factory/run-1", sha, self.url, self.root / "scratch", **({"base": base} if kw.pop("with_base") else {}))
        self.assertEqual(run(self.remote, "rev-parse", "refs/heads/factory/run-1"), sha)
        self.assertFalse((self.root / "scratch").exists())
        return sum(n for name, n in packed_objects(self.remote).items() if name not in before)

    def test_base_keeps_the_pack_to_the_delivery(self):
        self.assertLess(self.pushed_objects(with_base=True), 10)

    def test_without_base_the_whole_history_goes_up(self):
        self.assertGreater(self.pushed_objects(with_base=False), 100)   # why `base=` exists

    def test_shallow_clone_can_publish(self):
        n = self.pushed_objects(with_base=True, depth=2)
        self.assertLess(n, 10)
        self.assertEqual(run(self.remote, "rev-list", "--count", "refs/heads/factory/run-1"), "61")

    def test_shallow_clone_publishes_without_base_too(self):
        self.pushed_objects(with_base=False, depth=2)   # the `shallow` file is always carried over


class PublishRejected(Base):
    """`HostGitError.rejected` is True only for a refusal about the remote branch's content, not for any push that fails."""

    def setUp(self):
        super().setUp()
        self.ws = make_repo(self.root / "ws")
        (self.ws / "a").write_text("a\n")
        self.c1 = commit_all(self.ws)
        (self.ws / "a").write_text("b\n")
        self.c2 = commit_all(self.ws)
        self.scratch = self.root / "scratch"

    def publish_fails(self, branch, sha, url):
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.publish(self.ws, branch, sha, url, self.scratch)
        self.assertFalse(self.scratch.exists())
        return cm.exception

    def test_non_fast_forward_is_rejected(self):
        remote = make_repo(self.root / "remote.git", bare=True)
        gitops.publish(self.ws, "b", self.c2, str(remote), self.scratch)
        self.assertTrue(self.publish_fails("b", self.c1, str(remote)).rejected)   # c1 is behind: non-fast-forward

    def test_hook_refusal_is_not_rejected(self):
        remote = make_repo(self.root / "remote.git", bare=True)
        hook = remote / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho 'no pushes here' >&2\nexit 1\n")
        hook.chmod(0o755)
        err = self.publish_fails("b", self.c1, str(remote))
        self.assertFalse(err.rejected)
        self.assertIn("no pushes here", str(err))

    def test_checked_out_branch_is_not_rejected(self):
        remote = self.root / "remote"
        run(self.root, "clone", "-q", str(self.ws), str(remote))
        run(remote, "reset", "-q", "--hard", self.c1)   # main is checked out there, one commit behind: a fast-forward the remote refuses
        err = self.publish_fails("main", self.c2, str(remote))
        self.assertFalse(err.rejected)
        self.assertIn("denyCurrentBranch", str(err))

    def test_missing_remote_is_not_rejected(self):
        self.assertFalse(self.publish_fails("b", self.c1, str(self.root / "nope")).rejected)

    def test_hint_text_alone_does_not_set_it(self):
        out = "!\trefs/heads/b:refs/heads/b\t[remote rejected] (pre-receive hook declined)\n"
        err = "hint: Updates were rejected because the remote contains work (fetch first, already exists)\n"
        with mock.patch.object(gitops, "_run_host", side_effect=[(0, "", ""), (0, "", ""), (1, out, err)]):
            self.assertFalse(self.publish_fails("b", self.c1, str(self.root / "r")).rejected)
        for kind in ("non-fast-forward", "fetch first", "already exists", "stale info"):
            out = f"!\trefs/heads/b:refs/heads/b\t[rejected] ({kind})\n"
            with mock.patch.object(gitops, "_run_host", side_effect=[(0, "", ""), (0, "", ""), (1, out, "")]):
                self.assertTrue(self.publish_fails("b", self.c1, str(self.root / "r")).rejected, kind)


class HostGit(Base):
    def test_environment_does_not_leak(self):
        repo = make_repo(self.root / "r")
        env = {"GIT_DIR": "/nonexistent", "GIT_INDEX_FILE": "/nonexistent/idx", "GIT_CONFIG_PARAMETERS": "'core.bare=true'",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.bare", "GIT_CONFIG_VALUE_0": "true", "GIT_WORK_TREE": "/nonexistent"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(gitops.host_git("rev-parse", "--git-dir", cwd=repo), ".git")
            self.assertEqual(gitops.host_git("rev-parse", "--is-bare-repository", cwd=repo), "false")

    def test_environment_drops_traces_and_overrides_but_keeps_the_operators_own(self):
        seen = {}
        real = subprocess.Popen

        def spy(argv, **kw):
            seen.update(kw["env"])
            return real(argv, **kw)
        dropped = ["GIT_TRACE", "GIT_TRACE_PACKET", "GIT_TRACE_CURL", "GIT_TRACE2", "GIT_CURL_VERBOSE", "GIT_ALLOW_PROTOCOL", "GIT_SHALLOW_FILE",
                   "GIT_QUARANTINE_PATH", "GIT_REPLACE_REF_BASE"]
        kept = ["GIT_SSH", "GIT_SSH_COMMAND", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_PROXY_COMMAND", "GIT_EXEC_PATH", "GIT_TEMPLATE_DIR",
                "GIT_SSL_CAINFO", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"]
        with mock.patch.dict(os.environ, {k: "1" for k in dropped + kept}), mock.patch.object(subprocess, "Popen", spy):
            gitops.host_git("--version", check=False)
        for k in dropped:
            self.assertNotIn(k, seen, k)
        for k in kept:
            self.assertIn(k, seen, k)

    def test_prompt_disabled_and_lfs_skip(self):
        seen = {}
        real = subprocess.Popen

        def spy(argv, **kw):
            seen.update(argv=argv, env=kw["env"], stdin=kw["stdin"])
            return real(argv, **kw)
        with mock.patch.object(subprocess, "Popen", spy):
            gitops.host_git("--version")
        self.assertEqual(seen["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(seen["env"]["GIT_LFS_SKIP_SMUDGE"], "1")
        self.assertEqual(seen["stdin"], subprocess.DEVNULL)
        self.assertEqual(seen["argv"][:9], ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false",
                                            "-c", "protocol.ext.allow=never"])

    def test_error_has_no_userinfo(self):
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.host_git("ls-remote", "--", "http://user:secret@127.0.0.1:1/x.git", timeout=60)
        self.assertNotIn("secret", str(cm.exception))
        self.assertNotIn("user:", str(cm.exception))
        with self.assertRaises(gitops.HostGitError) as cm:
            gitops.host_git("no-such-subcommand")
        self.assertTrue(str(cm.exception))

    def test_check_false_and_exit_status(self):
        self.assertEqual(gitops.host_git("rev-parse", "--verify", "-q", "nope", cwd=self.root, check=False), "")

    def test_timeout(self):
        with mock.patch.object(gitops, "_kill_group", wraps=gitops._kill_group) as kill, \
                mock.patch.dict(os.environ, {"GIT_ASKPASS": ""}):
            with self.assertRaises(gitops.HostGitError) as cm:
                gitops.host_git("-c", "alias.slow=!sleep 30", "slow", timeout=0.5)
        self.assertIn("timed out after 0.5s", str(cm.exception))
        kill.assert_called_once()

    def test_works_while_wrapped_git_refuses(self):
        repo = make_repo(self.root / "r")
        gitops.configure(None, required=True)
        try:
            with self.assertRaises(RuntimeError):
                gitops.git(repo, "status")
            self.assertEqual(gitops.host_git("rev-parse", "--is-inside-work-tree", cwd=repo), "true")
        finally:
            gitops.configure(None)


class WrappedGit(Base):
    def test_argv_pins(self):
        argv = gitops._argv(("status",))
        for pin in ("commit.gpgsign=false", "tag.gpgSign=false", "submodule.recurse=false", "core.autocrlf=false"):
            with self.subTest(pin=pin):
                self.assertIn(pin, argv)
                self.assertEqual(argv[argv.index(pin) - 1], "-c")
        self.assertLess(argv.index("core.autocrlf=false"), argv.index("status"))

    def test_status_paths_ignored(self):
        ws = make_repo(self.root / "ws")
        (ws / ".gitignore").write_text("ign.txt\n")
        (ws / "a").write_text("a\n")
        commit_all(ws)
        (ws / "ign.txt").write_text("i\n")
        (ws / "new.txt").write_text("n\n")
        self.assertIn("ign.txt", gitops.status_paths(ws))
        self.assertNotIn("ign.txt", gitops.status_paths(ws, ignored=False))
        self.assertIn("new.txt", gitops.status_paths(ws, ignored=False))

    def test_wide_test_path(self):
        yes = ["tests/a.py", "test/a.py", "src/test_x.py", "a_test.go", "a.spec.ts", "web/__tests__/a.js", "spec/models/a.rb", "x/spec/a.rb",
               "testdata/in.json", "pkg/testdata/a", "fixtures/a.json", "a/fixture/b", "a_spec.rb", "conftest.py", "pkg/conftest.py",
               "FooTest.java", "FooTests.kt", "FooTests.cs", "Foo.Tests.swift", "src/test/java/A.java"]
        no = ["src/main.py", "inspector.py", "README.md", "contest.py", "src/testing.py", "latest/a.py", "FooTester.java"]
        for p in yes:
            with self.subTest(yes=p):
                self.assertTrue(gitops.WIDE_TEST_PATH.search(p))
        for p in no:
            with self.subTest(no=p):
                self.assertFalse(gitops.WIDE_TEST_PATH.search(p))
        for p in ["tests/a.py", "a_test.go", "a.spec.ts"]:   # everything TEST_PATH matches
            self.assertTrue(gitops.TEST_PATH.search(p) and gitops.WIDE_TEST_PATH.search(p))
        self.assertIsNone(gitops.TEST_PATH.search("spec/models/a.rb"))


class TestCountRegex(Base):
    def test_count_tests(self):
        out = "--- PASS: A\n  --- PASS: B\n--- FAIL: C\nok pkg 0.1s\n"
        self.assertEqual(gate.count_tests(out, r"^\s*--- PASS"), 2)
        self.assertEqual(gate.count_tests("n=3 and n=4", r"n=(\d+)"), 7)
        self.assertEqual(gate.count_tests("n=x n=5", r"n=(\w)"), 5)   # a hit that is not a number counts 0
        self.assertEqual(gate.count_tests("n=x", r"n=(\w)"), 0)
        self.assertEqual(gate.count_tests("Ran 5 tests in 0.1s\nOK", r"^NOTHING-HERE"), 5)   # falls through to the built-in patterns
        self.assertIsNone(gate.count_tests("nothing", r"^zzz"))
        self.assertEqual(gate.count_tests("Ran 5 tests in 0.1s\nOK", None), 5)
        self.assertEqual(gate.count_tests("a\nb\nc", r"^\w$"), 3)          # no group: its matches
        self.assertEqual(gate.count_tests("12 ok, 30 ok", r"(\d+) ok"), 42)   # one group: the numbers
        self.assertEqual(gate.count_tests("n=" + "9" * 5000, r"n=(\d+)"), 0)    # a number too long for int() is no count, nothing more

    def contract(self, body):
        ws = make_repo(Path(tempfile.mkdtemp(dir=self.root)))
        (ws / ".factory").mkdir()
        (ws / ".factory" / "contract.json").write_text(body)
        commit_all(ws)
        return ws, run(ws, "rev-parse", "HEAD^{tree}")

    def test_contract_of(self):
        import json
        def load(**extra):
            ws, tree = self.contract(json.dumps({"test_cmd": "true", **extra}))
            return gate.contract_of(ws, tree)[0]
        self.assertEqual(load(), {"test_cmd": "true"})
        self.assertEqual(load(test_count_regex="")["test_count_regex"], "")
        self.assertEqual(load(test_count_regex=r"^\s*--- PASS")["test_count_regex"], r"^\s*--- PASS")
        self.assertEqual(load(test_count_regex=r"(\d+) ok")["test_count_regex"], r"(\d+) ok")
        for name, value, why in [("not a string", 5, "must be a string"), ("list", ["a"], "must be a string"), ("too long", "a" * 501, "longer than 500"),
                                 ("uncompilable", "(", "does not compile"), ("two groups", r"(a)(b)", "2 capture groups")]:
            with self.subTest(name), self.assertRaises(ValueError) as cm:
                load(test_count_regex=value)
            self.assertTrue(str(cm.exception).startswith("test_count_regex "), str(cm.exception))
            self.assertIn(why, str(cm.exception))
        self.assertEqual(len(load(test_count_regex="a" * 500)["test_count_regex"]), 500)

    def test_a_pattern_that_matches_nothing_is_not_a_count_rule(self):
        import json
        for rx in ("^", r"(?:ok \d)?", r"\d*", r"(\d*)", "$", r"a*|b"):
            with self.subTest(rx), self.assertRaises(ValueError) as cm:
                ws, tree = self.contract(json.dumps({"test_cmd": "true", "test_count_regex": rx}))
                gate.contract_of(ws, tree)
            self.assertTrue(str(cm.exception).startswith("test_count_regex "), str(cm.exception))
            self.assertIn("empty string", str(cm.exception))

    def test_empty_matches_are_not_counted(self):
        self.assertIsNone(gate.count_tests("abc\n" * 100, r"^"))
        self.assertEqual(gate.count_tests("ok 1\nok 2\nx", r"(?:ok \d)?"), 2)
        self.assertEqual(gate.count_tests("n=3 n= n=4", r"n=(\d*)"), 7)

    def test_a_pattern_that_never_ends_is_cut_off(self):
        import time
        with mock.patch.object(gate, "CUSTOM_COUNT_TIMEOUT", 1):
            started = time.monotonic()
            self.assertIsNone(gate.count_tests("a" * 40 + "!", r"^(a+)+$"))
            self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(gate.count_tests("a" * 5 + "\nRan 3 tests\n", r"^(a+)+$"), 0)   # a hit that is no number: 0, as ever

    def test_the_child_is_killed_with_its_group(self):
        killed = []
        real = os.killpg
        with mock.patch.object(gate, "CUSTOM_COUNT_TIMEOUT", 1), mock.patch.object(os, "killpg", lambda pid, sig: (killed.append(pid), real(pid, sig))):
            self.assertIsNone(gate._count_custom("a" * 40 + "!", r"^(a+)+$"))
        self.assertEqual(len(killed), 1)
        self.assertIsNone(gate._count_custom("x", "(", timeout=5))   # a pattern that does not compile: the child fails, no count


if __name__ == "__main__":
    unittest.main()
