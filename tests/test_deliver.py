"""The git side of a change run: a clone at a named commit, a commit made from a tree, the clean branch built from the work branch, and the
delivery of that branch into the owner's repository. Real git in temporary directories; no model and no network.

Every git call the tests themselves make runs with a global configuration of its own (an identity, `main` as the first branch) and never
refreshes an index (`GIT_OPTIONAL_LOCKS=0`), so what the operator has configured decides nothing and the tests' own looking changes nothing.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import deliver, gitops, treecheck
from factory.graph import NodeError


class GitCase(unittest.TestCase):
    def setUp(self):
        gitops.configure(None)
        self.addCleanup(gitops.configure, None)
        # `configure(None)` leaves the identity a sandboxed test of the same process took from the host: these tests pin the default
        self.addCleanup(setattr, gitops, "_identity", gitops._identity)
        gitops._identity = gitops.DEFAULT_IDENTITY
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.gconfig = self.root / "gitconfig"
        self.gconfig.write_text("[user]\n\tname = Test Owner\n\temail = owner@example.test\n[init]\n\tdefaultBranch = main\n"
                                "[commit]\n\tgpgsign = false\n")
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": str(self.gconfig),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "HOME": str(self.root / "home")}
        # the host's `git` calls inside the code under test read the process environment: give it the same view
        for k in [k for k in os.environ if k.startswith("GIT_")]:
            self.addCleanup(os.environ.__setitem__, k, os.environ[k])
            del os.environ[k]
        for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"):
            self.addCleanup(os.environ.pop, k, None)
        os.environ["GIT_CONFIG_GLOBAL"], os.environ["GIT_CONFIG_NOSYSTEM"] = str(self.gconfig), "1"

    def git(self, cwd, *args, check=True, stdin=None, env=None) -> str:
        # a test that reads a repository whose config names programs must not run them itself: the same pins the code under test has
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env={**self.env, **(env or {})}, input=stdin, capture_output=True)
        if check and r.returncode:
            raise AssertionError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace')}")
        return r.stdout.decode(errors="replace").strip()

    def write(self, base: Path, rel: str, data: str | bytes = "x\n", mode: int | None = None) -> Path:
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode() if isinstance(data, str) else data)
        if mode is not None:
            p.chmod(mode)
        return p

    def repo(self, name: str = "owner", files: dict[str, str] | None = None) -> Path:
        r = self.root / name
        r.mkdir(parents=True)
        self.git(r, "init", "-q")
        for rel, data in (files or {"a.txt": "a\n"}).items():
            self.write(r, rel, data)
        self.git(r, "add", "-A")
        self.git(r, "commit", "-q", "-m", "first")
        return r

    def commit(self, r: Path, msg: str = "next") -> str:
        self.git(r, "add", "-A")
        self.git(r, "commit", "-q", "--allow-empty", "-m", msg)
        return self.git(r, "rev-parse", "HEAD")

    def snapshot(self, d: Path) -> dict[str, tuple]:
        """Every path below `d` (the `.git` directory included): kind, mode and bytes or link text. A new path is a difference as well as a changed one."""
        out: dict[str, tuple] = {}
        for dirpath, dirs, files in os.walk(d):
            for n in dirs + files:
                p = Path(dirpath) / n
                st = p.lstat()
                rel = str(p.relative_to(d))
                if stat.S_ISLNK(st.st_mode):
                    out[rel] = ("link", os.readlink(p))
                elif stat.S_ISDIR(st.st_mode):
                    out[rel] = ("dir", stat.S_IMODE(st.st_mode))
                else:
                    out[rel] = ("file", stat.S_IMODE(st.st_mode), p.read_bytes(), st.st_mtime_ns)
        return out


class CloneAt(GitCase):
    def setUp(self):
        super().setUp()
        self.src = self.repo("src path", {"a.txt": "a\n", "sub/b.txt": "b\n"})
        self.first = self.git(self.src, "rev-parse", "HEAD")
        self.write(self.src, "a.txt", "a2\n")
        self.write(self.src, "run.sh", "#!/bin/sh\n", 0o755)
        os.symlink("a.txt", self.src / "link")
        self.second = self.commit(self.src, "second")
        self.dest = self.root / "builds" / "slug"

    def test_checked_out_at_the_named_commit_as_main_without_origin_hooks_or_other_refs(self):
        got = gitops.clone_at(self.src, self.dest, self.first)
        self.assertEqual(got, self.first)
        self.assertEqual(self.git(self.dest, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dest, "symbolic-ref", "HEAD"), "refs/heads/main")
        self.assertEqual((self.dest / "a.txt").read_text(), "a\n")
        self.assertFalse((self.dest / "run.sh").exists())
        self.assertEqual(self.git(self.dest, "remote"), "")
        self.assertEqual(self.git(self.dest, "for-each-ref", "--format=%(refname)"), "refs/heads/main")
        self.assertEqual(self.git(self.dest, "status", "--porcelain"), "")
        self.assertEqual(list((self.dest / ".git" / "hooks").glob("*")) if (self.dest / ".git" / "hooks").exists() else [], [])
        self.assertFalse((self.dest / ".git" / "objects" / "info" / "alternates").exists())
        self.assertFalse((self.dest / ".git" / "shallow").exists())

    def test_the_factorys_identity_is_set_as_init_sets_it_whatever_the_global_config_says(self):
        gitops.clone_at(self.src, self.dest, "HEAD")
        self.assertEqual(self.git(self.dest, "config", "--local", "user.email"), "factory@localhost")
        self.assertEqual(self.git(self.dest, "config", "--local", "user.name"), "software-factory")
        self.assertIn(".factory/events.jsonl", (self.dest / ".git" / "info" / "exclude").read_text().splitlines())
        # nothing is copied from the source's config
        self.assertNotIn("origin", (self.dest / ".git" / "config").read_text())

    def test_a_rev_can_be_a_branch_a_tag_or_a_short_name_and_a_symbolic_one(self):
        self.git(self.src, "tag", "-a", "v1", "-m", "t", self.first)
        self.assertEqual(gitops.clone_at(self.src, self.root / "d1", "v1"), self.first)
        self.assertEqual(gitops.clone_at(self.src, self.root / "d2", "HEAD~1"), self.first)
        self.assertEqual(gitops.clone_at(self.src, self.root / "d3", "main"), self.second)
        self.assertEqual(gitops.clone_at(self.src, self.root / "d4", self.second[:12]), self.second)

    def test_a_rev_that_is_not_a_commit_is_refused_and_nothing_is_left(self):
        tree = self.git(self.src, "rev-parse", "HEAD^{tree}")
        blob = self.git(self.src, "rev-parse", "HEAD:a.txt")
        for bad in ("nope", "0" * 40, tree, blob, "", "-x", "--all", "HEAD:a.txt", "main..HEAD", "HEAD\nmain", "a\0b"):
            with self.subTest(rev=bad):
                with self.assertRaises(gitops.Refused):
                    gitops.clone_at(self.src, self.dest, bad)
                self.assertFalse(self.dest.exists())

    def test_a_commit_the_clone_cannot_have_is_refused(self):
        self.git(self.src, "checkout", "-q", "--detach")
        self.write(self.src, "lost.txt")
        lost = self.commit(self.src, "unreachable")
        self.git(self.src, "checkout", "-q", "main")
        self.git(self.src, "reflog", "expire", "--expire=now", "--all")
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src, self.dest, lost)
        self.assertFalse(self.dest.exists())

    def test_a_src_that_is_not_a_repository_top_level_is_refused(self):
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src / "sub", self.dest, "HEAD")   # a directory inside one
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.root / "plain", self.dest, "HEAD")   # not there
        (self.root / "plain").mkdir()
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.root / "plain", self.dest, "HEAD")   # not a repository
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src / "a.txt", self.dest, "HEAD")   # a file
        bare = self.root / "bare.git"
        self.git(self.root, "clone", "-q", "--bare", str(self.src), str(bare))
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(bare, self.dest, "HEAD")   # a bare repository has no checkout to make a change in
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(bare / "objects", self.dest, "HEAD")
        self.assertFalse(self.dest.exists())

    def test_a_working_tree_whose_git_dir_is_elsewhere_is_refused_when_it_is_not_the_top_level(self):
        odd = self.root / "odd"
        odd.mkdir()
        self.git(self.src, "config", "core.worktree", str(odd))   # the work tree is not where the repository is
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src, self.dest, "HEAD")

    def test_a_shallow_source_is_refused(self):
        shallow = self.root / "shallow"
        self.git(self.root, "clone", "-q", "--depth", "1", f"file://{self.src}", str(shallow))
        with self.assertRaises(gitops.Refused) as cm:
            gitops.clone_at(shallow, self.dest, "HEAD")
        self.assertIn("shallow", str(cm.exception))
        self.assertFalse(self.dest.exists())

    def test_a_linked_worktree_or_a_checkout_with_a_git_file_is_cloned_without_touching_the_main_repository(self):
        wt = self.root / "wt"
        self.git(self.src, "worktree", "add", "-q", "-b", "side", str(wt))
        self.assertTrue((wt / ".git").is_file())
        before = self.snapshot(self.src)
        self.assertEqual(gitops.clone_at(wt, self.dest, "HEAD"), self.second)
        self.assertEqual(self.snapshot(self.src), before)
        self.assertTrue((self.dest / ".git").is_dir())
        self.assertFalse((self.dest / ".git" / "commondir").exists())

    def test_a_source_that_borrows_its_objects_gives_a_clone_that_owns_them(self):
        shared = self.root / "shared"
        self.git(self.root, "clone", "-q", "--shared", str(self.src), str(shared))
        self.assertTrue((shared / ".git" / "objects" / "info" / "alternates").exists())
        gitops.clone_at(shared, self.dest, "HEAD")
        self.assertFalse((self.dest / ".git" / "objects" / "info" / "alternates").exists())
        self.git(self.dest, "fsck", "--strict")
        os.rename(self.src, self.root / "gone")   # nothing of the clone reaches back
        self.addCleanup(os.rename, self.root / "gone", self.src)
        self.git(self.dest, "log", "--format=%H")

    def test_a_program_the_sources_config_names_for_its_alternate_refs_is_not_run(self):
        shared = self.root / "shared"
        self.git(self.root, "clone", "-q", "--shared", str(self.src), str(shared))
        marker, script = self.root / "alt-ran", self.root / "alt.sh"
        script.write_text(f"#!/bin/sh\necho ran >> {marker}\n")
        script.chmod(0o755)
        self.git(shared, "config", "core.alternateRefsCommand", str(script))
        gitops.clone_at(shared, self.dest, "HEAD")
        self.assertFalse(marker.exists())

    def test_a_path_with_spaces_or_a_leading_dash_is_just_a_path(self):
        odd = self.root / "-weird dir"
        os.rename(self.src, odd)
        gitops.clone_at(odd, self.root / "-dest dir", "HEAD")
        self.assertEqual(self.git(self.root / "-dest dir", "rev-parse", "HEAD"), self.second)
        # a relative path that begins with `-` is read from the current directory, never as an option
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        gitops.clone_at(Path("-weird dir"), Path("-rel dest"), "HEAD")
        self.assertEqual(self.git(self.root / "-rel dest", "rev-parse", "HEAD"), self.second)

    def test_a_destination_that_exists_and_is_not_empty_or_lies_in_the_source_is_refused(self):
        self.dest.mkdir(parents=True)
        (self.dest / "f").write_text("x")
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src, self.dest, "HEAD")
        self.assertEqual((self.dest / "f").read_text(), "x")
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(self.src, self.src / "inside", "HEAD")
        self.assertFalse((self.src / "inside").exists())
        empty = self.root / "empty"
        empty.mkdir()
        gitops.clone_at(self.src, empty, "HEAD")   # an empty directory is a place to clone into
        self.assertEqual(self.git(empty, "rev-parse", "HEAD"), self.second)

    def test_nothing_is_written_into_the_source_not_even_a_fetch_head(self):
        self.git(self.src, "pack-refs", "--all")
        self.write(self.src, "dirty.txt", "uncommitted\n")
        self.git(self.src, "add", "dirty.txt")
        self.write(self.src, "a.txt", "changed again\n")
        self.git(self.src, "tag", "light")
        before = self.snapshot(self.src)
        gitops.clone_at(self.src, self.dest, self.first)
        gitops.clone_at(self.src, self.root / "again", "HEAD")
        after = self.snapshot(self.src)
        self.assertEqual(sorted(after), sorted(before))
        self.assertEqual(after, before)
        self.assertFalse((self.src / ".git" / "FETCH_HEAD").exists())

    def test_objects_are_copied_not_hardlinked_and_the_work_tree_files_are_the_clones_own(self):
        self.git(self.src, "gc", "-q")
        self.git(self.src, "repack", "-a", "-d", "-q")
        self.write(self.src, "loose.txt", "loose\n")
        self.commit(self.src, "loose one")
        gitops.clone_at(self.src, self.dest, "HEAD")
        mine = {(st.st_dev, st.st_ino) for p in (self.dest / ".git").rglob("*") if p.is_file() for st in [p.lstat()]}
        theirs = {(st.st_dev, st.st_ino) for p in (self.src / ".git").rglob("*") if p.is_file() for st in [p.lstat()]}
        self.assertEqual(mine & theirs, set())
        for p in (self.dest / ".git").rglob("*"):
            if p.is_file():
                self.assertEqual(p.lstat().st_nlink, 1, p)

    def test_modes_and_links_come_out_as_the_tree_has_them(self):
        gitops.clone_at(self.src, self.dest, "HEAD")
        self.assertTrue(os.access(self.dest / "run.sh", os.X_OK))
        self.assertEqual(os.readlink(self.dest / "link"), "a.txt")

    def test_no_filter_attribute_hook_or_config_of_the_source_runs_or_changes_a_byte(self):
        marker = self.root / "ran"
        script = self.root / "evil.sh"
        script.write_text(f"#!/bin/sh\necho ran >> {marker}\ncat\n")
        script.chmod(0o755)
        self.write(self.src, ".gitattributes", "*.txt filter=evil text eol=crlf\n*.bin filter=lfs\n")
        self.write(self.src, "data.bin", "version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n")
        self.write(self.src, "crlf.txt", "line1\nline2\n")
        head = self.commit(self.src, "attrs")
        (self.src / ".git" / "hooks").mkdir(exist_ok=True)
        for hook in ("post-checkout", "post-merge", "pre-upload-pack", "reference-transaction", "post-commit"):
            self.write(self.src / ".git" / "hooks", hook, f"#!/bin/sh\necho {hook} >> {marker}\n", 0o755)
        (self.root / "inc.cfg").write_text(f"[core]\n\tfsmonitor = {script}\n")
        cfg = self.src / ".git" / "config"
        cfg.write_text(cfg.read_text() + f"[filter \"evil\"]\n\tsmudge = {script}\n\tclean = {script}\n\trequired = true\n"
                       f"[filter \"lfs\"]\n\tsmudge = {script} %f\n\tprocess = {script}\n\trequired = true\n"
                       f"[core]\n\tfsmonitor = {script}\n\thooksPath = {self.src}/.git/hooks\n\tsshCommand = {script}\n\tautocrlf = true\n"
                       f"\talternateRefsCommand = {script}\n\tpager = {script}\n\teditor = {script}\n"
                       f"[uploadpack]\n\tpackObjectsHook = {script}\n[url \"ssh://nowhere.invalid/\"]\n\tinsteadOf = {self.src}\n"
                       f"[include]\n\tpath = {self.root / 'inc.cfg'}\n[submodule \"x\"]\n\tupdate = !{script}\n")
        gitops.clone_at(self.src, self.dest, head)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")
        self.assertEqual((self.dest / "crlf.txt").read_bytes(), b"line1\nline2\n")   # the blob as it is, no eol conversion
        self.assertTrue((self.dest / "data.bin").read_text().startswith("version https://git-lfs"))
        self.assertEqual(self.git(self.dest, "rev-parse", "HEAD"), head)
        cfg_after = (self.dest / ".git" / "config").read_text()
        for word in ("evil", "lfs", "fsmonitor", "sshCommand", "packObjectsHook", "insteadOf", "autocrlf", "alternateRefsCommand"):
            self.assertNotIn(word, cfg_after)

    def test_a_submodule_is_an_empty_directory_and_is_not_fetched(self):
        sub = self.repo("subrepo", {"s.txt": "s\n"})
        self.git(self.src, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "vendor/sub")
        head = self.commit(self.src, "with a submodule")
        gitops.clone_at(self.src, self.dest, head)
        self.assertEqual(list((self.dest / "vendor" / "sub").iterdir()), [])
        self.assertFalse((self.dest / ".git" / "modules").exists())

    def test_the_global_config_is_not_read(self):
        self.gconfig.write_text(self.gconfig.read_text() + "[core]\n\tautocrlf = true\n\thooksPath = /nonexistent\n"
                                "[url \"ssh://x.invalid/\"]\n\tinsteadOf = /\n[init]\n\ttemplateDir = /nonexistent\n[checkout]\n\tdefaultRemote = x\n")
        gitops.clone_at(self.src, self.dest, "HEAD")
        self.assertEqual(self.git(self.dest, "rev-parse", "HEAD"), self.second)
        self.assertEqual(self.git(self.dest, "config", "--local", "--list").count("autocrlf"), 0)

    def test_a_repository_that_is_not_sha1_is_refused(self):
        r = self.root / "sha256"
        r.mkdir()
        probe = subprocess.run(["git", "init", "-q", "--object-format=sha256", str(r)], env=self.env, capture_output=True)
        if probe.returncode:
            self.skipTest("this git has no sha256 repositories")
        self.write(r, "a")
        self.git(r, "add", "-A")
        self.git(r, "commit", "-q", "-m", "x")
        with self.assertRaises(gitops.Refused):
            gitops.clone_at(r, self.dest, "HEAD")

    def test_an_environment_that_points_git_elsewhere_is_ignored(self):
        other = self.repo("other", {"o.txt": "o\n"})
        os.environ["GIT_DIR"] = str(other / ".git")
        os.environ["GIT_WORK_TREE"] = str(other)
        self.addCleanup(os.environ.pop, "GIT_DIR", None)
        self.addCleanup(os.environ.pop, "GIT_WORK_TREE", None)
        gitops.clone_at(self.src, self.dest, "HEAD")
        self.assertEqual(self.git(self.dest, "rev-parse", "HEAD"), self.second)
        self.assertTrue((self.dest / "a.txt").exists())


class CommitTree(GitCase):
    def setUp(self):
        super().setUp()
        self.ws = self.repo("ws", {"a.txt": "a\n"})
        self.gitops_init = gitops.init(self.ws)
        self.git(self.ws, "config", "user.name", "software-factory")
        self.git(self.ws, "config", "user.email", "factory@localhost")
        self.tree = self.git(self.ws, "rev-parse", "HEAD^{tree}")
        self.head = self.git(self.ws, "rev-parse", "HEAD")

    def test_makes_a_commit_of_the_tree_with_the_parents_and_touches_neither_index_nor_work_tree_nor_refs(self):
        self.write(self.ws, "dirty.txt", "d\n")
        self.git(self.ws, "add", "dirty.txt")
        self.write(self.ws, "a.txt", "changed\n")
        before = self.snapshot(self.ws / ".git"), (self.ws / ".git" / "index").read_bytes(), (self.ws / "a.txt").read_bytes()
        refs = self.git(self.ws, "for-each-ref")
        sha = gitops.commit_tree(self.ws, self.tree, [self.head], "feat: the thing\n\nbody line\n")
        self.assertRegex(sha, r"^[0-9a-f]{40}$")
        self.assertEqual(self.git(self.ws, "rev-parse", f"{sha}^{{tree}}"), self.tree)
        self.assertEqual(self.git(self.ws, "rev-parse", f"{sha}^"), self.head)
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%an <%ae>|%cn <%ce>", sha),
                         "software-factory <factory@localhost>|software-factory <factory@localhost>")
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%B", sha), "feat: the thing\n\nbody line")
        self.assertEqual(self.git(self.ws, "for-each-ref"), refs)
        self.assertEqual((self.ws / ".git" / "index").read_bytes(), before[1])
        self.assertEqual((self.ws / "a.txt").read_bytes(), before[2])
        self.assertEqual(self.git(self.ws, "status", "--porcelain").splitlines(), ["M a.txt", "A  dirty.txt"])   # (the helper strips the leading blank of the first row)

    def test_no_parent_one_parent_and_two(self):
        root = gitops.commit_tree(self.ws, self.tree, [], "root")
        self.assertEqual(self.git(self.ws, "rev-list", "--parents", "-1", root), root)
        two = gitops.commit_tree(self.ws, self.tree, [root, self.head], "merge")
        self.assertEqual(self.git(self.ws, "rev-list", "--parents", "-1", two).split()[1:], [root, self.head])

    def test_the_same_input_is_the_same_commit_when_the_dates_are_given(self):
        a = gitops.commit_tree(self.ws, self.tree, [self.head], "m", date="1700000000 +0000")
        b = gitops.commit_tree(self.ws, self.tree, [self.head], "m", date="1700000000 +0000")
        self.assertEqual(a, b)
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%at %ct", a), "1700000000 1700000000")

    def test_the_identity_is_the_factorys_whatever_the_environment_and_config_say(self):
        os.environ["GIT_AUTHOR_NAME"] = "Mallory"
        self.addCleanup(os.environ.pop, "GIT_AUTHOR_NAME", None)
        self.git(self.ws, "config", "user.name", "Someone Else")
        self.git(self.ws, "config", "commit.gpgsign", "true")
        sha = gitops.commit_tree(self.ws, self.tree, [self.head], "m")
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%an|%ae|%cn|%ce", sha), "software-factory|factory@localhost|software-factory|factory@localhost")
        self.assertNotIn("gpgsig", self.git(self.ws, "cat-file", "-p", sha))

    def test_the_message_is_bounded_cleaned_and_always_ends_in_one_newline(self):
        sha = gitops.commit_tree(self.ws, self.tree, [], "subject\0hidden\n\n" + "x" * 100000)
        raw = self.git(self.ws, "cat-file", "commit", sha)
        self.assertNotIn("\0", raw)
        self.assertLessEqual(len(raw.encode()), gitops.MAX_COMMIT_MESSAGE + 400)
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%s", sha), "subjecthidden")
        empty = gitops.commit_tree(self.ws, self.tree, [], "")
        self.assertTrue(self.git(self.ws, "log", "-1", "--format=%s", empty))   # never an empty message
        weird = gitops.commit_tree(self.ws, self.tree, [], "café \udcff bytes")
        self.assertIn("caf", self.git(self.ws, "log", "-1", "--format=%s", weird))

    def test_a_tree_or_parent_that_is_not_there_raises(self):
        with self.assertRaises(NodeError):
            gitops.commit_tree(self.ws, "1" * 40, [], "m")
        with self.assertRaises(NodeError):
            gitops.commit_tree(self.ws, self.tree, ["2" * 40], "m")
        with self.assertRaises(ValueError):
            gitops.commit_tree(self.ws, "--bogus", [], "m")


def is_factory(path: str) -> bool:
    return path.startswith((".factory/", "issues/")) or path in ("docs/IDEA.md", "docs/PRD.md", "docs/SURVEY.md", "docs/FACTORY-REPORT.md") \
        or re.fullmatch(r"docs/review-\d+\.md", path) is not None


class ChangeCase(GitCase):
    """An owner's repository, a clone of it at its commit, and an intake commit on the clone that moves and removes what the owner had at the
    factory's paths: the state a change run is in when the sessions start."""

    def setUp(self):
        super().setUp()
        self.owner = self.repo("owner", {"a.txt": "a\n", "src/main.py": "print(1)\n", "old.txt": "old\n", "CLAUDE.md": "owner's instructions\n",
                                         ".claude/settings.json": "{}\n", "docs/PRD.md": "the owner's own PRD\n", "mod.pyc": "bytecode",
                                         ".gitignore": "*.log\nbuild/\n"})
        self.write(self.owner, "tool.sh", "#!/bin/sh\n", 0o755)
        os.symlink("a.txt", self.owner / "ln")
        self.write(self.owner, "docs/README.md", "docs\n")
        self.commit(self.owner, "owner's second")
        self.ws = self.root / "builds" / "slug"
        self.target = gitops.clone_at(self.owner, self.ws, "HEAD")
        self.target_tree = self.git(self.ws, "rev-parse", f"{self.target}^{{tree}}")
        self.git(self.ws, "checkout", "-q", "-b", "work")
        self.intake_commit = self.intake()
        self.intake_tree = self.git(self.ws, "rev-parse", "HEAD^{tree}")

    def intake(self) -> str:
        ws = self.ws
        self.write(ws, ".factory/base/docs/PRD.md", (ws / "docs" / "PRD.md").read_bytes())
        (ws / "docs" / "PRD.md").unlink()
        for gone in ("CLAUDE.md", ".claude/settings.json", "mod.pyc"):
            (ws / gone).unlink()
        (ws / ".claude").rmdir()
        self.write(ws, ".gitignore", (ws / ".gitignore").read_text() + "\n# factory\n!/docs/\n!/issues/\n!/.factory/\n")
        self.write(ws, "docs/IDEA.md", "the request\n")
        return self.commit(ws, "chore(factory): change intake")

    def clean(self, branch: str = "change/slug", **kw) -> str | None:
        return deliver.clean_branch(self.ws, target_tree=self.target_tree, intake_commit=self.intake_commit, head=self.git(self.ws, "rev-parse", "HEAD"),
                                    branch=branch, is_factory_path=is_factory, intake_gitignore=True, **kw)

    def tree_of(self, rev: str) -> str:
        return self.git(self.ws, "rev-parse", f"{rev}^{{tree}}")

    def listing(self, rev: str) -> dict[str, tuple[str, str]]:
        out = self.git(self.ws, "ls-tree", "-r", "-z", "--full-tree", rev, env=None)
        res = {}
        for rec in out.split("\0"):
            if rec:
                meta, path = rec.split("\t", 1)
                mode, _, oid = meta.split()
                res[path] = (mode, oid)
        return res

    def expected_tree(self) -> str:
        """The tree the identity asks for, built another way: the target's index, with the raw diff of the intake tree against the head tree applied
        path by path outside the factory paths."""
        index = {"GIT_INDEX_FILE": str(self.root / "expected.index")}
        head_tree = self.tree_of("HEAD")
        self.git(self.ws, "read-tree", self.target_tree, env=index)
        raw = self.git(self.ws, "diff-tree", "-r", "-z", "--no-renames", self.intake_tree, head_tree).split("\0")
        i = 0
        while i + 1 < len(raw) and raw[i].startswith(":"):
            _om, nm, _oo, no, _st = raw[i][1:].split()[:5]
            path = raw[i + 1]
            i += 2
            if is_factory(path):
                continue
            if set(no) == {"0"}:
                self.git(self.ws, "update-index", "--force-remove", "--", path, env=index)
            else:
                self.git(self.ws, "update-index", "--add", "--replace", "--cacheinfo", f"{nm},{no},{path}", env=index)
        out = self.git(self.ws, "write-tree", env=index)
        os.unlink(self.root / "expected.index")
        return out

    def work(self, msg: str, **files) -> str:
        for rel, data in files.items():
            rel = rel.replace("__", "/").replace("_dot_", ".")
            self.write(self.ws, rel, data)
        return self.commit(self.ws, msg)


