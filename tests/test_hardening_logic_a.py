"""Logic hardening, group A: the `cat-file --batch` parse (`gitops`), the Go string scan (`mutate`), the ctypes declarations of the sandbox's
`preexec`, the non-fatal errors of the graph's shadow gates and retro, and the warning when a stack's mutation tool gives way to the built-in one."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_mutation_stacks as tms  # noqa: E402
from factory import gate, gitops, graph, mutate, sandbox  # noqa: E402
from factory.graph import NodeError  # noqa: E402


def run_git(ws: Path, *args: str, stdin: bytes | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=ws, input=stdin, capture_output=True, check=True, env=env).stdout.decode().strip()


class BatchBlobs(unittest.TestCase):
    FILES = {"a.txt": b"line\n", "b.txt": b"", "c.txt": b"no newline", "d.txt": b"\0\xff\n\n\r\n", "e.bin": b"other"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)
        run_git(self.ws, "init", "-q")
        (self.ws / "d").mkdir()
        for name, data in self.FILES.items():
            (self.ws / "d" / name).write_bytes(data)
        run_git(self.ws, "add", "-A")
        run_git(self.ws, "commit", "-q", "-m", "x")
        self.tree = run_git(self.ws, "rev-parse", "HEAD^{tree}")

    def oid(self, name: str) -> str:
        return run_git(self.ws, "rev-parse", f"HEAD:d/{name}")

    def test_blobs_are_read_byte_exact(self):
        got = {n: c for n, _, c in gitops.tree_dir_blobs(self.ws, self.tree, "d", ".txt")}
        self.assertEqual(got, {n: d for n, d in self.FILES.items() if n.endswith(".txt")})
        found = gitops._blobs(self.ws, [self.oid(n) for n in self.FILES])
        self.assertEqual({n: found[self.oid(n)] for n in self.FILES}, self.FILES)

    def test_a_missing_object_is_a_node_error_not_an_index_error(self):
        oid = self.oid("a.txt")
        (self.ws / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        with self.assertRaises(NodeError) as caught:
            gitops.tree_dir_blobs(self.ws, self.tree, "d", ".txt")
        self.assertIn(oid, str(caught.exception))
        self.assertIn("BAD", str(caught.exception))

    def test_the_header_and_the_ends_of_the_answer_are_checked(self):
        for out, word in ((b"abc missing\n", "missing"), (b"abc tree 3\nxyz\n", "tree"), (b"abc blob x\n", "blob x"), (b"abc blob 3", "abc"),
                          (b"abc blob 5\nab", "incomplete"), (b"abc blob 2\nabX", "incomplete"), (b"", "unexpected")):
            with self.assertRaises(RuntimeError, msg=out) as caught:
                gitops._batch_blob(out, 0, "abc")
            self.assertIn("abc", str(caught.exception))
            self.assertIn(word, str(caught.exception), out)
        self.assertEqual(gitops._batch_blob(b"abc blob 2\nab\nnext", 0, b"abc"), (b"ab", 14))

    def test_a_tree_or_an_absent_id_gives_none_in_blobs(self):
        tree_oid = run_git(self.ws, "rev-parse", "HEAD:d")
        absent = "0123456789012345678901234567890123456789"
        self.assertEqual(gitops._blobs(self.ws, [tree_oid, absent, self.oid("a.txt")]),
                         {tree_oid: None, absent: None, self.oid("a.txt"): b"line\n"})


class GoStrings(unittest.TestCase):
    def tokens(self, text: str, language: str = "go") -> list[str]:
        return [t.text for t in mutate.scan(text, language) if t.kind == "string"]

    def test_go_strings_are_one_quote_wide(self):
        for text, want in (('x := ""\ny := "a"\n', ['""', '"a"']), ('f("", "")\n', ['""', '""']), ('a := "a"+""\n', ['"a"', '""']),
                           ("r := '\"'\ns := \"q\"\n", ["'\"'", '"q"']), ("a := ``\nb := `x\ny`\n", ["``", "`x\ny`"]),
                           ('s := "a\\"\\"\\""\n', ['"a\\"\\"\\""'])):
            self.assertEqual(self.tokens(text), want, text)
        self.assertEqual(mutate._skip_string('"" "', 0, "go"), 2)   # not valid Go, but `""` is an empty string and never the start of `"""`

    def test_triple_quotes_stay_for_python_and_kotlin(self):
        self.assertEqual(self.tokens('x = """a "q" b"""\ny = ""\n', "python"), ['"""a "q" b"""', '""'])
        self.assertEqual(self.tokens('val x = """a "q" ${1} b"""\nval y = ""\n', "kotlin"), ['"""a "q" ${1} b"""', '""'])


class PreexecTypes(unittest.TestCase):
    def test_the_calls_have_declared_types_before_the_fork(self):
        made = SimpleNamespace(syscall=SimpleNamespace(), prctl=SimpleNamespace())
        with mock.patch.object(sandbox.ctypes, "CDLL", return_value=made):
            sandbox.preexec()   # the parent's part only: nothing is called
        self.assertEqual(made.syscall.argtypes[0], sandbox.ctypes.c_long)
        self.assertEqual(made.syscall.restype, sandbox.ctypes.c_long)
        self.assertEqual(made.prctl.argtypes, [sandbox.ctypes.c_int] + [sandbox.ctypes.c_ulong] * 4)
        self.assertEqual(made.prctl.restype, sandbox.ctypes.c_int)

    def test_a_child_started_with_it_runs_and_dies_with_the_parent_signal_set(self):
        """Skipped only for an `OSError` of the child's own calls (a kernel that refuses keyctl or prctl: the existing tests of the sandbox decide that);
        any other error in the child (a `ctypes.ArgumentError` from a wrong declaration) fails. `subprocess` hides the child's error behind a
        `SubprocessError`, so the child's work is wrapped here and tells the parent through a pipe which kind it was."""
        called = []
        probe = ("import ctypes,sys;v=ctypes.c_int(0);ctypes.CDLL(None).prctl(2,ctypes.byref(v),0,0,0);print(v.value)")
        read, write = os.pipe()
        inner = sandbox.preexec(lambda: called.append(1))

        def child() -> None:
            try:
                inner()
            except OSError as e:
                os.write(write, b"refused: " + repr(e).encode()[:200])
                raise
            except BaseException as e:
                os.write(write, b"broken: " + repr(e).encode()[:200])
                raise
        try:
            try:
                done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20, preexec_fn=child)
            except subprocess.SubprocessError as e:
                os.set_blocking(read, False)
                try:
                    told = os.read(read, 400).decode(errors="replace")
                except BlockingIOError:
                    told = ""
                if told.startswith("refused: "):   # the kernel refused a call: nothing here to test
                    self.skipTest(told)
                self.fail(f"the child failed for another reason ({e}): {told or 'it said nothing'}")
        finally:
            os.close(read)
            os.close(write)
        self.assertEqual(done.stdout.strip(), "9")   # SIGKILL, kept across the exec
        self.assertEqual(done.returncode, 0)


class Quiet:
    """A context with the hooks `Graph` uses and nothing else."""
    def __init__(self, fail_notes: bool = False):
        self.notes, self.fail_notes, self.events = [], fail_notes, []

    def record_note(self, text: str) -> None:
        if self.fail_notes:
            raise OSError("disk full")
        self.notes.append(text)

    def event(self, kind, **fields):
        self.events.append(kind)


class NonFatal(unittest.TestCase):
    def test_a_failing_shadow_leaves_a_note_and_goes_on(self):
        ctx = Quiet()
        with mock.patch.object(graph.gates, "shadow", side_effect=ValueError("bad\nthing " + "x" * 500)):
            graph.Graph._shadow(ctx, {}, "a", "b")
        self.assertEqual(len(ctx.notes), 1)
        self.assertIn("gate shadow", ctx.notes[0])
        self.assertIn("ValueError: bad thing", ctx.notes[0])
        self.assertNotIn("\n", ctx.notes[0])
        self.assertLess(len(ctx.notes[0]), 300)

    def test_a_failing_retro_leaves_a_note_and_goes_on(self):
        ctx = Quiet()
        with mock.patch("factory.retro.run", side_effect=RuntimeError("boom")):
            graph.Graph._retro(ctx, {})
        self.assertEqual(len(ctx.notes), 1)
        self.assertIn("retro", ctx.notes[0])
        self.assertIn("RuntimeError: boom", ctx.notes[0])

    def test_a_recorder_that_fails_or_is_missing_changes_nothing(self):
        with mock.patch.object(graph.gates, "shadow", side_effect=ValueError("x")), mock.patch("factory.retro.run", side_effect=ValueError("y")):
            for ctx in (Quiet(fail_notes=True), SimpleNamespace()):
                graph.Graph._shadow(ctx, {}, "a", "b")
                graph.Graph._retro(ctx, {})


class ToolFallback(tms.ToolBase):
    def test_a_failing_tool_warns_and_the_built_in_result_follows(self):
        out = self.tool("echo crashed; exit 3\n", cmd=self.same, max=5)
        self.assertEqual((out.counted, out.noticed), (4, 4))
        self.assertTrue(out.shown_note.startswith("WARNING: the stack's mutation tool"), out.shown_note)   # what the operator is shown
        self.assertIn("exit 3", out.shown_note)
        self.assertIn("built-in mutator was used", out.shown_note)
        self.assertEqual(out.warning, out.shown_note[len("WARNING: "):out.shown_note.index(". " + out.note)])
        self.assertFalse(out.note.startswith("WARNING"), out.note)   # the note is the built-in result's own
        self.assertEqual(gate.MutationResult.from_json(out.to_json()), out)   # the state keeps the warning with the rest

    def test_a_warning_does_not_hide_an_environmental_verdict(self):
        """A slow-machine or red-baseline verdict that follows a failed tool is still the environment's: not kept."""
        for note in (gate.SLOW_NOTE + ". 0 counted, 0 noticed", gate.BASELINE_NOTE + " (exit 1)"):
            plain = gate.MutationResult(False, "red", note)
            warned = gate._with_warning(plain, ["the stack's mutation tool `mut` gave no usable result (exit 3); the built-in mutator was used"])
            self.assertTrue(plain.environmental)
            self.assertTrue(warned.environmental, note)
            self.assertTrue(warned.shown_note.startswith("WARNING: ") and warned.shown_note.endswith(note))
        kept = gate._with_warning(gate.MutationResult(False, "red", "4 counted, 1 noticed"), ["w"])
        self.assertFalse(kept.environmental)

    def test_no_count_line_is_named(self):
        out = self.tool("echo nothing\n", cmd=self.same, max=5)
        self.assertIn("no count line", out.shown_note)

    def test_a_tool_that_works_gives_no_warning(self):
        out = self.tool("echo killed=4 total=5\n")
        self.assertNotIn("WARNING", out.note)
        self.assertTrue(out.note.startswith("tool:"))

    def test_the_callback_is_told_once(self):
        told = []
        (self.src / "tool.sh").write_text("exit 1\n")
        from factory import mutation_tool
        got = mutation_tool.run_tool(self.src, stack=self.stack_with(), sources={"app/calc.py": (self.src / "app" / "calc.py").read_text()},
                                     added={}, timeout=20, floor=60.0, fallback=told.append)
        self.assertIsNone(got)
        self.assertEqual(len(told), 1)
        self.assertIn("exit 1", told[0])
        self.assertLess(len(told[0]), 300)


if __name__ == "__main__":
    unittest.main()
