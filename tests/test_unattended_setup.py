"""What an unattended run is set up with: the presets of `factory init` as the real configuration reads them, and gates that count, mutate and ask for property tests
without turning red (or green) for a reason of their own."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf
from factory import cli, doctor, gate, gitops, kotlin_mutation, nodes, parallel_issues, stacks


class Presets(unittest.TestCase):
    def load(self, preset: str, **kw) -> dict:
        with tempfile.TemporaryDirectory() as d:
            local = Path(d) / "config.local.toml"
            local.write_text(doctor.generate_local_config(preset=preset, **kw))
            with mock.patch.object(cli, "LOCAL_CONFIG", local):
                return cli.load_config()

    def test_every_preset_is_accepted_and_its_top_level_keys_are_top_level(self):
        for preset in doctor.PRESETS:
            cfg = self.load(preset)
            self.assertEqual((cfg["budget_stop"], cfg["usage_limit_wait_s"], cfg["prevent_sleep"]), ("first", 21600, True), preset)
            for table in (cfg["models"], cfg.get("model_prices", {})):
                self.assertFalse({"budget_stop", "usage_limit_wait_s", "prevent_sleep"} & set(table), preset)

    def test_no_node_of_another_providers_preset_is_left_on_a_claude_model(self):
        for preset in ("deepseek-kimi", "glm-kimi"):
            cfg = self.load(preset)
            self.assertEqual([n for n, m in cfg["models"].items() if "claude" in m], [], preset)
            self.assertEqual(cfg["judge_separation_rule"], "family")
            self.assertEqual({m for m in cfg["models"].values()} - set(cfg["model_prices"]), set(), preset)   # a model without a price is charged its whole budget

    def test_the_claude_preset_keeps_the_models_of_the_configuration(self):
        self.assertEqual(self.load("claude")["models"], cli.load_config(path=cli.ROOT / "config.toml")["models"])


class Counts(unittest.TestCase):
    def test_a_maven_module_is_counted_once(self):
        out = ("[INFO] Running a.FooTest\n[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.05 s -- in a.FooTest\n"
               "[INFO] Running a.BarTest\n[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.01 s -- in a.BarTest\n"
               "[INFO] Results:\n[INFO] \n[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 0\n[INFO] \n[INFO] BUILD SUCCESS\n")
        self.assertEqual(gate.count_tests(out, None), 5)
        self.assertEqual(gate.count_tests(out + out, None), 10)   # two modules, two totals


class ScopedMutants(unittest.TestCase):
    """A change that the tests nearest to it do not notice has survived only when the whole suite does not notice it either."""

    setUp, stack = tf.MutationRun.setUp, tf.MutationRun.stack

    def run_scoped(self, whole: str) -> gate.MutationResult:
        (self.src / "gradle").mkdir()
        (self.src / "gradle" / "gate.sh").write_text(f'case "$*" in *--tests*) exit 0;; esac\n{whole}\n')
        (self.src / "app" / "Calc.kt").write_text("package app\nclass Calc { fun f(x: Int) = x > 0 }\n")
        (self.src / "app" / "CalcTest.kt").write_text("package app\nclass CalcTest { @Test fun t() {} }\n")
        (self.root / "orig.kt").write_text((self.src / "app" / "Calc.kt").read_text())
        stack = self.stack(cmd="sh gradle/gate.sh mutant", language="kotlin", paths="^app/Calc\\.kt$", invalid="^e: ")
        self.assertIn("--tests", kotlin_mutation.scoped_gradle_cmd(stack.mutation.cmd, ["app.CalcTest"]))
        return gate.run_mutation(self.src, stack=stack, sources={"app/Calc.kt": (self.src / "app" / "Calc.kt").read_text()}, added={}, seed="s", timeout=20, floor=60.0)

    def test_the_whole_suite_has_the_last_word(self):
        out = self.run_scoped(f"cmp -s app/Calc.kt {self.root}/orig.kt")
        self.assertGreater(out.counted, 0)
        self.assertEqual(out.noticed, out.counted)

    def test_a_change_no_test_notices_still_survives(self):
        self.assertEqual(self.run_scoped("true").noticed, 0)


class PropertyTests(tf.StackedBase):
    def test_the_implementer_is_told_and_only_its_gate_asks(self):
        ctx, state = self.begin()
        self.cfg["quality"]["require_pbt"] = True
        with mock.patch.object(gate, "check_pbt_gate", return_value=gate.pbt.PbtReport(False, "python", reason="none")) as asked, \
             mock.patch.object(nodes.pbt, "pbt_guidance", return_value="Write one with Hypothesis."):
            state["node"] = "survey"
            self.assertTrue(nodes.gate(ctx, state).ok)   # a scaffold and a project's own baseline are not refused for what nobody was told
            asked.assert_not_called()
            state["node"] = "implement"
            self.assertIn("property-based", nodes.gate(ctx, state).reason)
            self.assertIn("Write one with Hypothesis.", nodes.stack_appendix(ctx, state, "implement"))
            self.cfg["quality"]["require_pbt"] = False
            self.assertNotIn("Hypothesis", nodes.stack_appendix(ctx, state, "implement"))

    def test_the_real_stacks_each_have_a_rule_to_tell(self):
        for name in ("python", "go", "kotlin"):
            self.assertTrue(nodes.pbt.pbt_guidance(stacks.load(cli.ROOT / "stacks", name).name))


class KeysOfOtherProviders(unittest.TestCase):
    CFG = {"harness": "opencode", "models": {"default": "deepseek/deepseek-chat"}, "sandbox": {"mode": "bwrap"}}

    def test_a_missing_key_stops_the_run_at_its_start_and_doctor_says_so(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SystemExit) as e:
                cli.check_login(mock.Mock(cfg=self.CFG), {})
        self.assertIn("DEEPSEEK_API_KEY", str(e.exception))
        with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "x"}, clear=True):
            cli.check_login(mock.Mock(cfg=self.CFG), {})


class NoWorkLeftBehind(unittest.TestCase):
    def test_a_commit_of_the_orchestrator_starts_no_maintenance_that_outlives_it(self):
        with tempfile.TemporaryDirectory() as d:
            ws, trace = Path(d) / "ws", Path(d) / "trace"
            ws.mkdir()
            gitops.git(ws, "init", "-q")
            tf.write(ws, "a.txt", "x\n")
            gitops.git(ws, "add", "a.txt")
            gitops.git(ws, "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-q", "-m", "x", env={"GIT_TRACE": str(trace)})
            self.assertIn("commit", trace.read_text())
            self.assertNotIn("maintenance run", trace.read_text())


class Parallel(unittest.TestCase):
    def test_a_setting_that_does_nothing_is_refused(self):
        self.assertIsNone(parallel_issues.check_config({"max_parallel_issues": 1}))
        self.assertIn("does nothing yet", parallel_issues.check_config({"max_parallel_issues": 2}))


if __name__ == "__main__":
    unittest.main()