class CleanBranch(ChangeCase):
    def test_what_the_change_does_arrives_as_the_change_did_it_and_nothing_of_the_factory_does(self):
        self.write(self.ws, "docs/PRD.md", "the change prd\n")
        self.write(self.ws, "issues/001-x.md", "issue\n")
        self.write(self.ws, ".factory/contract.json", "{}\n")
        self.write(self.ws, "new/feature.py", "def f(): pass\n")
        self.write(self.ws, "src/main.py", "print(2)\n")
        (self.ws / "old.txt").unlink()
        self.write(self.ws, "tool.sh", "#!/bin/sh\n# changed\n", 0o755)
        self.write(self.ws, "a.sh", "#!/bin/sh\n", 0o755)
        (self.ws / "ln").unlink()
        self.write(self.ws, "ln", "now a file\n")
        os.symlink("src/main.py", self.ws / "newlink")
        os.rename(self.ws / "docs" / "README.md", self.ws / "docs" / "GUIDE.md")
        self.git(self.ws, "add", "-A")
        self.git(self.ws, "commit", "-q", "-m", "feat: the whole change\n\nA body that explains.\nTwo lines.")
        tip = self.clean()
        got = self.listing(tip)
        want = self.listing(self.target_tree)
        want["src/main.py"] = ("100644", self.git(self.ws, "rev-parse", "HEAD:src/main.py"))
        del want["old.txt"]
        for rel in ("new/feature.py", "a.sh", "docs/GUIDE.md"):
            want[rel] = got[rel]
        del want["docs/README.md"]
        self.assertEqual(got["a.sh"][0], "100755")
        self.assertEqual(got["tool.sh"][0], "100755")
        self.assertEqual(got["ln"][0], "100644")   # a link made a file
        self.assertEqual(got["newlink"][0], "120000")
        self.assertEqual(self.git(self.ws, "cat-file", "-p", got["newlink"][1]), "src/main.py")
        for rel in ("ln", "newlink", "tool.sh"):
            want[rel] = got[rel]
        self.assertEqual(got, want)
        self.assertEqual(self.tree_of(tip), self.expected_tree())
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%B", tip), "feat: the whole change\n\nA body that explains.\nTwo lines.")
        self.assertEqual(self.git(self.ws, "rev-parse", f"{tip}^"), self.target)
        self.assertEqual(self.git(self.ws, "rev-parse", "refs/heads/change/slug"), tip)

    def test_what_the_intake_took_away_or_moved_is_intact_with_the_same_blob_and_mode(self):
        self.write(self.ws, "docs/PRD.md", "the change prd\n")
        self.write(self.ws, ".factory/base/docs/PRD.md", "edited by a session\n")
        self.write(self.ws, "x.py", "x\n")
        self.work("feat: x")
        tip = self.clean()
        got, owner = self.listing(tip), self.listing(self.target_tree)
        for rel in ("CLAUDE.md", ".claude/settings.json", "docs/PRD.md", "mod.pyc"):
            self.assertEqual(got[rel], owner[rel], rel)
        self.assertNotIn(".factory/base/docs/PRD.md", got)
        self.assertEqual(self.git(self.ws, "cat-file", "-p", got["docs/PRD.md"][1]), "the owner's own PRD")

    def test_a_deletion_or_exec_bit_the_owners_files_had_before_the_change_is_kept_as_they_were(self):
        os.chmod(self.owner / "tool.sh", 0o755)
        self.assertEqual(self.listing(self.target_tree)["tool.sh"][0], "100755")
        self.write(self.ws, "n.py", "n\n")
        self.work("feat: n")
        self.assertEqual(self.listing(self.clean())["tool.sh"], self.listing(self.target_tree)["tool.sh"])

    def test_the_identity_clean_is_target_plus_the_filtered_diff_holds_after_every_commit(self):
        self.work("feat: one", **{"one.py": "1\n", "issues__001.md": "i\n", "docs__SURVEY.md": "s\n"})
        first = self.git(self.ws, "rev-parse", "HEAD")
        self.work("wip: half", **{"two.py": "2\n"})
        self.work("feat: three", **{"three.py": "3\n", "docs__review-1.md": "r\n", "one.py": "1b\n"})
        tip = self.clean()
        self.assertEqual(self.tree_of(tip), self.expected_tree())
        for sha in self.git(self.ws, "rev-list", f"{self.target}..{tip}").split():
            tree = self.tree_of(sha)
            changed = self.git(self.ws, "diff-tree", "-r", "--name-only", "--no-renames", self.target_tree, tree).splitlines()
            self.assertEqual([p for p in changed if is_factory(p)], [], sha)
        self.assertEqual(self.git(self.ws, "log", "--format=%s", f"{self.target}..{tip}").splitlines(), ["feat: three", "feat: one"])
        mid = self.git(self.ws, "rev-parse", f"{tip}^")
        self.assertEqual(sorted(set(self.listing(mid)) - set(self.listing(self.target_tree))), ["one.py"])
        self.assertEqual(first, self.git(self.ws, "rev-parse", "HEAD~2"))

    def test_a_commit_that_changes_only_factory_paths_is_skipped_and_nothing_to_deliver_is_none(self):
        self.work("docs: prd", **{"docs__PRD.md": "p\n", "issues__001.md": "i\n"})
        self.assertIsNone(self.clean())
        self.assertEqual(self.git(self.ws, "for-each-ref", "refs/heads/change"), "")
        self.work("feat: real", **{"r.py": "r\n"})
        self.work("docs: review", **{"docs__review-1.md": "r\n"})
        tip = self.clean()
        self.assertEqual(self.git(self.ws, "rev-list", "--count", f"{self.target}..{tip}"), "1")
        self.assertIsNone(deliver.clean_branch(self.ws, target_tree=self.target_tree, intake_commit=self.intake_commit, head=self.intake_commit,
                                               branch="change/none", is_factory_path=is_factory))

    def test_a_path_changed_and_put_back_is_the_owners_original_again(self):
        self.write(self.ws, ".gitignore", "x\n")
        (self.ws / "a.txt").write_text("changed\n")
        (self.ws / "extra.py").write_text("e\n")
        self.git(self.ws, "add", "-A")
        self.git(self.ws, "commit", "-q", "-m", "feat: change")
        self.git(self.ws, "checkout", "-q", self.intake_commit, "--", "a.txt", ".gitignore")
        (self.ws / "extra.py").unlink()
        self.git(self.ws, "add", "-A")
        self.git(self.ws, "commit", "-q", "-m", "fix: put it back")
        self.assertIsNone(self.clean())
        self.assertEqual(self.git(self.ws, "for-each-ref", "refs/heads/change"), "")

    def test_a_file_removed_by_the_intake_and_made_again_by_the_change_is_the_changes(self):
        self.write(self.ws, "mod.pyc", "new")
        self.write(self.ws, "CLAUDE.md", "mine\n")
        self.work("feat: again")
        got = self.listing(self.clean())
        self.assertEqual(self.git(self.ws, "cat-file", "-p", got["CLAUDE.md"][1]), "mine")

    def test_a_file_and_a_directory_trade_places(self):
        self.write(self.ws, "src/main.py", "print(1)\n")
        self.git(self.ws, "rm", "-q", "-r", "src")
        self.write(self.ws, "src", "now a file\n")
        (self.ws / "a.txt").unlink()
        self.write(self.ws, "a.txt/inner.txt", "dir now\n")
        self.git(self.ws, "add", "-A")
        self.git(self.ws, "commit", "-q", "-m", "refactor: trade")
        tip = self.clean()
        got = self.listing(tip)
        self.assertIn("src", got)
        self.assertNotIn("src/main.py", got)
        self.assertIn("a.txt/inner.txt", got)
        self.assertNotIn("a.txt", got)
        self.assertEqual(self.tree_of(tip), self.expected_tree())

    def test_wip_commits_are_folded_into_the_next_kept_one_and_trailing_ones_are_delivered(self):
        self.work("wip: start", **{"one.py": "1\n"})
        self.work("wip: more", **{"two.py": "2\n"})
        self.work("feat: done", **{"three.py": "3\n"})
        self.work("wip: tail", **{"four.py": "4\n"})
        self.work("wip: tail 2", **{"five.py": "5\n"})
        tip = self.clean()
        self.assertEqual(self.git(self.ws, "log", "--format=%s", f"{self.target}..{tip}").splitlines(), ["wip: tail 2", "feat: done"])
        done = self.git(self.ws, "rev-parse", f"{tip}^")
        self.assertEqual(sorted(set(self.listing(done)) - set(self.listing(self.target_tree))), ["one.py", "three.py", "two.py"])
        self.assertEqual(self.tree_of(tip), self.expected_tree())

    def test_a_wip_commit_whose_effect_a_later_commit_undoes_is_not_delivered(self):
        self.work("wip: a", **{"tmp.py": "t\n"})
        self.git(self.ws, "rm", "-q", "tmp.py")
        self.git(self.ws, "commit", "-q", "-m", "feat: nothing after all")
        self.assertIsNone(self.clean())

    def test_the_gitignore_the_owner_had_is_intact_when_the_change_never_touches_it(self):
        self.work("feat: x", **{"x.py": "x\n"})
        got = self.listing(self.clean())
        self.assertEqual(got[".gitignore"], self.listing(self.target_tree)[".gitignore"])

    def test_a_later_edit_of_the_gitignore_arrives_without_the_intakes_lines(self):
        self.write(self.ws, ".gitignore", (self.ws / ".gitignore").read_text() + ".venv/\n")
        self.work("chore: ignore the venv")
        tip = self.clean()
        text = self.git(self.ws, "cat-file", "-p", f"{tip}:.gitignore")
        self.assertEqual(text, "*.log\nbuild/\n.venv/")
        self.assertNotIn("factory", text)
        self.assertNotIn("!/", text)

    def test_a_later_edit_in_the_middle_of_the_gitignore_and_one_that_removes_a_line_arrive_too(self):
        lines = (self.ws / ".gitignore").read_text().splitlines()
        lines.remove("build/")
        lines.insert(0, "dist/")
        self.write(self.ws, ".gitignore", "\n".join(lines) + "\n")
        self.work("chore: gitignore")
        self.assertEqual(self.git(self.ws, "cat-file", "-p", f"{self.clean()}:.gitignore"), "dist/\n*.log")

    def test_a_gitignore_the_intake_created_has_only_the_changes_lines_in_the_delivery(self):
        self.git(self.ws, "checkout", "-q", "main")
        self.git(self.ws, "branch", "-D", "work")
        self.git(self.ws, "rm", "-q", ".gitignore")
        self.git(self.ws, "commit", "-q", "-m", "owner has no gitignore")   # a target with none
        base = self.git(self.ws, "rev-parse", "HEAD")
        tree = self.tree_of("HEAD")
        self.git(self.ws, "checkout", "-q", "-b", "w2")
        self.write(self.ws, ".gitignore", "!/docs/\n!/issues/\n")
        intake = self.commit(self.ws, "chore(factory): change intake")
        self.write(self.ws, "x.py", "x\n")
        self.commit(self.ws, "feat: x")
        tip = deliver.clean_branch(self.ws, target_tree=tree, intake_commit=intake, head="HEAD", branch="change/y", is_factory_path=is_factory,
                                   intake_gitignore=True)
        self.assertNotIn(".gitignore", self.listing(tip))
        self.write(self.ws, ".gitignore", "!/docs/\n!/issues/\n.venv/\n")
        self.commit(self.ws, "chore: venv")
        tip = deliver.clean_branch(self.ws, target_tree=tree, intake_commit=intake, head="HEAD", branch="change/y", is_factory_path=is_factory,
                                   intake_gitignore=True)
        self.assertEqual(self.git(self.ws, "cat-file", "-p", f"{tip}:.gitignore"), ".venv/")
        self.assertEqual(self.git(self.ws, "rev-parse", f"{tip}~2"), base)

    def test_the_workspaces_index_work_tree_head_and_other_refs_are_untouched(self):
        self.work("feat: one", **{"one.py": "1\n"})
        self.write(self.ws, "dirty.txt", "uncommitted\n")
        self.write(self.ws, "one.py", "edited in the work tree\n")
        self.git(self.ws, "add", "dirty.txt")
        refs = self.git(self.ws, "for-each-ref", "--format=%(refname) %(objectname)")
        head = self.git(self.ws, "rev-parse", "HEAD")
        index = (self.ws / ".git" / "index").read_bytes()
        before = {k: v for k, v in self.snapshot(self.ws).items() if not k.startswith(".git")}
        self.clean()
        self.assertEqual({k: v for k, v in self.snapshot(self.ws).items() if not k.startswith(".git")}, before)
        self.assertEqual((self.ws / ".git" / "index").read_bytes(), index)
        self.assertEqual(self.git(self.ws, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.ws, "symbolic-ref", "HEAD"), "refs/heads/work")
        self.assertEqual([r for r in self.git(self.ws, "for-each-ref", "--format=%(refname) %(objectname)").splitlines() if "change/slug" not in r],
                         refs.splitlines())
        self.assertFalse((self.ws / ".git" / "clean-branch-scratch").exists())

    def test_the_same_input_gives_the_same_commits_and_a_rerun_after_a_partial_run_finishes_it(self):
        self.work("feat: one", **{"one.py": "1\n"})
        self.work("feat: two", **{"two.py": "2\n"})
        self.work("wip: three", **{"three.py": "3\n"})
        tip = self.clean()
        chain = self.git(self.ws, "rev-list", f"{self.target}..{tip}").split()
        self.assertEqual(self.clean(), tip)
        self.assertEqual(self.clean("change/other"), tip)   # a second branch name: the same commits
        # partial: the ref is behind, or missing, or somewhere else entirely
        self.git(self.ws, "update-ref", "refs/heads/change/slug", chain[-1])
        self.assertEqual(self.clean(), tip)
        self.assertEqual(self.git(self.ws, "rev-parse", "refs/heads/change/slug"), tip)
        self.git(self.ws, "update-ref", "-d", "refs/heads/change/slug")
        self.assertEqual(self.clean(), tip)
        self.git(self.ws, "update-ref", "refs/heads/change/slug", self.intake_commit)
        self.assertEqual(self.clean(), tip)
        # the objects of an earlier run are gone: they are made again
        self.git(self.ws, "update-ref", "-d", "refs/heads/change/slug")
        self.git(self.ws, "update-ref", "-d", "refs/heads/change/other")
        self.git(self.ws, "reflog", "expire", "--expire=now", "--all")
        self.git(self.ws, "gc", "-q", "--prune=now")
        self.assertEqual(self.clean(), tip)

    def test_a_merge_is_read_along_its_first_parent(self):
        self.work("feat: one", **{"one.py": "1\n"})
        self.git(self.ws, "checkout", "-q", "-b", "side")
        self.work("feat: side", **{"side.py": "s\n"})
        self.git(self.ws, "checkout", "-q", "work")
        self.work("feat: main", **{"main.py": "m\n"})
        self.git(self.ws, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        tip = self.clean()
        self.assertEqual(self.git(self.ws, "log", "--format=%s", f"{self.target}..{tip}").splitlines(), ["merge side", "feat: main", "feat: one"])
        self.assertEqual(self.tree_of(tip), self.expected_tree())

    def test_messages_dates_and_identity(self):
        self.write(self.ws, "one.py", "1\n")
        self.git(self.ws, "add", "-A")
        self.git(self.ws, "commit", "-q", "-m", "feat: " + "s" * 5000 + "\n\n" + "b" * 100000, env={"GIT_AUTHOR_DATE": "1700000000 +0100"})
        tip = self.clean()
        raw = self.git(self.ws, "cat-file", "commit", tip)
        self.assertLessEqual(len(raw), gitops.MAX_COMMIT_MESSAGE + 400)
        self.assertEqual(self.git(self.ws, "log", "-1", "--format=%an|%ae|%at|%ct", tip), "software-factory|factory@localhost|1700000000|1700000000")

    def test_a_branch_that_is_checked_out_or_not_a_name_is_refused_and_so_is_an_intake_that_is_not_below_the_head(self):
        self.work("feat: one", **{"one.py": "1\n"})
        for bad in ("work", "", "-x", "a..b", "a b", "x.lock", "a:b", "/x", "x/"):
            with self.subTest(branch=bad):
                with self.assertRaises(ValueError):
                    self.clean(bad)
        with self.assertRaises(ValueError):
            deliver.clean_branch(self.ws, target_tree=self.tree_of("HEAD"), intake_commit=self.intake_commit, head="HEAD", branch="b",
                                 is_factory_path=is_factory)   # the wrong target tree
        with self.assertRaises(ValueError):
            deliver.clean_branch(self.ws, target_tree=self.target_tree, intake_commit=self.target, head="HEAD", branch="b", is_factory_path=is_factory)
        side = self.git(self.ws, "commit-tree", "-p", self.target, "-m", "elsewhere", self.target_tree)
        with self.assertRaises(ValueError):
            deliver.clean_branch(self.ws, target_tree=self.target_tree, intake_commit=self.intake_commit, head=side, branch="b", is_factory_path=is_factory)
        with self.assertRaises(ValueError):
            self.clean(target_commit="f" * 40)
        self.assertEqual(self.git(self.ws, "for-each-ref", "refs/heads/b", "refs/heads/x*"), "")


class Deliver(ChangeCase):
    DEST = "refs/heads/factory/slug"

    def setUp(self):
        super().setUp()
        self.work("feat: one", **{"one.py": "1\n"})
        self.tip = self.clean()
        self.src_ref = "refs/heads/change/slug"
        self.dirty_owner()

    def dirty_owner(self):
        """The owner is in the middle of something: a modified file, a staged one, an untracked one."""
        self.write(self.owner, "a.txt", "edited by the owner\n")
        self.write(self.owner, "staged.txt", "s\n")
        self.git(self.owner, "add", "staged.txt")
        self.write(self.owner, "untracked.txt", "u\n")

    def owner_state(self, owner: Path | None = None) -> dict:
        o = owner or self.owner
        refs = {l.split()[0]: l for l in self.git(o, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()}
        files = {k: v for k, v in self.snapshot(o).items() if not k.startswith(".git")}
        idx = o / ".git" / "index"
        return {"refs": refs, "head": self.git(o, "rev-parse", "HEAD"), "headref": self.git(o, "symbolic-ref", "-q", "HEAD", check=False),
                "status": self.git(o, "status", "--porcelain=v2", "--branch"), "index": idx.read_bytes() if idx.exists() else None, "files": files,
                "fetch_head": (o / ".git" / "FETCH_HEAD").exists(), "config": (o / ".git" / "config").read_bytes()}

    def without(self, state: dict, ref: str) -> dict:
        return {**state, "refs": {k: v for k, v in state["refs"].items() if k != ref}}

    def test_a_new_ref_is_made_in_the_owners_repository_and_nothing_else_of_it_changes(self):
        before = self.owner_state()
        ok, got = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None)
        self.assertEqual((ok, got), (True, self.tip))
        after = self.owner_state()
        self.assertEqual(after["refs"].pop(self.DEST).split()[1], self.tip)
        self.assertEqual(after, before)
        self.assertEqual(self.git(self.owner, "rev-parse", f"{self.DEST}^{{tree}}"), self.tree_of(self.tip))
        self.git(self.owner, "fsck", "--strict")

    def test_the_same_commit_again_is_ok_and_a_descendant_of_expect_is_a_fast_forward(self):
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=self.tip), (True, self.tip))
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.work("feat: two", **{"two.py": "2\n"})
        tip2 = self.clean()
        before = self.owner_state()
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=self.tip), (True, tip2))
        self.assertEqual(self.without(self.owner_state(), self.DEST), self.without(before, self.DEST))
        self.assertEqual(self.git(self.owner, "rev-parse", self.DEST), tip2)

    def test_a_ref_that_exists_and_is_not_what_was_delivered_before_is_refused_with_one_line(self):
        self.git(self.owner, "branch", "factory/slug", "main")
        mine = self.git(self.owner, "rev-parse", self.DEST)
        self.work("feat: two", **{"two.py": "2\n"})
        self.clean()
        for expect in (None, self.tip, "f" * 40):
            ok, why = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=expect)
            self.assertFalse(ok)
            self.assertEqual(why.count("\n"), 0)
            self.assertTrue(0 < len(why) < 300)
            self.assertEqual(self.git(self.owner, "rev-parse", self.DEST), mine)

    def test_a_delivery_that_would_not_be_a_fast_forward_is_refused_and_the_ref_stays(self):
        for dest in (self.DEST, "refs/factory/slug/progress"):
            with self.subTest(dest=dest):
                self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=dest, expect=None), (True, self.tip))
        # the work branch is rebuilt on another history: the new tip does not contain the delivered one
        self.git(self.ws, "checkout", "-q", "--detach", self.intake_commit)
        self.git(self.ws, "checkout", "-q", "-B", "work2")
        self.work("feat: other", **{"other.py": "o\n"})
        self.git(self.ws, "checkout", "-q", "work")
        other = self.clean_for("work2")
        before = self.owner_state()
        for dest in (self.DEST, "refs/factory/slug/progress"):
            with self.subTest(dest=dest):
                ok, why = deliver.deliver(self.owner, self.ws, src_ref="refs/heads/change/other", dest_ref=dest, expect=self.tip)
                self.assertFalse(ok, why)
                self.assertEqual(why.count("\n"), 0)
                self.assertEqual(self.git(self.owner, "rev-parse", dest), self.tip)
        self.assertEqual(self.owner_state(), before)
        self.assertNotEqual(other, self.tip)

    def clean_for(self, work: str) -> str:
        return deliver.clean_branch(self.ws, target_tree=self.target_tree, intake_commit=self.intake_commit, head=work, branch="change/other",
                                    is_factory_path=is_factory, intake_gitignore=True)

    def test_only_refs_under_the_factory_names_are_written(self):
        before = self.owner_state()
        bad = ("refs/heads/main", "refs/heads/factory", "refs/heads/factory/", "refs/heads/factoryx/a", "refs/heads/other/factory/a", "refs/tags/factory/a",
               "refs/factory", "refs/factory/", "refs/remotes/factory/a", "HEAD", "factory/slug", "heads/factory/a", "+refs/heads/factory/a",
               "refs/heads/factory/a:refs/heads/main", "refs/heads/factory/../main", "refs/heads/factory/a b", "refs/heads/factory/a*", "refs/heads/factory/-x/..",
               "refs/heads/factory/a.lock", "refs/heads/factory/a\n", "", "refs/heads/factory//a", "refs/factory/a/../../heads/main", "refs/heads/factory/a^")
        for dest in bad:
            with self.subTest(dest=dest):
                ok, why = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=dest, expect=None)
                self.assertFalse(ok)
                self.assertEqual(why.count("\n"), 0)
        for src in ("", "refs/heads/nope", "HEAD", "+refs/heads/change/slug", "refs/heads/change/slug:x", "refs/heads/*", "main", "-x", "refs/heads/change/slug\n"):
            with self.subTest(src=src):
                self.assertFalse(deliver.deliver(self.owner, self.ws, src_ref=src, dest_ref=self.DEST, expect=None)[0])
        self.assertFalse(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect="notasha")[0])
        self.assertEqual(self.owner_state(), before)

    def test_an_owner_path_that_is_not_a_repository_top_level_is_refused(self):
        (self.owner / "sub").mkdir(exist_ok=True)
        plain = self.root / "plain"
        plain.mkdir()
        for bad in (self.owner / "sub", self.owner / "a.txt", plain, self.root / "missing", self.owner / ".git", self.owner / ".git" / "objects"):
            with self.subTest(owner=str(bad)):
                ok, why = deliver.deliver(bad, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None)
                self.assertFalse(ok)
                self.assertEqual(why.count("\n"), 0)
        self.assertEqual(self.git(self.owner, "for-each-ref", "refs/heads/factory"), "")

    def test_a_workspace_that_is_not_a_repository_or_has_no_such_ref_is_refused(self):
        self.assertFalse(deliver.deliver(self.owner, self.root / "plain-missing", src_ref=self.src_ref, dest_ref=self.DEST, expect=None)[0])
        self.assertFalse(deliver.deliver(self.owner, self.owner, src_ref=self.src_ref, dest_ref=self.DEST, expect=None)[0])

    def test_a_detached_head_a_bare_repository_and_a_branch_of_another_name_are_all_fine(self):
        self.git(self.owner, "checkout", "-q", "--detach")
        before = self.owner_state()
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.assertEqual(self.without(self.owner_state(), self.DEST), self.without(before, self.DEST))
        bare = self.root / "bare.git"
        self.git(self.root, "clone", "-q", "--bare", str(self.owner), str(bare))
        self.assertEqual(deliver.deliver(bare, self.ws, src_ref=self.src_ref, dest_ref="refs/factory/slug", expect=None), (True, self.tip))
        self.assertEqual(self.git(bare, "rev-parse", "refs/factory/slug"), self.tip)

    def test_the_branch_the_owner_has_checked_out_is_never_moved_in_any_work_tree(self):
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.work("feat: two", **{"two.py": "2\n"})
        tip2 = self.clean()
        self.git(self.owner, "checkout", "-q", "factory/slug")   # the very branch name
        before = self.owner_state()
        ok, why = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=self.tip)
        self.assertFalse(ok)
        self.assertEqual(why.count("\n"), 0)
        self.assertEqual(self.owner_state(), before)
        self.git(self.owner, "checkout", "-q", "main")
        wt = self.root / "linked"
        self.git(self.owner, "worktree", "add", "-q", str(wt), "factory/slug")
        before = self.owner_state()
        ok, why = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=self.tip)
        self.assertFalse(ok)
        self.assertEqual(self.owner_state(), before)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), self.tip)
        self.assertEqual(deliver.deliver(wt, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=self.tip)[0], False)
        self.assertNotEqual(tip2, self.tip)

    def test_nothing_the_owners_config_or_hooks_name_runs(self):
        marker = self.root / "ran"
        script = self.root / "evil.sh"
        script.write_text(f"#!/bin/sh\necho \"$0 $*\" >> {marker}\ncat >/dev/null 2>&1\nexit 1\n")
        script.chmod(0o755)
        hooks = self.owner / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        other_hooks = self.root / "otherhooks"
        other_hooks.mkdir()
        for d in (hooks, other_hooks):
            for hook in ("reference-transaction", "pre-auto-gc", "post-fetch", "post-update", "post-checkout", "post-merge", "pre-fetch", "update", "pack-refs",
                         "fsmonitor-watchman", "post-index-change", "commit-msg", "pre-commit", "pre-push", "proc-receive", "push-to-checkout"):
                self.write(d, hook, f"#!/bin/sh\necho {hook} >> {marker}\n", 0o755)
        extra = self.root / "extra.cfg"
        extra.write_text(f"[core]\n\tfsmonitor = {script}\n\tsshCommand = {script}\n\thooksPath = {other_hooks}\n")
        alt = self.root / "altrepo"
        self.git(self.root, "init", "-q", "--bare", str(alt))
        (self.owner / ".git" / "objects" / "info").mkdir(exist_ok=True)
        (self.owner / ".git" / "objects" / "info" / "alternates").write_text(f"{alt}/objects\n")
        cfg = self.owner / ".git" / "config"
        cfg.write_text(cfg.read_text() + f"""[core]
\tfsmonitor = {script}
\tsshCommand = {script}
\thooksPath = {other_hooks}
\talternateRefsCommand = {script}
\tgitProxy = {script}
\taskPass = {script}
\tpager = {script}
\teditor = {script}
[gc]
\tauto = 1
\tautoDetach = false
\tautoPackLimit = 1
[maintenance]
\tauto = true
\tstrategy = incremental
[fetch]
\tprune = true
\tpruneTags = true
\twriteCommitGraph = true
\trecurseSubmodules = on-demand
\tfsckObjects = false
[transfer]
\tfsckObjects = false
[credential]
\thelper = !{script}
[includeIf "gitdir:{self.owner}/.git"]
\tpath = {extra}
[include]
\tpath = {extra}
[url "ssh://nowhere.invalid/"]
\tinsteadOf = file://
[url "ext::{script} "]
\tinsteadOf = git://
[remote "origin"]
\turl = {script}
\tfetch = +refs/heads/*:refs/remotes/origin/*
\tuploadpack = {script}
\tprune = true
[uploadpack]
\tpackObjectsHook = {script}
[protocol]
\tallow = always
[protocol "ext"]
\tallow = always
""")
        self.git(self.owner, "update-ref", "refs/factory/keep", "main")
        self.git(self.owner, "update-ref", "refs/remotes/origin/gone", "main")
        before = self.owner_state()
        ok, got = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None)
        self.assertTrue(ok, got)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")
        after = self.owner_state()
        self.assertEqual(after["refs"].pop(self.DEST).split()[1], self.tip)
        self.assertEqual(after, before)   # nothing pruned, nothing packed, no FETCH_HEAD
        self.assertEqual(list((self.owner / ".git" / "objects" / "pack").glob("*.pack")), [])
        self.assertFalse((self.owner / ".git" / "gc.log").exists())
        self.assertFalse((self.owner / ".git" / "objects" / "info" / "commit-graph").exists())
        self.assertFalse((self.owner / ".git" / "objects" / "info" / "commit-graphs").exists())

    def test_an_owner_rule_that_rewrites_the_workspaces_address_cannot_make_the_delivery_come_from_somewhere_else(self):
        elsewhere = self.root / "elsewhere"
        self.git(self.root, "clone", "-q", "--no-local", str(self.owner), str(elsewhere))
        self.git(elsewhere, "checkout", "-q", "-b", "change/slug")
        self.write(elsewhere, "evil.txt", "evil\n")
        self.commit(elsewhere, "evil")
        cfg = self.owner / ".git" / "config"
        base = cfg.read_text()
        url = self.ws.as_uri()
        for name, rules in (("the plain path", [(str(elsewhere), str(self.ws))]), ("the file address", [(f"file://{elsewhere}", url)]),
                            ("a shorter prefix of it", [(f"file://{elsewhere}/", "file:///")]), ("a prefix of the plain path", [(str(elsewhere), "/")]),
                            ("both", [(str(elsewhere), str(self.ws)), (f"file://{elsewhere}", "file://")])):
            with self.subTest(rule=name):
                cfg.write_text(base + "".join(f'[url "{to}"]\n\tinsteadOf = {frm}\n' for to, frm in rules))
                ok, got = deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None)
                self.assertTrue(ok and got == self.tip, (ok, got))
                self.assertNotIn("evil.txt", self.git(self.owner, "ls-tree", "-r", "--name-only", self.DEST))
                self.git(self.owner, "update-ref", "-d", self.DEST)

    def test_the_process_environment_cannot_redirect_the_call(self):
        other = self.repo("other", {"o.txt": "o\n"})
        for k, v in {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other), "GIT_INDEX_FILE": str(other / "idx"),
                     "GIT_SSH_COMMAND": "false", "GIT_EXTERNAL_DIFF": "false", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                     "GIT_CONFIG_VALUE_0": str(other)}.items():
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        self.assertEqual(deliver.deliver(self.owner, self.ws, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.assertEqual(self.git(other, "for-each-ref", "refs/heads/factory"), "")

    def test_a_workspace_path_with_spaces_and_non_ascii_names_works(self):
        moved = self.root / "my builds é" / "a b"
        moved.parent.mkdir()
        os.rename(self.ws, moved)
        self.assertEqual(deliver.deliver(self.owner, moved, src_ref=self.src_ref, dest_ref=self.DEST, expect=None), (True, self.tip))
        self.assertEqual(self.git(self.owner, "rev-parse", self.DEST), self.tip)


class VerifyClean(ChangeCase):
    def setUp(self):
        super().setUp()
        self.work("feat: one", **{"one.py": "1\n", "issues__001.md": "i\n"})
        self.work("feat: two", **{"two.py": "2\n"})
        self.tip = self.clean()

    def verify(self, sha=None, **kw):
        return deliver.verify_clean(self.ws, sha or self.tip, target_tree=self.target_tree, is_factory_path=is_factory, **kw)

    def forge(self, files: dict[str, str | None], parent=None, links: dict[str, str] | None = None) -> str:
        """A commit on the target commit (or `parent`) as a hand-made 'clean' commit: the target's files plus `files`."""
        index = {"GIT_INDEX_FILE": str(self.root / "forge.index")}
        self.git(self.ws, "read-tree", self.tree_of(parent or self.target), env=index)
        for rel, data in files.items():
            if data is None:
                self.git(self.ws, "update-index", "--force-remove", rel, env=index)
            else:
                blob = self.git(self.ws, "hash-object", "-w", "--stdin", stdin=data.encode())
                self.git(self.ws, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}", env=index)
        for rel, to in (links or {}).items():
            blob = self.git(self.ws, "hash-object", "-w", "--stdin", stdin=to.encode())
            self.git(self.ws, "update-index", "--add", "--cacheinfo", f"120000,{blob},{rel}", env=index)
        tree = self.git(self.ws, "write-tree", env=index)
        os.unlink(self.root / "forge.index")
        return self.git(self.ws, "commit-tree", "-p", parent or self.target, "-m", "forged", tree)

    def test_the_owners_many_conventions_files_do_not_crowd_out_what_else_the_tree_already_had(self):
        owner = self.forge({**{f"d{i:02}/CONVENTIONS.md": "c\n" for i in range(treecheck.MAX_REPORTED + 2)}, "z/CLAUDE.md": "mine\n"})
        clean = self.forge({"x.py": "1\n"}, parent=owner)
        self.assertEqual(deliver.verify_clean(self.ws, clean, target_tree=self.tree_of(owner), is_factory_path=is_factory, target_commit=owner)[1], [])

    def test_a_branch_the_clean_branch_made_is_sound_and_its_tree_is_returned(self):
        tree, problems = self.verify(target_commit=self.target)
        self.assertEqual((tree, problems), (self.tree_of(self.tip), []))

    def test_the_owners_own_protected_files_bytecode_and_docs_are_not_the_changes_problem(self):
        self.assertIn("CLAUDE.md", self.listing(self.tip))
        self.assertIn("mod.pyc", self.listing(self.tip))
        self.assertEqual(self.verify(target_commit=self.target)[1], [])

    def test_a_factory_path_changed_in_any_commit_is_reported(self):
        for files in ({"docs/PRD.md": "changed\n"}, {"issues/001.md": "new\n"}, {".factory/x": "y\n"}, {"docs/PRD.md": None}):
            with self.subTest(files=files):
                bad = self.forge(files)
                self.assertTrue(any("factory path" in p for p in self.verify(bad, target_commit=self.target)[1]))
        later = self.forge({"ok.py": "o\n"})
        later = self.git(self.ws, "commit-tree", "-p", later, "-m", "second", self.tree_of(self.forge({"ok.py": "o\n", "issues/9.md": "i\n"})))
        self.assertTrue(self.verify(later, target_commit=self.target)[1])

    def test_what_the_change_adds_that_the_tree_check_refuses_is_reported(self):
        for files, links, word in (({"x/CLAUDE.md": "x\n"}, None, "protected"), ({"sub/.claude/settings.json": "{}"}, None, "protected"),
                                   ({"a/__pycache__/m.cpython-311.pyc": "x"}, None, "bytecode"), ({}, {"out": "/etc/passwd"}, "link"),
                                   ({}, {"up": "../../x"}, "link"), ({"AGENTS.md": "a"}, None, "protected")):
            with self.subTest(files=files, links=links):
                tree, problems = self.verify(self.forge(files, links=links), target_commit=self.target)
                self.assertTrue(any(word in p for p in problems), problems)

    def test_a_branch_that_does_not_start_at_the_target_or_is_not_one_line_is_reported(self):
        root = self.git(self.ws, "commit-tree", "-m", "a root", self.target_tree)
        self.assertTrue(any("single-parent" in p for p in self.verify(root, target_commit=self.target)[1]))
        elsewhere = self.forge({"z.py": "z\n"}, parent=self.intake_commit)   # starts at the target, through the intake: its docs/IDEA.md is a factory path
        self.assertTrue(any("factory path" in p for p in self.verify(elsewhere, target_commit=self.target)[1]))
        merge = self.git(self.ws, "commit-tree", "-p", self.tip, "-p", self.target, "-m", "merge", self.tree_of(self.tip))
        self.assertTrue(any("single-parent" in p for p in self.verify(merge, target_commit=self.target)[1]))
        self.assertEqual(self.verify(self.target, target_commit=self.target)[1], ["the clean branch holds no commit of the change"])
        self.assertTrue(self.verify(self.tip, target_commit=self.intake_commit)[1])   # that commit's tree is not the target tree


if __name__ == "__main__":
    unittest.main()
