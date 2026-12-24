"""Added skip markers. A build (with a stack, or `factory new`) refuses every one. A change run without a stack lets a few through, judged from
single lines, and nothing passes silently: the code review is shown each with what let it through."""
from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path
from unittest import mock

import test_change as tc
import test_factory as tf
from factory import gate as gate_mod
from factory import gatehelpers, gitops, nodes, stacks

PY = "import pytest\nimport sys\n\n\ndef test_a():\n"
GO = 'package a\n\nimport (\n\t"runtime"\n\t"testing"\n)\n\nfunc TestA(t *testing.T) {\n'
GO_IF = GO + '\tif runtime.GOOS == "windows" {\n\t\tt.Skip("no windows")\n\t}\n}\n'
GO_BARE = GO + '\tt.Skip("no windows")\n}\n'
NODE = 'const test = require("node:test");\n'

# The ways a reviewer got a live skip past a rule that read the language: (name, file, before, after). The last element of each is what runs.
DODGES = [
    ("py continued string", "test_a.py", "", PY + '    s = "\\\n# "; pytest.skip("x")\n'),
    ("py form feed in a string", "test_a.py", "", PY + '    s = "\x0c# "; pytest.skip("x")\n'),
    ("py u2028 in a string", "test_a.py", "", PY + '    s = "\u2028# "; pytest.skip("x")\n'),
    ("py f-string", "test_a.py", "", PY + '    s = f"{"""\n# """}"; pytest.skip("x")\n'),
    ("py lone CR", "test_a.py", "", PY + '    pass\r# x\r    pytest.skip("x")\n'),
    ("js template literal", "a.test.js", "", NODE + 'const s = `\\`\n// `; test.skip("a", f);\n'),
    ("js regex", "a.test.js", "", NODE + 'const s = [/`/, `\n// `]; test.skip("a", f);\n'),
    ("js u2028 after a comment", "a.test.js", "", NODE + '// a\u2028test.skip("a", f);\n'),
    ("java text block", "ATest.java", "", 'class ATest {\n  String s = """\n    \\"""\n// """; @Disabled @Test void a() {}\n}\n'),
    ("kotlin nested template", "ATest.kt", "", 'class ATest {\n  val s = "${"""\n// """}"; @Disabled @Test fun a() {}\n}\n'),
    ("go raw string", "a_test.go", "", 'package a\nvar s = `"\n// `; func TestA(t *testing.T) { t.Skip() }\n'),
    ("except ImportError to bare", "test_a.py", PY + '    try:\n        import docker\n    except ImportError:\n        pytest.skip("no docker")\n    assert f()\n',
     PY + '    pytest.skip("no docker")\n    assert f()\n'),
    ("else to bare", "test_a.py", PY + '    if x:\n        y()\n    else:\n        pytest.skip("no")\n    assert f()\n', PY + '    pytest.skip("no")\n    assert f()\n'),
    ("switch to bare", "a_test.go", GO + '\tswitch runtime.GOOS {\n\tcase "windows":\n\t\tt.Skip("no")\n\t}\n}\n', GO + '\tt.Skip("no")\n}\n'),
    ("if to bare", "a_test.go", GO_IF, GO_BARE),
    ("js skip moved to another test", "a.test.js", 'test(\n  "a",\n  { skip: true },\n  fa);\ntest(\n  "b",\n  fb);\n', 'test(\n  "a",\n  fa);\ntest(\n  "b",\n  { skip: true },\n  fb);\n'),
    ("decorator moved to the other class", "test_a.py", 'import unittest\nclass A:\n    @unittest.skip("x")\n    def test_a(self): pass\nclass B:\n    def test_a(self): pass\n',
     'import unittest\nclass A:\n    def test_a(self): pass\nclass B:\n    @unittest.skip("x")\n    def test_a(self): pass\n'),
]


class Markers(tf.Base):
    def setUp(self):
        super().setUp()
        gitops.init(self.ws)

    def put(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.ws / name).parent.mkdir(parents=True, exist_ok=True)
            (self.ws / name).write_bytes(text.encode())

    def commit(self, files: dict[str, str]) -> str:
        self.put(files)
        tf.commit_all(self.ws, "step")
        return gitops.head_tree(self.ws)

    def step(self, files: dict[str, str], base: str | None, stack: stacks.Stack | None = None) -> str:
        """What the gate says of the tree that puts `files` on HEAD; the tree is committed afterwards, whatever it says."""
        self.put(files)
        tree = gitops.stage_all(self.ws)
        try:
            return nodes.marker_problem(self.ws, tree, stack, base=base)
        finally:
            gitops.commit_staged(self.ws, tree, "step")

    def listed(self, base: str) -> str:
        return gatehelpers.skip_list(self.ws, base, gitops.head_tree(self.ws))

    def demo(self) -> stacks.Stack:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        tf.make_stack(Path(d.name), top={"skip_markers": r"\b[tbf]\.Skip\("})
        return stacks.load(Path(d.name), "demo")


