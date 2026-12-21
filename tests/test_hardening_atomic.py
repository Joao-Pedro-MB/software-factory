"""A kill, a crash or a power loss must never leave a state or store file truncated or empty: the hidden-check store, the bench trial marker and the
run's `state.json` are written to a temporary file, fsync'ed and renamed over the old one (`safefs.atomic_write`, `safefs.write(sync=True)` and `safefs.replace`)."""
from __future__ import annotations

import json
import os
import re
import stat
import threading
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import benchchange, cli, holdout, safefs


class Recorder:
    """Patches os.fsync and os.replace, keeping the order of the calls (and which file each fsync was on)."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self._fsync, self._replace, self._rename = os.fsync, os.replace, os.rename

    def fsync(self, fd):
        try:
            name = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            name = "?"
        self.calls.append(("fsync", name))
        return self._fsync(fd)

    def replace(self, src, dst, *a, **k):
        self.calls.append(("replace", str(src)))
        return self._replace(src, dst, *a, **k)

    def rename(self, src, dst, *a, **k):   # `safefs.replace` renames through directory descriptors
        self.calls.append(("replace", os.fsdecode(src)))
        return self._rename(src, dst, *a, **k)

    def patch(self):
        return mock.patch.multiple(os, fsync=self.fsync, replace=self.replace, rename=self.rename)

    def synced_before_replace(self, tmp_name: str) -> bool:
        """`tmp_name`: a regular expression that the temporary's path ends with (`temporary_of` makes one for `atomic_write`'s)."""
        kinds = [(k, n) for k, n in self.calls]
        r = next(i for i, (k, n) in enumerate(kinds) if k == "replace" and re.search(tmp_name + "$", n))
        return any(k == "fsync" and re.search(tmp_name + "$", n) for k, n in kinds[:r])


def temporary_of(name: str) -> str:
    """The pattern of the name of the temporary file `safefs.atomic_write` makes for the file `name`: `.<name>.<pid>.<random>.tmp`."""
    return rf"/\.{re.escape(name)}\.\d+\.[0-9a-f]+\.tmp"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def listing(self, d: Path) -> list[str]:
        return sorted(p.name for p in d.iterdir())


class AtomicWrite(Base):
    def test_content_is_what_was_given_and_no_temporary_is_left(self):
        p = self.dir / "f.json"
        safefs.atomic_write(p, "héllo")
        self.assertEqual(p.read_bytes(), "héllo".encode())
        safefs.atomic_write(p, b"\x00raw")
        self.assertEqual(p.read_bytes(), b"\x00raw")
        self.assertEqual(self.listing(self.dir), ["f.json"])

    def test_a_failure_before_the_rename_keeps_the_old_file_and_removes_the_temporary(self):
        p = self.dir / "f.json"
        p.write_text("old")
        with mock.patch.object(os, "replace", side_effect=OSError("boom")), self.assertRaises(OSError):
            safefs.atomic_write(p, "new")
        self.assertEqual(p.read_text(), "old")
        self.assertEqual(self.listing(self.dir), ["f.json"])

    def test_a_failed_fsync_keeps_the_old_file_and_removes_the_temporary(self):
        p = self.dir / "f.json"
        p.write_text("old")
        with mock.patch.object(os, "fsync", side_effect=OSError("disk")), self.assertRaises(OSError):
            safefs.atomic_write(p, "new")
        self.assertEqual((p.read_text(), self.listing(self.dir)), ("old", ["f.json"]))

    def test_the_file_is_synced_before_the_rename_then_the_directory(self):
        p = self.dir / "f.json"
        rec = Recorder()
        with rec.patch():
            safefs.atomic_write(p, "x")
        self.assertTrue(rec.synced_before_replace(temporary_of("f.json")), rec.calls)
        self.assertEqual(rec.calls[-1][0], "fsync")   # the directory, after the rename

    def test_a_directory_that_cannot_be_synced_does_not_fail_the_write(self):
        p = self.dir / "f.json"
        real = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(22, "invalid")
            return real(fd)
        with mock.patch.object(os, "fsync", fsync):
            safefs.atomic_write(p, "ok")
        self.assertEqual(p.read_text(), "ok")

    def test_the_mode_of_an_existing_file_is_kept(self):
        p = self.dir / "f.json"
        p.write_text("old")
        os.chmod(p, 0o600)
        safefs.atomic_write(p, "new")
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)

    def test_a_new_file_has_the_mode_write_text_gave_it(self):
        old, new = self.dir / "old.txt", self.dir / "new.txt"
        old.write_text("x")
        safefs.atomic_write(new, "x")
        self.assertEqual(stat.S_IMODE(new.stat().st_mode), stat.S_IMODE(old.stat().st_mode))


class ConcurrentWriters(Base):
    def test_writers_of_one_file_each_publish_a_whole_file_and_none_fails(self):
        p = self.dir / "store.json"
        p.write_text("OLD")
        payloads = [(chr(ord("a") + i) * (50_000 + 7 * i)) for i in range(8)]
        errors: list[BaseException] = []
        start = threading.Barrier(len(payloads))

        def write(data):
            try:
                start.wait(10)
                for _ in range(15):
                    safefs.atomic_write(p, data)
            except BaseException as e:   # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=write, args=(d,)) for d in payloads]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        self.assertEqual(errors, [])
        self.assertIn(p.read_text(), payloads)   # exactly one of the payloads, whole
        self.assertEqual(self.listing(self.dir), ["store.json"])   # no temporary left

    def test_a_writer_that_is_in_the_middle_of_its_write_does_not_break_another(self):
        """The probe of the review: B writes the same file while A has written its temporary and is syncing it."""
        p = self.dir / "store.json"
        p.write_text("OLD")
        real, state = os.fsync, {"n": 0}

        def fsync(fd):
            state["n"] += 1
            if state["n"] == 1:
                safefs.atomic_write(p, "B" * 10)
            return real(fd)
        with mock.patch.object(os, "fsync", fsync):
            safefs.atomic_write(p, "A" * 10)
        self.assertEqual(p.read_text(), "A" * 10)   # the last rename wins, whole
        self.assertEqual(self.listing(self.dir), ["store.json"])

    def test_processes_that_write_one_file_at_once_each_publish_a_whole_file(self):
        import subprocess
        import sys
        p = self.dir / "store.json"
        code = ("import sys\nfrom pathlib import Path\nfrom factory import safefs\n"
                "for _ in range(25):\n    safefs.atomic_write(Path(sys.argv[1]), sys.argv[2] * 40_000)\n")
        repo = Path(__file__).resolve().parent.parent
        kids = [subprocess.Popen([sys.executable, "-c", code, str(p), ch], cwd=repo, env={**os.environ, "PYTHONPATH": str(repo)}, stderr=subprocess.PIPE) for ch in "wxyz"]
        errs = [k.communicate(timeout=60)[1] for k in kids]
        self.assertEqual([k.returncode for k in kids], [0, 0, 0, 0], errs)
        self.assertIn(p.read_text(), [c * 40_000 for c in "wxyz"])
        self.assertEqual(self.listing(self.dir), ["store.json"])

    def test_each_call_has_a_temporary_of_its_own_made_new_and_not_through_a_link(self):
        names = []
        real = os.open

        def spy(path, flags, *a, **k):
            if str(path).endswith(".tmp"):
                names.append((os.path.basename(path), flags))
            return real(path, flags, *a, **k)
        p = self.dir / "f.json"
        with mock.patch.object(os, "open", spy):
            safefs.atomic_write(p, "1")
            safefs.atomic_write(p, "2")
        self.assertEqual(len({n for n, _ in names}), 2)
        for n, flags in names:
            self.assertRegex("/" + n, temporary_of("f.json"))
            self.assertTrue(flags & os.O_EXCL and flags & os.O_NOFOLLOW and flags & os.O_CREAT and not flags & os.O_TRUNC)

    def test_a_link_where_a_temporary_would_go_is_not_followed_and_not_removed_by_a_failure(self):
        outside = self.dir / "outside"
        outside.write_text("precious")
        p = self.dir / "f.json"
        with mock.patch.object(safefs.secrets, "token_hex", return_value="abc123"), mock.patch.object(os, "getpid", return_value=77):
            (self.dir / ".f.json.77.abc123.tmp").symlink_to(outside)
            with self.assertRaises(OSError):
                safefs.atomic_write(p, "new")
        self.assertEqual(outside.read_text(), "precious")
        self.assertTrue((self.dir / ".f.json.77.abc123.tmp").is_symlink())   # a name that was taken is not ours to remove
        self.assertFalse(p.exists())

    def test_a_temporary_left_by_a_killed_writer_is_never_read_and_not_touched_by_the_next_write(self):
        p = self.dir / "f.json"
        left = self.dir / ".f.json.1.deadbeef.tmp"
        left.write_text("half")
        safefs.atomic_write(p, "whole")
        self.assertEqual((p.read_text(), left.read_text()), ("whole", "half"))


class HoldoutStore(Base):
    DATA = {"scenarios": [{"id": "US-1.1", "title": "t"}], "uncovered": []}

    def test_save_writes_the_same_bytes_as_before(self):
        store = self.dir / "s" / "w"
        holdout.save(store, self.DATA)
        self.assertEqual((store / holdout.FILE).read_text(), json.dumps(self.DATA, indent=2))
        self.assertEqual(holdout.load(store), self.DATA)
        self.assertEqual(self.listing(store), [holdout.FILE])

    def test_a_failure_between_the_write_and_the_rename_leaves_the_old_store_whole(self):
        store = self.dir
        holdout.save(store, self.DATA)
        before = (store / holdout.FILE).read_bytes()
        with mock.patch.object(os, "replace", side_effect=OSError("kill")), self.assertRaises(OSError):
            holdout.save(store, {"scenarios": [], "uncovered": ["x" * 10000]})
        self.assertEqual((store / holdout.FILE).read_bytes(), before)
        self.assertEqual(self.listing(store), [holdout.FILE])

    def test_the_temporary_is_synced_before_the_rename(self):
        rec = Recorder()
        with rec.patch():
            holdout.save(self.dir, self.DATA)
        self.assertTrue(rec.synced_before_replace(temporary_of(holdout.FILE)), rec.calls)


class BenchMarker(Base):
    def trial(self):
        sweep_dir = self.dir / "sweep"
        sweep_dir.mkdir()
        case = {"id": "c", "files": [], "tickets": [], "budget_usd": 1.0}
        item = {"slug": "t1", "variant": "v", "trial": 1}
        with mock.patch.object(benchchange, "make_repo", return_value="abc123"), mock.patch.object(benchchange, "snapshot", return_value={"head": "abc123"}), \
                mock.patch.object(benchchange.tickets, "run", side_effect=RuntimeError("stop here")), \
                mock.patch.object(benchchange.tickets, "load", return_value=None):
            try:
                benchchange.run_trial({"builds_dir": str(self.dir / "b")}, "sw", sweep_dir, item, case, None, 1.0, lambda *a: 0)
            except Exception:   # the row is not what is tested
                pass
        return sweep_dir / "t1"

    def test_the_marker_is_written_whole_with_the_same_bytes_as_before(self):
        tdir = self.trial()
        self.assertEqual((tdir / "base.json").read_text(), json.dumps({"sha": "abc123", "snapshot": {"head": "abc123"}}))
        self.assertEqual(sorted(p.name for p in tdir.iterdir() if p.name.startswith(".")), [])

    def test_a_failure_before_the_rename_leaves_no_marker_and_no_temporary(self):
        with mock.patch.object(os, "replace", side_effect=OSError("kill")):
            tdir = self.trial()
        self.assertEqual(sorted(p.name for p in tdir.iterdir() if "base" in p.name), [])

    def test_the_temporary_is_synced_before_the_rename(self):
        rec = Recorder()
        with rec.patch():
            self.trial()
        self.assertTrue(rec.synced_before_replace(temporary_of("base.json")), rec.calls)


class Checkpoint(Base):
    def ctx(self):
        ws = self.dir / "ws"
        ws.mkdir()
        return cli.Ctx(ws, {"sandbox": {"mode": "off"}}, llm=None, prompts=self.dir)

    def test_the_state_is_written_with_the_same_bytes_as_before(self):
        ctx = self.ctx()
        state = {"a": [1, 2], "b": "é"}
        ctx.checkpoint(state)
        self.assertEqual(json.loads(ctx.state_path.read_text()), state)
        self.assertEqual(ctx.state_path.read_text(), json.dumps(state, indent=2))   # no timings key is added to a state that has none

    def test_the_temporary_is_synced_before_the_rename_and_the_directory_after(self):
        ctx = self.ctx()
        rec = Recorder()
        with rec.patch():
            ctx.checkpoint({"a": 1})
        self.assertTrue(rec.synced_before_replace("state.tmp"), rec.calls)
        self.assertEqual(rec.calls[-1][0], "fsync")

    def test_a_failure_between_the_write_and_the_rename_leaves_the_old_state_whole(self):
        ctx = self.ctx()
        ctx.checkpoint({"v": "old"})
        with mock.patch.object(os, "rename", side_effect=OSError("kill")), self.assertRaises(OSError):
            ctx.checkpoint({"v": "new"})
        self.assertEqual(json.loads(ctx.state_path.read_text()), {"v": "old"})

    def test_a_directory_that_cannot_be_synced_does_not_stop_the_run(self):
        ctx = self.ctx()
        real = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(22, "invalid")
            return real(fd)
        with mock.patch.object(os, "fsync", fsync):
            ctx.checkpoint({"v": 1})
        self.assertEqual(json.loads(ctx.state_path.read_text()), {"v": 1})

    def test_write_without_sync_does_not_fsync(self):
        rec = Recorder()
        with rec.patch():
            safefs.write(self.dir, "x.txt", "data")
        self.assertEqual(rec.calls, [])


if __name__ == "__main__":
    unittest.main()
