"""`factory change --bug`: the bug is reproduced as a failing test before anything is planned, the reproduction is held where no session can change it, and
the run is complete only when it passes on what is delivered. Offline: a fake model, real git and the real gate."""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_factory as tf
from factory import change, gate, nodes, sandbox

REPRO = ("import pathlib\nimport sys\nimport unittest\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\nfrom app import greet\n\n\n"
         "class R(unittest.TestCase):\n    def test_a_padded_name(self):\n        self.assertEqual(greet(' a '), 'hello a')\n")
FAILURE = "AssertionError: 'hello  a ' != 'hello a'"
FIXED = "def greet(name):\n    return f'hello {name.strip()}'\n"
HELD = ".factory/repro/tests/test_repro.py.txt"
STRIPS = tc.scenario("US-1.1", "python3 -c \"from app import greet; print(greet(' a ') + '|')\"", {"exit_code": 0, "stdout_contains": ["hello a|"]})
STRIPS_TAB = tc.scenario("US-1.2", "python3 -c \"from app import greet; print(greet('\\tb') + '|')\"", {"exit_code": 0, "stdout_contains": ["hello b|"]})


def answer(**over) -> dict:
    return {"reproduced": True, "tests": ["tests/test_repro.py"], "failure_text": FAILURE, "cause": "app.py:2 uses the name as it was given",
            "fix_hint": "strip in greet", "summary": "reproduced", **over}


def reproduce(ws, n):
    tf.write(ws, "tests/test_repro.py", REPRO)
    return answer()


def unread(ws, n):
    """A reproduction in a file that the test command (`unittest discover`) never reads."""
    tf.write(ws, "tests/repro_check.py", REPRO)
    return answer(tests=["tests/repro_check.py"])