class NothingPassesSilently(Markers):
    def test_each_dodge_is_refused_or_shown_to_the_review(self):
        for label, name, before, after in DODGES:
            with self.subTest(label):
                base = self.commit({name: before})
                refused = self.step({name: after}, base)
                shown = [line for line in self.listed(base).split("\n") if line.startswith("> ")]
                self.assertTrue(refused or shown, "let through and not listed")
                (self.ws / name).unlink()
                tf.commit_all(self.ws, "clear")

    def test_the_entry_has_the_file_line_reason_and_three_lines_on_either_side_in_a_fence(self):
        base = self.commit({"keep.txt": "x\n"})
        self.assertEqual(self.step({"a_test.go": GO_IF + "// ``` not the end of the fence\n"}, base), "")
        got = self.listed(base)
        self.assertTrue(got.startswith("- a_test.go:10: it is under an `if`\n````\n  7: \n"), got)
        self.assertIn('\n> 10: \t\tt.Skip("no windows")\n', got)
        self.assertTrue(got.endswith("13: // ``` not the end of the fence\n````"), got)

    def test_a_list_too_long_to_show_whole_turns_the_gate_red(self):
        base = self.commit({"keep.txt": "x\n"})
        many = lambda n: "".join(f"@unittest.skipIf(sys.x, 'r')\ndef test_{i}(): pass\n" for i in range(n))
        self.assertEqual(self.step({"test_a.py": many(5)}, base), "")
        self.assertEqual(self.listed(base).count("conditional skip"), 5)
        self.assertIn("too long for the code review", self.step({"test_b.py": many(200)}, base))
        with mock.patch.object(gatehelpers, "MAX_SKIP_LIST", len(self.listed(base))):
            self.assertEqual(self.step({"ok.py": "x = 1\n"}, base), "")

    def test_a_skip_that_a_later_step_alters_is_still_listed(self):
        base = self.commit({"keep.txt": "x\n"})
        self.assertEqual(self.step({"a_test.go": GO_IF}, base), "")
        stripped = GO + '\t\tt.Skip("no windows")\n}\n'   # the `if` is gone and the skip line is as it was
        self.step({"a_test.go": stripped}, base)
        self.assertIn("a_test.go:9: no reason found", self.listed(base))


    def test_over_two_steps_a_line_is_let_through_only_if_the_review_is_shown_it(self):
        other = GO_IF.replace('== "windows"', '!= "plan9"')
        two = "package a\n\nfunc {}(t *testing.T) {{\n{}}}\n\nfunc {}(t *testing.T) {{\n{}}}\n"
        skip = '\tt.Skip("x")\n'
        for label, start, first, second, passes in (
                ("removed, then back under another condition", GO_IF, GO + "}\n", other, False),
                ("tests swapped, then moved to the other one", two.format("A", skip, "B", ""), two.format("B", "", "A", skip), two.format("B", skip, "A", ""), False),
                ("removed, then the file as it was", GO_IF, GO + "}\n", GO_IF, True)):
            with self.subTest(label):
                base = self.commit({"a_test.go": start})
                self.step({"a_test.go": first}, base)
                got = self.step({"a_test.go": second}, base)
                if passes:
                    self.assertEqual(got, "")
                else:
                    self.assertTrue(got or "\n> " in self.listed(base), "let through and not listed")
                    self.assertIn("cannot be shown to the code review", got)
                (self.ws / "a_test.go").unlink()
                tf.commit_all(self.ws, "clear")


