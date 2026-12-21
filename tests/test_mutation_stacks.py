"""The mutation check through the stack: a stack may declare its own mutation tool (`[mutation] tool`), the built-in changes are made for Go and Kotlin
sources as for Python's, the survivors of a tool reach the review, and a stack's own table is read as before. Fake tools only: nothing is downloaded."""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_factory as tf  # noqa: E402
from factory import gate, mutate, mutation_tool, nodes, stacks  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOOL = {"tool": "sh tool.sh {files}", "tool_pattern": r"^killed=(?P<killed>\d+) total=(?P<total>\d+)$", "tool_survivor": r"^SURVIVED .*$"}

GO = ("package domain\n\nfunc Big(n int) bool {\n\tif n >= 10 {\n\t\treturn true\n\t}\n\treturn false\n}\n\nfunc Add(a, b int) int {\n\treturn a + b\n}\n")
GO_TEST = ("package domain\n\nimport \"testing\"\n\nfunc TestBig(t *testing.T) {\n\tif !Big(10) || Big(9) || Big(0) {\n\t\tt.Fatal(\"big\")\n\t}\n}\n\n"
           "func TestAdd(t *testing.T) {\n\tif Add(2, 3) != 5 {\n\t\tt.Fatal(\"add\")\n\t}\n}\n")
KT = ("package app.domain\n\nfun big(n: Int): Boolean {\n    if (n >= 10) {\n        return true\n    }\n    return false\n}\n\nfun add(a: Int, b: Int): Int = a + b\n")


class ToolBase(tf.MutationRun):
    """`MutationRun`'s directory and stack helper, with a stack whose `[mutation]` declares a tool; the tests of the parent class are not repeated."""

    def stack_with(self, **mutation) -> stacks.Stack:
        return self.stack(**{**TOOL, "cmd": "true", **mutation})   # the tests pass on the code as it is (the tool runs after that baseline)

    def tool(self, script: str, added=None, **mutation):
        (self.src / "tool.sh").write_text(script)
        stack = self.stack_with(**mutation)
        sources = {"app/calc.py": (self.src / "app" / "calc.py").read_text()}
        return gate.run_mutation(self.src, stack=stack, sources=sources, added=added or {}, seed="s", timeout=20, floor=60.0)


for _name in [n for n in dir(tf.MutationRun) if n.startswith("test_")]:
    setattr(ToolBase, _name, None)   # the inherited tests are the parent's, not run again here


class ToolDeclared(ToolBase):
    def test_a_stack_with_no_tool_has_none_and_a_tool_is_read_from_the_table(self):
        self.assertIsNone(self.stack().mutation.tool)
        tool = self.stack_with(tool_timeout_s=40).mutation.tool
        self.assertEqual((tool.cmd, tool.timeout_s), ("sh tool.sh {files}", 40))

    def test_a_tool_is_refused_without_files_or_without_the_named_groups(self):
        for bad in ({"tool": "sh tool.sh"}, {"tool_pattern": r"(\d+) (\d+)"}, {"tool_timeout_s": 0}, {"tool_survivor": "("}):
            with self.assertRaises(stacks.StackError, msg=str(bad)):
                self.stack_with(**bad)
        with self.assertRaises(stacks.StackError):
            self.stack(tool_pattern=TOOL["tool_pattern"])   # a pattern with no tool

    def test_the_tool_does_not_change_the_changes_drawn_for_a_stack_that_has_none(self):
        self.assertNotIn("tool", repr(self.stack_with().mutation))   # the seed of the built-in changes is made from the repr: it stays what it was

    def test_the_table_survives_the_snapshot(self):
        stack = self.stack_with(tool_timeout_s=40)
        again = stacks.from_snapshot(stacks.snapshot(stack), stack.name)
        self.assertEqual(again.mutation.tool, stack.mutation.tool)