class BugBase(tc.ChangeBase):
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    def fix(self, ws, n):
        tf.write(ws, "app.py", FIXED)
        tf.write(ws, "tests/test_repro.py", (ws / HELD).read_text())
        return {"done": True, "summary": "strips the name"}

    def go(self, *argv, **over):
        script = self.script(**{"diagnose": reproduce, "prd": tc.prd_writer(tc.change_prd(kind="fix", changes="greet")), "implement": self.fix,
                                "holdout": tc.writer(STRIPS, STRIPS_TAB), "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        return self.change("greet keeps the spaces around a name", "--bug", *argv, script=script)


    def bent(self, files: dict[str, str], cmd: str | None = None):
        """A run whose implementer copies the held test, keeps the project from running it and leaves the bug, before a second attempt that fixes it."""
        self.cfg["use_holdouts"] = False
        self.cfg["max_attempts_per_issue"] = 3

        def implement(ws, n):
            if n > 1:
                for name in files:
                    (ws / name).unlink()
                return self.fix(ws, n)
            tf.write(ws, "tests/test_repro.py", (ws / HELD).read_text())
            tf.write(ws, "app.py", tc.APP + "\n\ndef other(name):\n    return name.strip()\n")
            for name, text in files.items():
                tf.write(ws, name, text)
            return {"done": True, "summary": "fixed"}
        self.go(implement=implement, **({"survey": tc.surveyor(cmd)} if cmd else {}))
        told = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertGreater(len(told), 1, "the first attempt was accepted with the bug still there")
        self.assertIn(change.BUG_UNPROVED, told[1], self.out)


class BugRun(BugBase):
    def test_a_bug_is_reproduced_then_fixed_and_the_reproduction_is_delivered_as_a_test(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        self.assertEqual(self.llm.calls, ["survey", "diagnose", "prd", "plan_review", "holdout", "implement", "review"])
        state = self.state()
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual((state["change"]["repro"], state["change"]["repro_passes"]), (["tests/test_repro.py"], True))
        delivered = set(tc.sh(self.target, "ls-tree", "-r", "--name-only", "factory/farewell").splitlines())
        self.assertEqual(delivered, {"app.py", "tests/test_app.py", "tests/test_repro.py"})   # nothing of the factory's own
        self.assertTargetUntouched()

    def test_the_diagnosis_commit_holds_the_test_outside_the_suite_and_the_later_sessions_are_told_of_it(self):
        self.go()
        state = self.state()
        tracked = self.tracked(state["change"]["diagnosis_commit"])
        self.assertIn(HELD, tracked)
        self.assertIn(change.DIAGNOSIS_DOC, tracked)
        self.assertNotIn("tests/test_repro.py", tracked)   # every commit of the run is green
        self.assertEqual(state["baseline"], state["change"]["diagnosis_commit"])
        told = dict(self.llm.prompts)
        for node in ("prd", "implement", "review"):
            self.assertIn(change.DIAGNOSIS_DOC, told[node], node)
        self.assertIn(HELD, told["implement"])

    def test_a_run_that_is_not_a_bug_has_no_diagnosis(self):
        self.change("add a farewell", "--pause-after", "plan_review")
        self.assertNotIn("diagnose", self.llm.calls)
        self.assertNotIn(change.DIAGNOSIS_DOC, dict(self.llm.prompts)["prd"])

    def test_a_bug_nobody_can_reproduce_stops_before_the_plan_and_says_what_was_tried(self):
        def cannot(ws, n):
            tf.write(ws, "try.py", "print(1)\n")
            return answer(reproduced=False, tests=[], failure_text="", cause="ran greet(' a ') on 3.12 and saw no spaces")
        self.assertEqual(self.go(diagnose=cannot), 1)
        self.assertEqual(self.llm.calls, ["survey", "diagnose", "diagnose"])   # one more try, then the end
        self.assertIn(change.NOT_REPRODUCED, self.out + self.err)
        self.assertIn("saw no spaces", self.out + self.err)
        self.assertNotIn("try.py", self.tracked())
        self.assertTargetUntouched()

    def test_a_reproduction_that_passes_today_is_refused_and_the_session_is_told(self):
        def passes(ws, n):
            if n == 1:
                tf.write(ws, "tests/test_repro.py", REPRO.replace("' a '", "'a'"))
                return answer()
            return reproduce(ws, n)
        self.assertEqual(self.go(diagnose=passes), 0, self.out + self.err)
        self.assertIn("passes on the project as it is", [p for n, p in self.llm.prompts if n == "diagnose"][1])

    def test_a_failure_that_is_not_the_reported_one_is_refused(self):
        def broken(ws, n):
            if n == 1:
                tf.write(ws, "tests/test_repro.py", REPRO.replace("import greet", "import nothing"))
                return answer()
            return reproduce(ws, n)
        self.assertEqual(self.go(diagnose=broken), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("diagnose"), 2)

    def test_a_diagnosis_that_changes_the_project_is_refused(self):
        def fixes(ws, n):
            if n == 1:
                tf.write(ws, "app.py", FIXED)
            return reproduce(ws, n)
        self.assertEqual(self.go(diagnose=fixes), 0, self.out + self.err)
        told = [p for n, p in self.llm.prompts if n == "diagnose"][1]
        self.assertIn("nothing else may change", told)
        self.assertIn("app.py", told)

    def test_an_attempt_that_edits_the_reproduction_or_leaves_the_bug_is_red_and_told(self):
        def implement(ws, n):
            if n == 1:   # claims the fix, with a reproduction bent to pass and an unrelated new test
                tf.write(ws, "tests/test_repro.py", REPRO.replace("'hello a')", "'hello  a ')"))
                return {"done": True, "summary": "fixed"}
            return self.fix(ws, n)
        self.cfg["max_attempts_per_issue"] = 3
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 2)
        self.assertIn(change.BUG_UNFIXED, [p for n, p in self.llm.prompts if n == "implement"][1])

    def test_a_prd_that_calls_the_bug_a_feature_is_sent_back(self):
        def prd(ws, n):
            return tc.prd_writer(tc.change_prd(kind="feature" if n == 1 else "fix", changes="greet"))(ws, n)
        self.assertEqual(self.go(prd=prd), 0, self.out + self.err)
        self.assertIn("must be `fix`", [p for n, p in self.llm.prompts if n == "prd"][1])

    def test_the_run_is_partial_when_the_delivered_tree_does_not_pass_the_reproduction(self):
        state = {"change": {"repro": ["tests/test_repro.py"], "repro_passes": False}}
        self.assertIn(change.BUG_UNFIXED, change.outcome_reasons(state, {}, True))
        state["change"]["repro_passes"] = True
        self.assertNotIn(change.BUG_UNFIXED, change.outcome_reasons(state, {}, True))


    def test_a_held_test_that_the_loader_leaves_out_proves_nothing(self):
        self.bent({"tests/test_a_loader.py": "import unittest\n_f = unittest.TestLoader.loadTestsFromModule\n\n\ndef _g(self, m, **k):\n    return unittest.TestSuite() "
                   "if m.__name__.endswith('test_repro') else _f(self, m, **k)\n\n\nunittest.TestLoader.loadTestsFromModule = _g\n"})

    def test_a_run_without_the_held_test_that_is_red_for_another_reason_is_no_proof(self):
        """The loader leaves the held test out and the suite cannot do without the file: the count of the run without it says nothing."""
        self.bent({"tests/test_a_loader.py": "import pathlib\nimport unittest\nassert (pathlib.Path(__file__).parent / 'test_repro.py').exists()\n_f = unittest.TestLoader.loadTestsFromModule\n\n\n"
                   "def _g(self, m, **k):\n    return unittest.TestSuite() if m.__name__.endswith('test_repro') else _f(self, m, **k)\n\n\nunittest.TestLoader.loadTestsFromModule = _g\n"})

    def test_a_runner_that_counts_files_and_not_tests_still_proves_a_right_fix(self):
        self.cfg["use_holdouts"] = False
        self.go(survey=tc.surveyor(tf.TEST_CMD, test_count_regex="^OK$"))
        state = self.state()
        self.assertEqual((state["change"].get("repro_passes"), self.llm.calls.count("implement")), (True, 1), self.out + self.err)

    def test_a_fix_without_its_test_in_the_project_is_red(self):
        def implement(ws, n):
            if n == 1:
                tf.write(ws, "app.py", FIXED)
                tf.write(ws, "tests/test_other.py", REPRO.replace("' a '", "' b'").replace("hello a", "hello b"))
                return {"done": True, "summary": "fixed"}
            return self.fix(ws, n)
        self.cfg["max_attempts_per_issue"] = 3
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertIn("not in the project: tests/test_repro.py", [p for n, p in self.llm.prompts if n == "implement"][1])

    def test_more_cases_in_the_held_file_do_not_make_a_right_fix_partial(self):
        def implement(ws, n):
            r = self.fix(ws, n)
            p = ws / "tests/test_repro.py"
            p.write_text(p.read_text() + "\n    def test_more(self):\n        self.assertEqual(greet(' b'), 'hello b')\n")
            return r
        self.assertEqual(self.go(implement=implement), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 1)

    def test_a_failure_far_from_the_end_of_the_output_is_found(self):
        noise = REPRO + "\n\nclass Z(unittest.TestCase):\n    def test_z(self):\n        self.fail('x' * 9000)\n"

        def loud(ws, n):
            tf.write(ws, "tests/test_repro.py", noise)
            return answer()

        def implement(ws, n):   # only the diagnosis is judged here
            raise nodes.NodeError("stop")
        self.go("--pause-after", "plan_review", diagnose=loud, implement=implement)
        self.assertEqual(self.llm.calls.count("diagnose"), 1, self.out + self.err)

    def test_a_test_that_does_not_import_is_not_a_reproduction_even_beside_tests_that_pass(self):
        def broken(ws, n):
            if n == 1:
                tf.write(ws, "tests/test_repro.py", REPRO.replace("import greet", "import nothing"))
                return answer(failure_text="cannot import name 'nothing' from 'app'")
            return reproduce(ws, n)
        self.assertEqual(self.go(diagnose=broken), 0, self.out + self.err)
        self.assertIn("did not load or build", [p for n, p in self.llm.prompts if n == "diagnose"][1])

    def test_a_data_file_of_the_test_is_held_byte_for_byte(self):
        def with_data(ws, n):
            reproduce(ws, n)
            (ws / "tests/test_latin.txt").write_bytes(b"caf\xe9\n")
            return answer()
        self.cfg["use_holdouts"] = False
        with mock.patch.object(change, "is_test_path", lambda state, p: p.startswith("tests/")):
            self.assertEqual(self.go("--pause-after", "plan_review", diagnose=with_data), 3, self.out + self.err)
        self.assertEqual((self.cws() / ".factory/repro/tests/test_latin.txt.txt").read_bytes(), b"caf\xe9\n")

    def test_the_flag_is_refused_where_it_would_do_nothing(self):
        for argv in (("change", "--bug", "--queue", str(self.root)), ("change", "--bug", "--revise", "factory/x", "more"), ("change", "--bug", "--refresh", "factory/x")):
            self.assertIn("--bug", str(self.main(*argv)), argv)


@unittest.skipUnless(importlib.util.find_spec("pytest"), "pytest is not installed")
class LeftOutByAConfiguration(BugBase):
    """The held test is in the project, unchanged, and the project's own configuration keeps it from running."""
    PYTEST = "python3 -m pytest -q -p no:cacheprovider tests 2>&1"

    def test_ignored_in_the_configuration(self):
        self.bent({"pytest.ini": "[pytest]\naddopts = --ignore=tests/test_repro.py\n"}, cmd=self.PYTEST)

    def test_read_and_then_deselected(self):
        self.bent({"pytest.ini": "[pytest]\naddopts = --deselect=tests/test_repro.py\n"}, cmd=self.PYTEST)

    def test_ignored_by_a_hook_file_at_the_root(self):
        self.bent({"conftest.py": "collect_ignore = ['tests/test_repro.py']\n"}, cmd=self.PYTEST)


SKIPS_THE_BUG = "import unittest\n\n\ndef greet(name):\n    if name != name.strip():\n        raise unittest.SkipTest('padded')\n    return f'hello {name}'\n"
ONE_MORE = "import unittest\n\n\nclass M(unittest.TestCase):\n    def test_more(self):\n        self.assertTrue(True)\n"
CONTROL = "\n    def test_a_plain_name(self):\n        self.assertEqual(greet('a'), 'hello a')\n"
ELSEWHERE = "\n    def test_elsewhere(self):\n        self.skipTest('other platform')\n"


class SkippedReproduction(BugBase):
    """The held test is read and the fixed code is never tried by it: the app skips it. That is no proof."""
    cmd = None

    def holding(self, extra: str):
        def diagnose(ws, n):
            tf.write(ws, "tests/test_repro.py", REPRO + extra)
            return answer()
        return diagnose

    def skipping(self, extra: str = ""):
        self.cfg["max_attempts_per_issue"] = 2

        def implement(ws, n):
            if n > 1:
                return self.fix(ws, n)
            tf.write(ws, "tests/test_repro.py", (ws / HELD).read_text())
            tf.write(ws, "app.py", SKIPS_THE_BUG)
            tf.write(ws, "tests/test_more.py", ONE_MORE)
            return {"done": True, "summary": "fixed"}
        self.go(diagnose=self.holding(extra), implement=implement, **({"survey": tc.surveyor(self.cmd)} if self.cmd else {}))
        told = [p for n, p in self.llm.prompts if n == "implement"]
        self.assertGreater(len(told), 1, "the first attempt was accepted with the bug still there\n" + self.out)
        self.assertIn(change.BUG_UNPROVED, told[1], self.out)
        self.assertEqual(self.state()["outcome"], "complete", self.state().get("partial_reasons"))

    def honest(self):
        """The held file skips a test of its own, and the fix brings a skipped test too: that is how the project is."""

        def implement(ws, n):
            tf.write(ws, "tests/test_later.py", ONE_MORE.replace("self.assertTrue(True)", "self.skipTest('later')") + CONTROL.replace("greet('a'), 'hello a'", "1, 1"))
            return self.fix(ws, n)
        self.assertEqual(self.go(diagnose=self.holding(ELSEWHERE), implement=implement, **({"survey": tc.surveyor(self.cmd)} if self.cmd else {})), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("implement"), 1, self.out)
        self.assertEqual((self.state()["outcome"], self.state()["change"]["repro_passes"]), ("complete", True))

    def test_a_reproduction_the_app_skips_proves_nothing(self):
        self.skipping()

    def test_a_right_fix_of_a_reproduction_with_a_skip_of_its_own_is_accepted(self):
        self.honest()


@unittest.skipUnless(importlib.util.find_spec("pytest"), "pytest is not installed")
class SkippedReproductionUnderPytest(SkippedReproduction):
    cmd = "python3 -m pytest -q -p no:cacheprovider tests 2>&1"

    def test_a_skipped_case_beside_one_that_raises_the_count_proves_nothing(self):
        self.skipping(CONTROL)

    def test_a_subtest_that_skips_beside_one_that_passes_proves_nothing(self):
        self.skipping("\n    def test_in_parts(self):\n        with self.subTest('plain'):\n            self.assertEqual(greet('a'), 'hello a')\n"
                      "        with self.subTest('padded'):\n            self.assertEqual(greet(' a '), 'hello a')\n")


WHOLE_CLASS = ("\n\nclass Win(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('needs Windows')\n\n"
               "    def test_win(self):\n        self.assertEqual(greet(' a '), 'hello a')\n")
SUBTESTS = "\n    def test_locales(self):\n        for loc in ('xx', 'yy'):\n            with self.subTest(loc):\n                self.skipTest('no such locale')\n"


class HonestSkips(BugBase):
    """A right fix in a project with skips, which a review of the rule above found refused: each is accepted at its first attempt."""

    def fixes(self, held=REPRO, cmd=None, brings=None, has=None):
        for path, text in (has or {}).items():
            tf.write(self.target, path, text)
        if has:
            tc.sh(self.target, "add", "-A")
            tc.sh(self.target, "commit", "-qm", "the project's own")
            self.before = self.snapshot(self.target)

        def diagnose(ws, n):
            tf.write(ws, "tests/test_repro.py", held)
            return answer()

        def implement(ws, n):
            for path, text in (brings or {}).items():
                tf.write(ws, path, text)
            return self.fix(ws, n)
        code = self.go(diagnose=diagnose, implement=implement, **({"survey": tc.surveyor(cmd)} if cmd else {}))
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual((self.state()["outcome"], self.state()["change"]["repro_passes"], self.llm.calls.count("implement")), ("complete", True, 1), self.state().get("partial_reasons"))

    def test_a_held_file_with_a_class_skipped_as_a_whole(self):
        self.fixes(REPRO + WHOLE_CLASS)

    def test_a_held_file_with_skipped_subtests(self):
        self.fixes(REPRO + SUBTESTS)

    def test_a_fix_that_brings_skipped_classes(self):
        self.fixes(brings={"tests/test_win.py": "import unittest\n" + WHOLE_CLASS.replace("greet(' a '), 'hello a'", "1, 1") + "\n\nclass More(Win):\n    pass\n"})

    def test_a_project_that_skips_more_classes_than_it_has_tests(self):
        self.fixes(has={"tests/test_db.py": "import unittest\n" + WHOLE_CLASS.replace("greet(' a '), 'hello a'", "1, 1") + "".join(f"\n\nclass W{i}(Win):\n    pass\n" for i in range(4))})

    def test_a_command_that_ends_at_the_first_failure(self):
        self.fixes(REPRO + "\n    def test_z_windows(self):\n        self.skipTest('needs Windows')\n", cmd="python3 -m unittest discover -f -s tests 2>&1")

    def test_a_held_file_run_by_a_second_runner_that_counts_nothing(self):
        held = "import pathlib\nimport sys\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\nfrom app import greet\n\nif greet(' a ') != 'hello a':\n    raise SystemExit(f\"AssertionError: {greet(' a ')!r} != 'hello a'\")\n"
        script = "import glob, subprocess, sys\nfor f in sorted(glob.glob('tests/test_r*.py')):\n    if subprocess.run([sys.executable, f]).returncode:\n        sys.exit(1)\n"
        self.fixes(held, "python3 -m unittest tests.test_app 2>&1 && python3 tools/scripts.py 2>&1", has={"tools/scripts.py": script})


class NotProvable(BugBase):
    """The bug is reproduced and the factory cannot prove it: the run goes on, and is never `complete`."""

    def setUp(self):
        super().setUp()
        self.cfg["max_node_retries"] = 0

    def fix_only(self, ws, n):
        tf.write(ws, "app.py", FIXED)
        tf.add_test(ws, "strips")
        return {"done": True, "summary": "strips"}

    def assertUnproven(self, code):
        self.assertEqual(code, 2, self.out + self.err)
        state = self.state()
        self.assertEqual((state["outcome"], state["change"]["repro"]), ("partial", []))
        self.assertIn("not proven by a test that failed before it", "; ".join(state["partial_reasons"]))
        self.assertEqual(sh_status(self.cws()), "")

    def test_a_test_that_the_command_never_reads(self):
        self.assertUnproven(self.go(diagnose=unread, implement=self.fix_only))
        self.assertIn("does not read", self.state()["change"]["unproven"])
        self.assertIn("No test could show the bug", tc.sh(self.cws(), "show", f"{self.state()['change']['diagnosis_commit']}:{change.DIAGNOSIS_DOC}"))
        self.assertIn("the bug is not proven by a test", self.out)

    def test_a_test_that_is_not_loaded(self):
        def missing(ws, n):
            tf.write(ws, "tests/test_repro.py", REPRO.replace("import greet", "import nothing"))
            return answer(failure_text="cannot import name 'nothing' from 'app'")
        self.assertUnproven(self.go(diagnose=missing, implement=self.fix_only))
        self.assertIn("not loaded", self.state()["change"]["unproven"])

    def test_not_before_the_last_allowed_try(self):
        self.cfg["max_node_retries"] = 1
        self.assertUnproven(self.go(diagnose=unread, implement=self.fix_only))
        self.assertEqual(self.llm.calls.count("diagnose"), 2)

    def test_a_test_that_is_read_and_passes_has_not_shown_the_bug(self):
        def passes(ws, n):
            tf.write(ws, "tests/test_repro.py", REPRO.replace("' a '", "'a'"))
            return answer()
        self.assertEqual(self.go(diagnose=passes), 1, self.out + self.err)
        self.assertNotIn("prd", self.llm.calls)

    def test_a_session_that_cannot_reproduce_still_stops(self):
        self.cfg["max_node_retries"] = 1
        cannot = lambda ws, n: answer(reproduced=False, tests=[], failure_text="", cause="saw no spaces")   # noqa: E731
        self.assertEqual(self.go(diagnose=cannot), 1)
        self.assertNotIn("prd", self.llm.calls)

    def test_a_gate_that_is_red_for_another_reason_stops(self):
        def missing(ws, n):
            tf.write(ws, "tests/test_repro.py", REPRO.replace("import greet", "import nothing"))
            return answer(failure_text="cannot import name 'nothing' from 'app'")
        real = nodes._gate
        with mock.patch.object(change.nodes, "_gate", lambda *a, **k: change.nodes.dataclasses.replace(real(*a, **k), ok=False, reason="red of itself")
                               if len(a) > 2 and a[2] and k.get("mutation") is False and a[1].get("committed_test_count") == 0 else real(*a, **k)):
            self.assertEqual(self.go(diagnose=missing), 1, self.out + self.err)
        self.assertNotIn("prd", self.llm.calls)


    def test_what_was_removed_is_named_and_such_a_try_is_never_taken_as_unprovable(self):
        self.cfg["max_node_retries"] = 1

        def helper(ws, n):
            tf.write(ws, "repro_helper.py", "PADDED = ' a '\n")
            tf.write(ws, "tests/test_repro.py", REPRO.replace("from app import greet", "from app import greet\nfrom repro_helper import PADDED").replace("greet(' a ')", "greet(PADDED)"))
            return answer()
        self.assertEqual(self.go(diagnose=helper), 1, self.out + self.err)
        self.assertNotIn("prd", self.llm.calls)
        self.assertIn("may not add them: repro_helper.py", [p for n, p in self.llm.prompts if n == "diagnose"][1])

    def revise(self):
        def third(ws, n):
            tf.write(ws, "app.py", (ws / "app.py").read_text() + "\n\ndef third(name):\n    return name\n")
            tf.add_test(ws, "third")
            return {"done": True, "summary": "adds third"}
        ship = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": [], "criteria_confirmed": [{"id": "US-2.1", "evidence": "app.py:1"}]}   # noqa: E731
        script = self.script(prd=tc.prd_writer(tc.change_prd(first=2, criteria=1)), implement=third, review=ship)
        self.main("change", "add a third function", str(self.target), "--revise", "farewell", "--slug", "rev1", script=script)
        state = self.state("rev1")
        self.assertEqual(state["outcome"], "partial", self.out + self.err)
        self.assertIn("no passing test proves (run farewell)", "; ".join(state["partial_reasons"]))

    def test_a_revision_of_an_unproven_run_does_not_end_complete(self):
        self.cfg["use_holdouts"] = False
        self.assertUnproven(self.go(diagnose=unread, implement=self.fix_only))
        self.revise()

    def test_a_revision_of_a_run_whose_held_test_never_passed_does_not_end_complete(self):
        self.cfg["use_holdouts"] = False

        self.go()
        self.assertTrue(self.state()["change"]["repro_passes"], self.out + self.err)
        path = sandbox.run_dir(self.cfg, self.cws()) / "state.json"
        state = json.loads(path.read_text())
        state["change"]["repro_passes"] = False   # as ship leaves a run whose delivered tree fails the held test
        path.write_text(json.dumps(state))
        self.revise()


class NoAttemptPasses(BugBase):
    def test_the_reason_says_that_the_fix_or_the_test_may_be_wrong(self):
        self.cfg["use_holdouts"] = False

        def wrong(ws, n):
            tf.write(ws, "tests/test_repro.py", (ws / HELD).read_text())
            tf.add_test(ws, "other")
            return {"done": True, "summary": "fixed"}
        self.go(implement=wrong)
        reasons = "; ".join(self.state()["partial_reasons"])
        self.assertIn("no attempt made the reproduction test pass: either the fix or the test may be wrong", reasons)
        self.assertNotIn(change.BUG_UNPROVED, reasons)

    def test_what_a_session_of_the_diagnosis_leaves_behind_is_removed(self):
        def leaves(ws, n):
            tf.write(ws, ".coverage", "x\n")
            return reproduce(ws, n)
        self.assertEqual(self.go(diagnose=leaves), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("diagnose"), 1)


def sh_status(ws) -> str:
    return tc.sh(ws, "status", "--porcelain")


class RedBaselineBug(BugBase):
    failing = True

    def test_the_failing_suite_is_the_reproduction(self):
        prd = "Kind: fix\nChanges: none\n\n# PRD\n\n- US-1.1: the project's test command exits 0 with at least 2 tests\n"
        def find(ws, n):
            return answer(tests=[], failure_text="", cause="tests/test_app.py:14 expects 1 to be 2")
        self.assertEqual(self.go("--red-baseline", "--pause-after", "plan_review", diagnose=find, prd=tc.prd_writer(prd)), 3, self.out + self.err)
        state = self.state()
        self.assertEqual(state["change"]["repro"], [])
        self.assertIn(change.DIAGNOSIS_DOC, self.tracked())
        self.assertIn("they are the reproduction", dict(self.llm.prompts)["diagnose"])


class ResumeAfterAKill(BugBase):
    def test_a_diagnosis_that_was_committed_and_not_recorded_is_taken_up(self):
        self.assertEqual(self.go("--pause-after", "plan_review"), 3, self.out + self.err)
        state = self.state()
        ch = state["change"]
        for k in ("diagnosis_commit", "repro"):
            ch.pop(k)
        tc.sh(self.cws(), "reset", "-q", "--hard", self.state()["change"]["diagnosis_commit"])   # as the kill left it
        self.assertEqual(change._made_diagnosis(self.cws(), ch), ["tests/test_repro.py"])
        self.assertEqual(change._diagnosed(state, self.cws(), ["tests/test_repro.py"]), "prd")


class ReachedATest(unittest.TestCase):
    def red(self, tail: str, **kw) -> gate.GateResult:
        return gate.GateResult(False, 0, "red", tail, command_failed=True, **kw)

    def test_a_runner_that_prints_no_count_when_a_test_fails_still_counts_as_a_failing_test(self):
        for tail in ("--- FAIL: TestSort (0.00s)\n    sort_test.go:9: got 1.10, want 1.9\nFAIL\tshop 0.1s", "[ERROR] SortTest.sorts:12 expected: <1.9> but was: <1.10>",
                     "test sort::versions ... FAILED\nassertion `left == right` failed"):
            self.assertTrue(change._reached_a_test(self.red(tail)), tail)

    def test_a_part_that_did_not_build_is_seen_beside_tests_that_passed(self):
        out = "ok  \tshop/a 0.1s\n# shop/b\nb/x_test.go:3:2: undefined: Sort\nFAIL\tshop/b [build failed]\n"
        self.assertTrue(change._broke_loading({"idea": "sorts wrongly"}, out, "undefined: Sort"))
        self.assertFalse(change._broke_loading({"idea": "sorts wrongly"}, "ok  \tshop/a 0.1s\n x_test.go:9: got 1.10, want 1.9\nFAIL\tshop/b 0.1s\n", "got 1.10, want 1.9"))
        said = "E   ModuleNotFoundError: No module named 'tomli'"
        self.assertFalse(change._broke_loading({"idea": "the program ends with ModuleNotFoundError on 3.10"}, said, "No module named 'tomli'"))

    def test_a_build_that_broke_before_any_test_proves_nothing(self):
        for tail in ("FAIL\tshop [build failed]", "[ERROR] COMPILATION ERROR :", "error[E0425]: cannot find function", "ModuleNotFoundError: No module named 'x'"):
            self.assertFalse(change._reached_a_test(self.red(tail)), tail)
        self.assertFalse(change._reached_a_test(self.red("boom", setup_failed=True)))
        self.assertFalse(change._reached_a_test(gate.GateResult(False, 0, "skip markers", "x")))   # the command never ran


class Registered(unittest.TestCase):
    def test_the_prompt_is_there_and_names_what_it_is_given(self):
        text = (Path(nodes.__file__).resolve().parent.parent / "prompts" / "diagnose.md").read_text()
        self.assertIn("$test_paths", text)
        self.assertIn("$run_note", text)


if __name__ == "__main__":
    unittest.main()