class Rules(Markers):
    def check(self, before: str, after: str, name: str = "test_a.py") -> str:
        base = self.commit({name: before})
        got = self.step({name: after}, base)
        (self.ws / name).unlink()
        tf.commit_all(self.ws, "clear")
        return got

    def test_what_is_let_through(self):
        for name, before, after in (("a_test.go", "", GO_IF), ("a_test.go", GO_IF, GO_IF.replace("\t\tt.Skip", "\t\t\tt.Skip")),
                                    ("a.py", "", "# never call pytest.skip( here\n"), ("a.go", "", "// t.Skip( is refused\n"),
                                    ("t.py", "", "@unittest.skipIf(sys.platform == 'x', 'r')\n"), ("t.py", "", "@pytest.mark.skipif(\n"),
                                    ("t.py", "", "@pytest.mark.skipif(\"sys.x == 'y'\", reason='r')\n"), ("t.py", "", "np = pytest.importorskip('numpy')\n"),
                                    ("t.py", "", PY + "    if sys.x:  # why\n        pytest.skip('r')\n")):
            with self.subTest(after=after):
                self.assertEqual(self.check(before, after, name), "")

    def test_what_is_refused(self):
        for after in ("@unittest.skip('r')\n", "@unittest.skipIf(True, 'r')\n", "@unittest.skipUnless(False, 'r')\n",
                      "@pytest.mark.skipif('1 == 1', reason='r')\n", PY + "    pytest.skip('r')\n", PY + "    if True:\n        pytest.skip('r')\n",
                      PY + "    if 1 == 1:  # windows\n        pytest.skip('r')\n", PY + "    if sys.x:\n        y()\n        pytest.skip('r')\n",
                      PY + "    if sys.x:\n    pytest.skip('r')\n"):
            with self.subTest(after=after):
                got = self.check("", after)
                self.assertIn("new skip/xfail markers added:\ntest_a.py: ", got)
                self.assertIn("early return", got)

    def test_one_removal_pays_for_one_addition_in_the_same_file(self):
        got = self.check(GO_BARE, GO + '\t\tt.Skip("no windows")\n\t\tt.Skip("no windows")\n}\n', "a_test.go")
        self.assertEqual(got.count('a_test.go: t.Skip("no windows")'), 1, got)
        base = self.commit({"a_test.go": GO_BARE})
        (self.ws / "a_test.go").unlink()
        self.assertIn('b_test.go: t.Skip', self.step({"b_test.go": GO_BARE}, base))

    def test_a_build_refuses_comments_moves_and_conditional_skips(self):
        moved = GO_IF.replace("\t\tt.Skip", "\t\t\tt.Skip")
        for stack in (None, self.demo()):
            for before, after in (("", "package a\n// t.Skip( is refused\n"), (GO_IF, moved), ("", GO_IF), *(("", d[3]) for d in DODGES[:1])):
                with self.subTest(stack=stack is not None, after=after):
                    self.commit({"a_test.go": before})
                    got = self.step({"a_test.go": after}, None, stack)   # no `base`: `factory new`
                    if stack is not None:
                        (self.ws / "a_test.go").write_text("x\n")
                        tf.commit_all(self.ws, "clear")
                        self.commit({"a_test.go": before})
                        got = self.step({"a_test.go": after}, "HEAD^{tree}", stack)   # a change run with a stack
                    self.assertIn("new skip/xfail markers added:\n", got)
                    self.assertIn("early return", got)
                    self.assertNotIn("Allowed", got)
                    (self.ws / "a_test.go").unlink()
                    tf.commit_all(self.ws, "clear")

    def test_the_gate_lets_them_through_in_a_change_run_alone(self):
        tf.write(self.ws, ".factory/contract.json", json.dumps({"test_cmd": tf.TEST_CMD}))
        tf.add_test(self.ws, "a")
        base = self.commit({"keep.txt": "x\n"})
        self.put({"a_test.go": GO_IF})
        for change, ok in ((None, False), ({"base_tree": base}, True)):
            with self.subTest(change=change):
                got = nodes.gate(self.ctx(), {"change": change, "node": "implement"})
                self.assertEqual(got.ok, ok, got.reason)


class EveryMarkerOfTheLine(Markers):
    def test_a_condition_named_in_a_comment_or_a_string_lets_nothing_through(self):
        for line in ("@unittest.skip('x')  # skipIf(sys.x, 'r')", "@unittest.skip('skipIf(sys.x)')", "pytest.skip('x')  # importorskip('y')",
                     "s = 'pytest.mark.skipif(sys.x)'; pytest.skip('r')"):
            with self.subTest(line):
                self.assertEqual(gate_mod._skip_reason([line], 0), "")
        for line in ('@unittest.skipIf(sys.platform == "win32", "x")', "@pytest.mark.skipif(sys.x, reason='r')", 'foo = pytest.importorskip("foo")'):
            with self.subTest(line):
                self.assertEqual(gate_mod._skip_reason([line], 0), "it names a conditional skip")
        base = self.commit({"keep.txt": "x\n"})
        self.assertEqual(self.step({"test_a.py": "from unittest import skipIf, skipUnless\n@skipIf(sys.x, 'r')\n@skipUnless(sys.y, 'r')\n@skipIf(True, 'r')\n"}, base), "")


