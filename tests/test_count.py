"""How the gate reads the number of passing tests: a regex with no capture group counts its matches, `go test -v` is counted by its own lines, and
a survey that cannot get a count says what the operator can do. `test_change` is imported as a module (its classes are not collected again here)."""
from __future__ import annotations

import unittest
from pathlib import Path

import test_change as tc
from factory import gate

GO_V = """=== RUN   TestA
--- PASS: TestA (0.00s)
=== RUN   TestB
=== RUN   TestB/sub
    --- PASS: TestB/sub (0.00s)
--- PASS: TestB (0.00s)
=== RUN   TestC
--- FAIL: TestC (0.00s)
PASS
ok  \texample.com/x\t0.003s
"""


class CountTests(unittest.TestCase):
    def test_a_regex_without_a_group_counts_each_match(self):
        self.assertEqual(gate.count_tests("ok a\nok b\nnot c\nok d\n", r"^ok "), 3)

    def test_a_regex_with_a_group_still_adds_the_captured_numbers(self):
        self.assertEqual(gate.count_tests("3 ok\n4 ok\n", r"(\d+) ok"), 7)

    def test_a_group_that_captures_what_is_not_a_number_is_an_error_as_before(self):
        with self.assertRaises(ValueError):
            gate.count_tests("abc ok\n", r"(\w+) ok")

    def test_a_regex_that_matches_nothing_falls_through_to_the_builtin_patterns(self):
        self.assertEqual(gate.count_tests("Ran 5 tests in 0.1s\n", r"^zzz"), 5)
        self.assertEqual(gate.count_tests("Ran 5 tests in 0.1s\n", r"^zzz "), 5)

    def test_go_test_v_is_counted_by_its_top_level_pass_lines_and_subtests_are_not(self):
        self.assertEqual(gate.count_tests(GO_V, None), 2)

    def test_the_line_per_test_fallback_comes_after_every_pattern_that_counts_today(self):
        self.assertEqual(gate.count_tests("--- PASS: TestA (0.00s)\nRan 7 tests in 1s\n", None), 7)
        self.assertEqual(gate.count_tests("--- PASS: TestA (0.00s)\n3 passed in 0.1s\n", None), 3)
        self.assertIsNone(gate.count_tests("PASS\nok  pkg 0.1s\n", None))

    def test_a_gate_over_go_v_output_is_green_with_its_count_and_the_exit_status_kept(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            ok = gate.run_gate(Path(t), contract={"test_cmd": "printf -- '--- PASS: TestA (0.00s)\\n--- PASS: TestB (0.00s)\\n'"}, min_count=0, timeout=20)
            self.assertEqual((ok.ok, ok.count), (True, 2), ok.reason)
            red = gate.run_gate(Path(t), contract={"test_cmd": "printf -- '--- PASS: TestA (0.00s)\\n--- FAIL: TestB (0.00s)\\n'; exit 1"}, min_count=0, timeout=20)
            self.assertEqual((red.ok, red.count), (False, 1))
            none = gate.run_gate(Path(t), contract={"test_cmd": "true"}, min_count=0, timeout=20)
            self.assertIn("no group", none.reason)


class NumericRegexWithoutAGroup(unittest.TestCase):
    """A contract written before the line-per-test rule: a regex with no group whose matches are whole numbers (`\\d+(?= passed)`) is summed, as it was."""

    def test_a_no_group_regex_whose_matches_are_numbers_is_summed_as_before(self):
        self.assertEqual(gate.count_tests("3 passed\n4 passed\n", r"\d+(?= passed)"), 7)
        self.assertEqual(gate.count_tests("ran 12 tests, 12 passed\n", r"\d+(?= passed)"), 12)

    def test_a_no_group_regex_whose_matches_are_not_numbers_counts_one_per_match(self):
        self.assertEqual(gate.count_tests("ok a\nok b\nok c\n", r"^ok \w"), 3)
        self.assertEqual(gate.count_tests("ok 1\nok 2\n", r"^ok "), 2)

    def test_a_mix_of_numeric_and_other_matches_counts_the_matches(self):
        self.assertEqual(gate.count_tests("a 1\nb\n", r"(?:\d|b)"), 2)

    def test_a_group_is_summed_as_before_and_the_builtin_patterns_are_unchanged(self):
        self.assertEqual(gate.count_tests("3 ok\n4 ok\n", r"(\d+) ok"), 7)
        self.assertEqual(gate.count_tests("Ran 5 tests in 0.1s\n", None), 5)
        self.assertEqual(gate.count_tests("--- PASS: TestA (0.00s)\n--- PASS: TestB (0.00s)\n", None), 2)
        self.assertIsNone(gate.count_tests("nothing\n", None))


class SurveyPromptAndStop(tc.ChangeBase):
    def test_the_survey_prompt_tells_what_to_do_for_a_runner_with_no_total_and_how_to_list_files(self):
        text = (Path(tc.__file__).resolve().parent.parent / "prompts" / "survey.md").read_text()
        self.assertIn("prints no total", text)
        self.assertIn("^--- PASS: ", text)
        self.assertIn("-v", text)
        self.assertIn("find . ", text)
        self.assertRegex(text, r"(?s)git ls-files.{0,80}denied|denied.{0,80}git ls-files|not allowed.{0,80}git ls-files")

    def test_a_survey_that_never_gets_a_count_stops_naming_test_cmd_as_the_way_out(self):
        self.cfg["max_node_retries"] = 1
        self.assertEqual(self.main("change", "add a farewell", str(self.target), "--slug", "farewell",
                                   script=self.script(survey=tc.surveyor("true"))), 1)
        state = self.state("farewell")
        self.assertIn("--test-cmd", state["failure"])
        self.assertIn("could not find a passing-test count", state["failure"])
        self.assertNotIn("the project's own tests fail", state["failure"])
        self.assertEqual(self.llm.calls, ["survey", "survey"])
        told = [p for n, p in self.llm.prompts if n == "survey"][1]
        self.assertIn("could not find a passing-test count", told)


if __name__ == "__main__":
    unittest.main()
