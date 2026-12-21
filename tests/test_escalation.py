"""Model escalation: `[escalation] implement = [a, b, ...]` is the model of the 1st, 2nd, ... attempt at one issue (the last repeating).

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here. Every run goes through the
real graph with the suite's fake sessions; a subclass of `FakeLLM` keeps the model of every implement call."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import test_factory as tf
from factory import models as modelnames, nodes
from factory.cli import load_config
from factory.graph import END, FAILED, reopen
from factory.llm import LLMResult

CHEAP, STRONG, TOP = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
ISSUE1 = "001-thing-1.md"


class Recorder(tf.FakeLLM):
    """Every call as (node, model, issue file asked for): what `FakeLLM.models` keeps is the last model of a node only."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.asked: list[tuple[str, str]] = []
        self.kwargs: list[dict] = []

    def __call__(self, prompt, *, model, **kw):
        self.asked.append((kw["log_path"].stem.split("-", 1)[1], model))
        self.kwargs.append({"model": model, **{k: v for k, v in kw.items() if k != "log_path"}})
        return super().__call__(prompt, model=model, **kw)

    def implement_models(self) -> list[str]:
        return [m for n, m in self.asked if n == "implement"]


def failing(first: int):
    """An implement script whose first `first` calls fail the gate with a failure of their own each (so the run is not stopped as stalled), then goes green."""
    def implement(ws, n):
        if n <= first:
            tf.add_test(ws, "bad", f"self.fail({['alpha', 'beta', 'gamma', 'delta'][(n - 1) % 4]!r})")
        else:
            (ws / "tests/test_bad.py").unlink(missing_ok=True)   # an attempt that failed leaves its file in the tree: the next one is told, and clears it
            tf.add_test(ws, f"feature{n}")
        return {"done": True, "summary": f"did {n}"}
    return implement