class UnjudgedForms(Markers):
    FORMS = {"test_u.py": "self.skipTest('x')\nraise unittest.SkipTest('x')\npytestmark = pytest.mark.skip('x')\n",
             "a.test.js": "it.only('a', f)\n", "ATest.java": "assumeTrue(x);\n@DisabledOnOs(OS.LINUX)\n"}

    def test_they_are_named_to_the_review_in_one_bounded_line_and_never_refuse(self):
        base = self.commit({"keep.txt": "x\n"})
        self.assertEqual(self.step(self.FORMS, base), "")
        got = self.listed(base)
        for where in ("test_u.py:1", "test_u.py:3", "a.test.js:1", "ATest.java:1", "ATest.java:2"):
            self.assertIn(where, got)
        self.assertNotIn("skipTest('x')", got)
        self.assertEqual(self.step({"test_many.py": "self.skipTest('x')\n" * 3000}, base), "")
        self.assertIn(" more", self.listed(base))
        self.assertLess(len(self.listed(base)), 2000)

    def test_a_moved_one_is_still_only_named(self):
        base = self.commit({"test_a.py": "self.skipTest('x')\nx = 1\n"})
        self.assertEqual(self.step({"test_a.py": "x = 1\nself.skipTest('x')\n"}, base), "")
        self.assertIn("the gate does not judge this form: test_a.py:2", self.listed(base))

    def test_context_lines_are_clipped_and_the_marker_line_is_not(self):
        base = self.commit({"keep.txt": "x\n"})
        self.step({"test_a.py": "a = '" + "a" * 500 + "'\n@unittest.skipIf(sys.x, '" + "m" * 500 + "')\n"}, base)
        got = self.listed(base)
        self.assertIn("m" * 500, got)
        self.assertNotIn("a" * 300, got)

    def test_the_names_for_the_report_hold_no_text_of_the_project(self):
        base = self.commit({"keep.txt": "x\n"})
        self.assertEqual(gatehelpers.skip_names(self.ws, base, gitops.head_tree(self.ws)), [])
        self.step({"test_a.py": "@unittest.skipIf(sys.x, '@someone')\n", "@types/a.test.js": "it.only('@other', f)\n"}, base)
        got = gatehelpers.skip_names(self.ws, base, gitops.head_tree(self.ws))
        self.assertEqual(got, ["`test_a.py:1`: it names a conditional skip", "`@types/a.test.js:1`: the gate does not judge this form"])
        self.assertEqual(gatehelpers.skip_names(self.ws, base, gitops.head_tree(self.ws), chars=60)[1], "and 1 more")
        base = gitops.head_tree(self.ws)
        self.step({"a\n\n@x/test_b.py": "pytest.skip('r')  # x\n"}, base)
        (got,) = gatehelpers.skip_names(self.ws, base, gitops.head_tree(self.ws))
        self.assertTrue(got.startswith("`a @x/test_b.py:1`: "), got)
        base = self.commit({"keep.txt": "y\n"})
        self.step({"test_c.py": "self.skipTest('x')\n", "test_d.py": "self.skipTest('x')\n"}, base)
        with mock.patch.object(gatehelpers, "MAX_SKIP_NAMES", 1):
            self.assertEqual(gatehelpers.skip_names(self.ws, base, gitops.head_tree(self.ws))[1], "and 1 more")