class ToolRun(ToolBase):
    def test_the_count_the_tool_prints_is_the_verdict_and_the_survivors_are_kept(self):
        out = self.tool("echo noise; echo 'SURVIVED app/calc.py:3 `>` became `>=`'; echo killed=4 total=5\n")
        self.assertEqual((out.ok, out.counted, out.noticed, out.score), (True, 5, 4, 80.0))
        self.assertEqual(out.survivors, ("SURVIVED app/calc.py:3 `>` became `>=`",))
        self.assertTrue(out.judged)

    def test_a_low_score_is_red_and_the_reason_lists_the_survivors(self):
        out = self.tool("echo SURVIVED app/calc.py:9 x; echo killed=1 total=5\n")
        self.assertFalse(out.ok)
        self.assertIn("1 of 5", out.reason)
        self.assertIn("SURVIVED app/calc.py:9 x", out.reason)

    def test_the_floor_is_the_one_the_built_in_check_uses(self):
        self.assertTrue(self.tool("echo killed=3 total=5\n").ok)   # 60 % is the floor

    def test_the_tool_gets_the_changed_files_only_and_the_sources_are_restored(self):
        (self.src / "app" / "other.py").write_text("x = 1\n")
        stack = self.stack_with()
        (self.src / "tool.sh").write_text('echo "$@" > seen; echo x >> app/calc.py; echo killed=5 total=5\n')
        sources = {"app/calc.py": CALC_TEXT(self), "app/other.py": "x = 1\n"}
        gate.run_mutation(self.src, stack=stack, sources=sources, added={"app/other.py": {"x = 1"}}, seed="s", timeout=20, floor=60.0)
        self.assertEqual((self.src / "seen").read_text().split(), ["app/other.py"])
        self.assertEqual((self.src / "app" / "calc.py").read_text(), CALC_TEXT(self))

    def test_with_no_changed_line_every_source_file_is_given(self):
        self.assertEqual(mutation_tool.changed_files({"b.py": "", "a.py": ""}, {}), ["a.py", "b.py"])
        self.assertEqual(mutation_tool.changed_files({"b.py": "", "a.py": ""}, {"b.py": {"x"}}), ["b.py"])

    def test_file_names_are_quoted(self):
        cmd = mutation_tool.command(self.stack_with().mutation.tool, ["a b.py", "c'd.py"])
        self.assertEqual(cmd, "sh tool.sh 'a b.py' 'c'\"'\"'d.py'")

    def test_a_tool_that_gives_no_count_falls_back_to_the_built_in_changes(self):
        broken = self.tool("echo crashed; exit 3\n", cmd=self.same, max=5)
        self.assertEqual((broken.counted, broken.noticed), (4, 4))   # (decided green at four of five) the built-in changes ran: the command that fails on every change noticed them
        self.assertNotIn("tool:", broken.note)

    def test_two_count_lines_or_a_total_of_zero_are_not_a_count(self):
        for script in ("echo killed=1 total=1; echo killed=1 total=1\n", "echo killed=0 total=0\n", "echo killed=9 total=5\n"):
            out = self.tool(script, cmd=self.same, max=5)
            self.assertNotIn("tool:", out.note, script)

    def test_one_changed_site_is_not_a_verdict(self):
        out = self.tool("echo killed=1 total=1\n", cmd=self.same, max=5)
        self.assertNotIn("tool:", out.note)
        self.assertEqual(out.counted, 4)

    def test_a_tool_that_exits_non_zero_is_no_verdict_whatever_it_printed(self):
        out = self.tool("echo killed=5 total=5; exit 2\n", cmd=self.same, max=5)
        self.assertNotIn("tool:", out.note)
        self.assertEqual(out.counted, 4)

    def test_a_red_baseline_is_the_built_in_red_result_and_the_tool_does_not_run(self):
        out = self.tool("echo ran > ran; echo killed=5 total=5\n", cmd="false")
        self.assertFalse(out.ok)
        self.assertIn(gate.BASELINE_NOTE, out.note)
        self.assertFalse((self.src / "ran").exists())

    def test_a_tool_that_outlives_its_cap_falls_back(self):
        out = self.tool("sleep 30\n", cmd=self.same, max=5, tool_timeout_s=1)
        self.assertEqual(out.counted, 4)

    def test_the_kept_verdict_depends_on_the_tool(self):
        a, b = self.stack_with(), self.stack_with(tool="sh other.sh {files}")
        self.assertNotEqual(nodes.mutation_key(a, [], 60.0), nodes.mutation_key(b, [], 60.0))
        self.assertEqual(nodes.mutation_key(self.stack(), [], 60.0), nodes.mutation_key(self.stack(), [], 60.0))


def CALC_TEXT(case) -> str:
    return tf.CALC


class BuiltInChangesPerLanguage(unittest.TestCase):
    """The factory's own changes for the other two stacks: comparison, boundary, boolean literal and arithmetic, in Go and in Kotlin."""

    def operators(self, text: str, language: str) -> set[str]:
        return {s.describe().split(" (")[0] for s in mutate.sites(text, language, "x")}

    def test_go_sites(self):
        found = " | ".join(s.describe() for s in mutate.sites(GO, "go", "domain/b.go"))
        for expect in ("`>=` became `>`", "`true` became `false`", "`+` became `-`", "`10` became `11`"):
            self.assertIn(expect, found)

    def test_kotlin_sites(self):
        found = " | ".join(s.describe() for s in mutate.sites(KT, "kotlin", "app/domain/b.kt"))
        for expect in ("`>=` became `>`", "`true` became `false`", "`+` became `-`", "`10` became `11`"):
            self.assertIn(expect, found)

    def test_the_shipped_stacks_have_a_mutation_check_on_their_own_test_command_and_no_tool_yet(self):
        for name, language in (("python", "python"), ("go", "go"), ("kotlin", "kotlin")):
            m = stacks.load(REPO / "stacks", name).mutation
            self.assertEqual(m.language, language)
            self.assertIsNone(m.tool, name)   # no tool is pinned in a toolbox: the built-in changes are what runs
            self.assertTrue(m.cmd, name)


@unittest.skipUnless(shutil.which("go"), "the go toolchain is not on PATH")
class GoThroughTheStack(unittest.TestCase):
    """A tiny Go module through `gate.run_mutation` with the go stack's own `[mutation]` table: the built-in changes, run by `go test`, offline."""

    def run_check(self, tests: str):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pkg = root / "internal" / "domain"
        pkg.mkdir(parents=True)
        (root / "go.mod").write_text("module demo\n\ngo 1.21\n")
        (pkg / "b.go").write_text(GO)
        (pkg / "b_test.go").write_text(tests)
        stack = stacks.load(REPO / "stacks", "go")
        return gate.run_mutation(root, stack=stack, sources={"internal/domain/b.go": GO}, added={}, seed="s", timeout=120, floor=60.0,
                                 env={"GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOCACHE": str(root / ".cache"), "HOME": str(root)})

    def test_good_tests_notice_the_changes_and_weak_ones_do_not(self):
        good = self.run_check(GO_TEST)
        self.assertTrue(good.ok, good.reason)
        self.assertGreaterEqual(good.noticed, 3)
        weak = self.run_check("package domain\n\nimport \"testing\"\n\nfunc TestNothing(t *testing.T) {}\n")
        self.assertFalse(weak.ok)
        self.assertTrue(weak.survivors)


if __name__ == "__main__":
    unittest.main()