class Escalation(tf.Base):
    def go(self, script, state=None, **cfg):
        llm = Recorder(script)
        out = self.run_factory(llm, state=state, **cfg)
        return out[0], llm

    def test_attempt_one_on_the_nodes_model_and_attempt_two_on_the_escalated_one(self):
        state, llm = self.go(tf.happy_script(implement=failing(1)), max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        self.assertEqual(state["node"], END)
        self.assertEqual(llm.implement_models()[:3], [STRONG, TOP, STRONG])   # issue 1 attempt 1 and 2, then issue 2 attempt 1: a new issue starts at the first model
        self.assertEqual({m for n, m in llm.asked if n != "implement"} & {TOP}, {TOP})   # the other nodes are asked as ever
        self.assertEqual(state["escalated_attempts"], {ISSUE1: {"2": TOP}})

    def test_a_further_attempt_repeats_the_last_model(self):
        state, llm = self.go(tf.happy_script(implement=failing(2)), max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        self.assertEqual(llm.implement_models()[:3], [STRONG, TOP, TOP])
        self.assertEqual(state["escalated_attempts"][ISSUE1], {"2": TOP, "3": TOP})

    def test_no_table_or_an_empty_one_makes_the_same_calls_byte_for_byte(self):
        runs = []
        for cfg in ({}, {"escalation": {}}, {"escalation": {"implement": []}}):
            self.setUp()   # a fresh workspace each time
            state, llm = self.go(tf.happy_script(implement=failing(1)), max_attempts_per_issue=3, **cfg)
            keep = ("model", "schema", "tools", "allowed", "timeout", "budget", "effort", "isolation", "fallback", "settings", "path_first")
            runs.append(([{k: v for k, v in c.items() if k in keep} for c in llm.kwargs], [n for n, _ in llm.prompts],   # the prompts carry commit ids and temporary paths: the nodes called, and what each was called with
                         state.get("escalated_attempts")))
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0], runs[2])
        self.assertIsNone(runs[0][2])
        kw = [k for k, n in zip(runs[0][0], runs[0][1], strict=True) if n == "implement"]
        self.assertTrue(kw and all(k["model"] == self.cfg["models"]["implement"] for k in kw))

    def test_the_first_entry_may_be_another_model_than_the_nodes_own(self):
        state, llm = self.go(tf.happy_script(), escalation={"implement": [CHEAP, TOP]})
        self.assertEqual(llm.implement_models(), [CHEAP, CHEAP])
        self.assertEqual(state["escalated_attempts"], {ISSUE1: {"1": CHEAP}, "002-thing-2.md": {"1": CHEAP}})   # not the node's model: shown as escalated

    def test_a_resumed_run_takes_the_step_from_the_issues_attempt_counter(self):
        def implement(ws, n):
            if n == 1:
                return LLMResult(ok=False, error="the session broke", cost_usd=0.01)
            return tf.happy_script()["implement"](ws, n)
        state, llm = self.go(tf.happy_script(implement=implement), max_node_retries=0, escalation={"implement": [STRONG, TOP]})
        self.assertEqual(state["node"], FAILED)
        self.assertEqual(state["issue_attempts"], {ISSUE1: 1})   # a session that failed on its own counts
        reopen(state)
        state, llm2 = self.go(tf.happy_script(), state=state, escalation={"implement": [STRONG, TOP]})
        self.assertEqual(llm2.implement_models()[0], TOP)   # the second attempt at issue 1, on another process's counter
        self.assertEqual(state["issue_attempts"][ISSUE1], 2)

    def test_an_attempt_given_back_after_an_outage_is_run_again_on_the_same_step(self):
        outages = []

        def implement(ws, n):
            if not outages:
                outages.append(n)
                return LLMResult(ok=False, error="connection reset", cost_usd=0.0, infra=True)
            return tf.happy_script()["implement"](ws, n)
        state, llm = self.go(tf.happy_script(implement=implement), escalation={"implement": [STRONG, TOP]}, infra_backoff_s=0, max_infra_retries=2)
        self.assertEqual(state["node"], END)
        self.assertEqual(llm.implement_models()[:2], [STRONG, STRONG])   # the outage was not an attempt: step 1 again
        self.assertNotIn("escalated_attempts", state)

    def test_a_fix_issue_starts_at_the_first_model_again(self):
        # the unit of the rule: a counter is per issue file, and a fix is a new file
        cfg = {"models": {"default": STRONG, "implement": STRONG}, "escalation": {"implement": [STRONG, TOP]}}
        st = {"issue_attempts": {"001-a.md": 2, "010-fix.md": 1}}
        self.assertEqual(nodes.attempt_model(cfg, "implement", st, "001-a.md"), (TOP, True))
        self.assertEqual(nodes.attempt_model(cfg, "implement", st, "010-fix.md"), (STRONG, False))
        self.assertEqual(nodes.attempt_model(cfg, "implement", st, "011-new.md"), (STRONG, False))   # no counter yet: the first
        self.assertEqual(nodes.attempt_model(cfg, "review", st, "001-a.md"), (cfg["models"]["default"], False))
        self.assertEqual(nodes.attempt_model(cfg, "implement", {"issue_attempts": {"x": True}}, "x"), (STRONG, False))

    def test_the_log_line_the_event_and_the_report(self):
        state, llm = self.go(tf.happy_script(implement=failing(1)), max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertRegex(report, rf"Escalated attempts: 1 on 1 issue: {re.escape(ISSUE1)} \(attempt 2 on {TOP}\)")
        lines = nodes.escalation_lines(state)
        self.assertEqual(lines[0], "")
        self.assertEqual(len(lines), 2)
        self.assertEqual(nodes.escalation_lines({}), [])
        self.assertEqual(nodes.escalation_lines({"escalated_attempts": "nope"}), [])
        self.assertNotIn("Escalated attempts", self.report_without(failing(1), {}))

    def report_without(self, implement, esc):
        self.setUp()
        self.go(tf.happy_script(implement=implement), max_attempts_per_issue=3, **esc)
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def test_models_used_lists_the_escalated_model_from_the_sessions_result(self):
        def implement(ws, n):
            out = failing(1)(ws, n)
            return LLMResult(ok=True, structured=out, cost_usd=0.01, models=(self.llm_models[-1],))
        self.llm_models = []

        class Echo(Recorder):
            def __call__(inner, prompt, *, model, **kw):
                self.llm_models.append(model)
                return super().__call__(prompt, model=model, **kw)
        llm = Echo(tf.happy_script(implement=implement))
        self.run_factory(llm, max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        models_line = next(l for l in report.splitlines() if l.startswith("Models used:"))
        self.assertIn(TOP, models_line)

    def test_the_log_line_names_the_escalated_model(self):
        lines = []
        llm = Recorder(tf.happy_script(implement=failing(1)))
        self.cfg.update(max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        ctx = tf.Ctx(ws=self.ws, cfg=self.cfg, llm=llm, prompts=tf.ROOT / "prompts", quiet=True)
        ctx.log = lines.append
        tf.build_graph().run(ctx, {"slug": "app", "idea": "a test app", "cost_usd": 0.0})
        self.assertIn(f"  issue {ISSUE1} — attempt 1/3", lines)
        self.assertIn(f"  issue {ISSUE1} — attempt 2/3 (escalated: {TOP})", lines)


class Config(tf.Base):
    def write(self, text: str, fallback: str = "") -> Path:
        p = Path(self.tmp.name) / "esc.toml"
        base = (tf.ROOT / "config.toml").read_text().replace("\n[fallback_models]\n", "\n[fallback_models]\n" + fallback + "\n", 1)
        p.write_text(base + "\n" + text + "\n")
        return p

    def test_the_shipped_config_has_no_table_and_the_profile_loads(self):
        self.assertNotIn("escalation", load_config())
        cfg = load_config("cheap-escalate")
        self.assertEqual(cfg["escalation"], {"implement": [CHEAP, STRONG]})
        self.assertEqual(set(cfg["models"].values()), {CHEAP})
        self.assertEqual((cfg["total_budget_usd"], cfg["max_attempts_per_issue"]), (4.0, 2))
        self.assertNotIn("escalation", load_config("cheap"))
        medium = load_config("medium-escalate")   # the medium-cheap profile with the same list
        self.assertEqual(medium["escalation"], {"implement": [CHEAP, STRONG]})
        plain = load_config("medium-cheap")
        self.assertEqual({k: medium[k] for k in ("total_budget_usd", "max_issues", "max_attempts_per_issue", "max_review_rounds")},
                         {k: plain[k] for k in ("total_budget_usd", "max_issues", "max_attempts_per_issue", "max_review_rounds")})
        self.assertNotIn("escalation", plain)

    def test_a_list_with_the_review_or_holdout_model_is_refused(self):
        for table in (f'[escalation]\nimplement = ["{STRONG}", "{TOP}"]',   # review and holdout are opus in the shipped models
                      f'[escalation]\nimplement = ["{TOP}"]'):
            with self.assertRaises(SystemExit) as e:
                load_config(path=self.write(table))
            self.assertIn("a judge is not the model it judges", str(e.exception))
            self.assertIn(TOP, str(e.exception))
        with self.assertRaises(SystemExit) as e:   # a judge's fallback is as good as the judge
            load_config(path=self.write(f'[escalation]\nimplement = ["{STRONG}", "{CHEAP}"]', fallback=f'review = ["{CHEAP}"]'))
        self.assertIn("fallback of review", str(e.exception))

    def test_a_list_of_other_models_and_the_nodes_own_one_is_accepted(self):
        cfg = load_config(path=self.write(f'[escalation]\nimplement = ["{STRONG}", "{CHEAP}"]'))
        self.assertEqual(cfg["escalation"]["implement"], [STRONG, CHEAP])
        # `cheap` shares one model between the writer and its judges today: the node's own model stays allowed, another one that a judge has does not
        text = (tf.ROOT / "config.toml").read_text() + f'\n[profiles.cheap.escalation]\nimplement = ["{CHEAP}", "{STRONG}"]\n'
        p = Path(self.tmp.name) / "p.toml"
        p.write_text(text)
        self.assertEqual(load_config("cheap", path=p)["escalation"]["implement"], [CHEAP, STRONG])
        p.write_text(text.replace(f'["{CHEAP}", "{STRONG}"]', f'["{CHEAP}", "{TOP}"]'))
        load_config("cheap", path=p)   # opus is not the cheap profile's review
        p.write_text(text.replace(f'["{CHEAP}", "{STRONG}"]', f'["{CHEAP}", "{CHEAP}"]'))
        load_config("cheap", path=p)

    def test_a_malformed_table_is_refused(self):
        for bad in ('implement = "x"', 'implement = [1]', 'implement = [""]', 'review = ["x"]', f'implement = {json.dumps(["a"] * 9)}'):
            with self.assertRaises(SystemExit, msg=bad):
                load_config(path=self.write("[escalation]\n" + bad))


class Names(tf.Base):
    """The forms a model name takes, in the checks of the configuration and in the budget guard's price."""

    def write(self, text: str, models: str = "") -> Path:
        p = Path(self.tmp.name) / "names.toml"
        base = (tf.ROOT / "config.toml").read_text()
        p.write_text(base + "\n" + text)
        return p

    def test_the_forms_of_a_name_resolve_to_one_model(self):
        for form in ("sonnet", "Sonnet", "claude-sonnet-5-5", "claude-sonnet-5-5-20261001", "claude-sonnet-5-5-latest", "claude-sonnet-5-5[1m]", " sonnet "):
            self.assertEqual(modelnames.resolve(form), STRONG, form)
        self.assertEqual(modelnames.resolve("claude-3-5-haiku-20241022"), "claude-haiku-3-5")
        self.assertEqual(modelnames.resolve("claude-opus-4-1-20250805"), "claude-opus-4-1")
        self.assertEqual([modelnames.weight(m) for m in ("haiku", "sonnet", "claude-opus-5-5-20261001")], [1.0, 3.0, 5.0])
        for bad in ("", "gpt-5", "opusplan", "claude-sonnet", "claude-sonnet-5-5-x", "anthropic.claude-sonnet-5-5-v1:0", None, 5):
            self.assertIsNone(modelnames.resolve(bad), bad)
            self.assertIsNone(modelnames.weight(bad), bad)
        self.assertTrue(modelnames.same("opus", "claude-opus-5-5-20261001"))
        self.assertFalse(modelnames.same("opus", "sonnet"))
        self.assertTrue(modelnames.same("custom-x", "custom-x"))   # a name that is not resolved is itself
        self.assertFalse(modelnames.same("custom-x", "sonnet"))

    def test_an_alias_of_the_judges_model_is_refused_as_the_plain_id_is(self):
        for alias in ("opus", "claude-opus-5-5-20261001", "claude-opus-5-5[1m]"):   # review and holdout are opus in the shipped models
            with self.assertRaises(SystemExit, msg=alias) as e:
                load_config(path=self.write(f'[escalation]\nimplement = ["{STRONG}", "{alias}"]'))
            self.assertIn("a judge is not the model it judges", str(e.exception))

    def test_an_alias_of_a_judges_fallback_is_refused(self):
        p = self.write(f'[escalation]\nimplement = ["{STRONG}", "haiku"]')
        p.write_text(p.read_text().replace("\n[fallback_models]\n", '\n[fallback_models]\nreview = ["claude-haiku-5-5-20261001"]\n', 1))
        with self.assertRaises(SystemExit) as e:
            load_config(path=p)
        self.assertIn("fallback of review", str(e.exception))

    def test_a_fallback_of_a_judge_may_not_be_an_alias_of_the_model_it_judges(self):
        # review judges implement, whose model is sonnet in the shipped config
        for alias in ("sonnet", "claude-sonnet-5-5-20261001"):
            p = self.write("")
            p.write_text(p.read_text().replace("\n[fallback_models]\n", f'\n[fallback_models]\nreview = ["{alias}"]\n', 1))
            with self.assertRaises(SystemExit, msg=alias) as e:
                load_config(path=p)
            self.assertIn("may not fall back", str(e.exception))

    def test_the_models_own_alias_is_allowed_where_a_judge_shares_it(self):
        cfg = load_config("cheap", path=self.write('[profiles.cheap.escalation]\nimplement = ["haiku", "claude-haiku-5-5-20261001"]'))
        self.assertEqual(cfg["escalation"]["implement"], ["haiku", "claude-haiku-5-5-20261001"])

    def test_a_name_that_cannot_be_resolved_is_refused_at_load(self):
        for table in ('[escalation]\nimplement = ["gpt-5"]', '[escalation]\nimplement = ["haiku", "opusplan"]'):
            with self.assertRaises(SystemExit, msg=table) as e:
                load_config(path=self.write(table))
            self.assertIn("can resolve and price", str(e.exception))
        p = self.write("")
        p.write_text(p.read_text().replace("\n[fallback_models]\n", '\n[fallback_models]\nreview = ["sonet"]\n', 1))
        with self.assertRaises(SystemExit) as e:
            load_config(path=p)
        self.assertIn("[fallback_models] review: 'sonet'", str(e.exception))

    def test_an_alias_answered_by_its_full_id_logs_no_warning(self):
        def implement(ws, n):
            tf.add_test(ws, f"feature{n}")
            return LLMResult(ok=True, structured={"done": True, "summary": "x"}, cost_usd=0.01, models=(STRONG,))
        Escalation.go(self, tf.happy_script(implement=implement), escalation={"implement": ["sonnet"]})
        self.assertNotIn("implement: answered by", "\n".join(p.read_text() for p in self.ws.rglob("run.log")))

    def test_a_fallback_list_of_a_node_that_judges_nothing_is_not_resolved(self):
        p = self.write("")
        p.write_text(p.read_text().replace("\n[fallback_models]\n", '\n[fallback_models]\nimplement = ["opusplan"]\n', 1))
        self.assertEqual(load_config(path=p)["fallback_models"]["implement"], ["opusplan"])

    def test_an_alias_runs_through_the_graph_as_the_name_given(self):
        state, llm = Escalation.go(self, tf.happy_script(implement=failing(1)), max_attempts_per_issue=3, escalation={"implement": ["sonnet", "opus"]})
        self.assertEqual(state["node"], END)
        self.assertEqual(llm.implement_models()[:2], ["sonnet", "opus"])   # the CLI is given the name as written
        self.assertEqual(state["escalated_attempts"], {ISSUE1: {"2": "opus"}})   # "sonnet" is the node's own model (claude-sonnet-5-5) under another spelling: no escalation


class Estimate(tf.Base):
    """The budget guard prices a session at the model it would run on."""

    def ctx(self, **cfg):
        return type("C", (), {"cfg": {"models": {"default": STRONG, "implement": CHEAP}, "node_budget_usd": {"default": 100.0},
                                      "escalation": {"implement": [CHEAP, STRONG, TOP]}, **cfg}})()

    def st(self, *rows):
        return {"sessions": [{"node": "implement", "model": m, "cost_usd": c} for m, c in rows]}

    def test_an_escalated_session_does_not_make_a_first_attempt_dear(self):
        ctx, state = self.ctx(), self.st((CHEAP, 0.10), (TOP, 0.50))   # the opus attempt cost five times a haiku one: the same work
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement"), 0.10 * nodes.BUDGET_MARGIN)   # a new issue starts on haiku
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement", TOP), 0.50 * nodes.BUDGET_MARGIN)

    def test_cheap_attempts_alone_do_not_make_an_escalated_one_cheap(self):
        ctx, state = self.ctx(), self.st((CHEAP, 0.10), (CHEAP, 0.08))
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement", STRONG), 0.30 * nodes.BUDGET_MARGIN)
        model, escalated = nodes.attempt_model(ctx.cfg, "implement", {"issue_attempts": {"i": 3}}, "i")
        self.assertEqual((model, escalated), (TOP, True))
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement", model), 0.50 * nodes.BUDGET_MARGIN)

    def test_aliases_and_dated_ids_are_priced_as_the_model_they_name(self):
        ctx, state = self.ctx(), self.st(("haiku", 0.10), ("claude-opus-5-5-20261001", 0.50))
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement", "opus"), 0.50 * nodes.BUDGET_MARGIN)
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "implement"), 0.10 * nodes.BUDGET_MARGIN)

    def test_an_unpriced_model_keeps_the_cost_as_it_is_and_the_cap_still_holds(self):
        ctx = self.ctx()
        self.assertAlmostEqual(nodes.session_estimate(ctx, self.st(("custom", 0.40)), "implement", TOP), 0.40 * nodes.BUDGET_MARGIN)
        self.assertEqual(nodes.session_estimate(ctx, self.st((CHEAP, 1.0)), "implement", TOP), 7.5)   # 1.0 x 5 x 1.5
        ctx.cfg["node_budget_usd"] = {"default": 2.0}
        self.assertEqual(nodes.session_estimate(ctx, self.st((CHEAP, 1.0)), "implement", TOP), 2.0)
        self.assertEqual(nodes.session_estimate(ctx, {}, "implement", TOP), 2.0)

    def test_the_work_estimate_prices_an_issue_at_its_first_attempt_and_a_fix_at_the_median(self):
        ctx, state = self.ctx(), self.st((CHEAP, 0.10), (TOP, 0.50), (CHEAP, 0.20))
        first = nodes.session_estimate(ctx, state, "implement")
        self.assertAlmostEqual(first, 0.20 * nodes.BUDGET_MARGIN)
        self.assertAlmostEqual(nodes.fix_estimate(ctx, state), 0.10 * nodes.BUDGET_MARGIN)   # median of 0.10, 0.10, 0.20 as haiku sessions
        no_table = self.ctx(escalation={})
        self.assertAlmostEqual(nodes.session_estimate(no_table, state, "implement"), 0.20 * nodes.BUDGET_MARGIN)   # base model haiku: a recorded opus session is scaled down to haiku too (the guard prices at the model the next one runs on)

    def test_a_whole_issue_is_reserved_with_its_escalated_retry(self):
        # shipped medium-escalate shape: haiku then sonnet; haiku 0.30 and sonnet 0.90 paid for the one issue
        ctx = self.ctx(escalation={"implement": [CHEAP, STRONG]}, total_budget_usd=10.0, node_budget_usd={"default": 100.0})
        state = {**self.st((CHEAP, 0.30), (STRONG, 0.90)), "cost_usd": 1.2}
        self.assertAlmostEqual(nodes.issue_estimate(ctx, state), 0.90 * nodes.BUDGET_MARGIN)   # not the 0.45 of one more haiku attempt
        short = nodes.work_estimate(ctx, state, issues=1) - nodes.work_estimate(ctx, state)
        self.assertAlmostEqual(short, 0.90 * nodes.BUDGET_MARGIN)
        ctx.cfg["total_budget_usd"] = 1.2 + 0.90 * nodes.BUDGET_MARGIN   # the round the guard must refuse: it cannot pay review as well
        self.assertIsNotNone(nodes.budget_short(ctx, state, nodes.work_estimate(ctx, state, issues=1)))
        no_table = self.ctx(escalation={})
        self.assertAlmostEqual(nodes.issue_estimate(no_table, state), nodes.session_estimate(no_table, state, "implement"))   # no table: as before


if __name__ == "__main__":
    unittest.main()