class ReadingOnlyWhatMatches(Markers):
    PIECES = [b'pytest.skip("a")', b'  t.Skip()', b'x = 1', b'', b'# pytest.skip(', b'@@ -1 +1 @@', b'+++ b/x', b'a\rpytest.skip("b")', b'a\x0cit.only(c)',
              "a\u2028pytest.skip(d)".encode(), "a\x85t.Skip()".encode(), b'\xffpytest.skip("e")', b'pytest.skip("f")\r', b'-pytest.skip("z")', b'self.skipTest()']

    def test_the_skips_are_those_of_reading_every_file_whole(self):
        """`added_at(..., wanted)` looks for the pattern in git's added rows and reads a file only when one has it. That is safe because every piece
        `change_skips` judges is part of one added row decoded alone in the same way, and the pattern has no anchor and looks at nothing before a match."""
        rnd = random.Random(7)

        def blob() -> bytes:
            body = b"\n".join(rnd.choice(self.PIECES) for _ in range(rnd.randint(0, 8)))
            return (b"\0" if rnd.random() < .05 else b"") + body + (b"\n" if rnd.random() < .7 else b"")

        def tree(files: dict[str, bytes]) -> str:
            for name, data in files.items():
                (self.ws / name).write_bytes(data)
            return gitops.stage_all(self.ws)

        found = 0
        for _ in range(30):
            files = {n: blob() for n in ("a.py", "b_test.go", "c d.js")}
            before = tree(files)
            for name, data in files.items():
                rows = data.split(b"\n")
                for _ in range(rnd.randint(0, 3)):
                    rows.insert(rnd.randint(0, len(rows)), rnd.choice(self.PIECES))
                files[name] = b"\n".join(rows) if rnd.random() < .8 else blob()
            files["new.py"] = blob()
            after = tree(files)
            whole = gate_mod.change_skips(gitops.added_at(self.ws, before, after))
            self.assertEqual(gate_mod.change_skips(gitops.added_at(self.ws, before, after, gate_mod.SHOWN_SKIPS)), whole)
            found += len(whole)
            (self.ws / "new.py").unlink()
        self.assertGreater(found, 50)

    def test_a_file_that_adds_no_match_is_named_and_not_read(self):
        base = self.commit({"a.py": "x = 1\n"})
        tree = self.commit({"a.py": "x = 2\n"})
        self.assertEqual(gitops.added_at(self.ws, base, tree, gate_mod.SHOWN_SKIPS), [("a.py", [], [], [])])


class Run(tc.ChangeBase):
    """One change run over a fake model. It has no tests of its own."""

    files: dict[str, str] = {}

    def go(self, *attempts: dict[str, str]):
        for name, text in self.files.items():
            (self.target / name).write_text(text)
        tc.sh(self.target, "add", "-A", "-f")
        tc.sh(self.target, "commit", "-q", "--allow-empty", "-m", "more")

        def implement(ws, n):
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.add_test(ws, "bye")
            for name, text in attempts[min(n, len(attempts)) - 1].items():
                (ws / name).write_text(text)
            return {"done": True, "summary": "did it"}
        self.cfg["max_attempts_per_issue"] = 3
        self.change(script=self.script(implement=implement, review=lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}))
        told = [p for n, p in self.llm.prompts if n == "implement"]
        review = [p for n, p in self.llm.prompts if n == "review"]
        self.assertTrue(review, self.out + self.err)
        return told, review[0]


class EndToEnd(Run):
    def test_a_conditional_skip_passes_the_gate_and_the_review_is_shown_it(self):
        told, review = self.go({"a_test.go": GO_IF})
        self.assertEqual(len(told), 1, self.out + self.err)
        self.assertIn("under a real condition", told[0])
        self.assertIn("- a_test.go:10: it is under an `if`", review)
        self.assertIn("untrusted text", review)

    def test_a_comment_passes_the_gate_and_the_review_is_shown_it(self):
        told, review = self.go({"note.py": "# never call pytest.skip( here\n"})
        self.assertEqual(len(told), 1, self.out + self.err)
        self.assertIn("- note.py:1: it starts like a comment", review)

    def test_an_unconditional_skip_is_sent_back_with_what_is_allowed(self):
        told, review = self.go({"a_test.go": GO_BARE}, {"a_test.go": GO_IF})
        self.assertEqual(len(told), 2, self.out + self.err)
        self.assertIn("new skip/xfail markers added:", told[1])
        self.assertIn("early return", told[1])
        self.assertIn("- a_test.go:10: it is under an `if`", review)


class EndToEndMoved(Run):
    files = {"a_test.go": GO_IF}

    def test_a_re_indented_skip_passes_the_gate_and_the_review_is_shown_it(self):
        told, review = self.go({"a_test.go": GO_IF.replace("\t\tt.Skip", "\t\t\tt.Skip")})
        self.assertEqual(len(told), 1, self.out + self.err)
        self.assertIn("- a_test.go:10: an equal line was removed from this file", review)



class NamedInTheReport(Run):
    def test_the_report_names_each_new_skip_by_place_and_reason(self):
        self.go({"note.py": "# never call pytest.skip( here @someone\n"})
        report = tc.sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md")
        self.assertIn("## Skips this change adds\n\n- `note.py:1`: it starts like a comment", report)
        self.assertNotIn("@someone", report.split("## Skips this change adds")[1].split("##")[0])
