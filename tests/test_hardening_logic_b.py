"""Logic fixes from an outside review (batch b): `support_prd`, the configuration of the reading of the PRD, the edges of `budget_stop`, the variants' keys.

`test_factory` and `test_holdout_support` are imported as modules, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import copy
import inspect
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_factory as tf
import test_holdout_support as hsup
from factory import arbitration as arb
from factory import cli, issuefiles, nodes, variants

ROOT = Path(__file__).resolve().parent.parent


class SupportPrdIds(unittest.TestCase):
    """Item 1: `support_prd` keeps the lines of the criteria the checks are for, by whole id, and a check's id with a suffix is its criterion's."""
    LIMIT = 1000

    def prd(self) -> str:
        pad = lambda a, b: [f"filler line {i} " + "x" * 80 for i in range(a, b)]   # noqa: E731   # about a tenth of the limit each
        return "\n".join([*pad(0, 40), "US-1.1 the first criterion", *pad(40, 60), "US-1.10 the tenth criterion", *pad(60, 80), "US-1.2 the second criterion",
                          *pad(80, 100)])

    def test_the_prd_is_long_enough_to_be_cut(self):
        self.assertGreater(len(self.prd()), self.LIMIT)

    def test_an_id_keeps_its_own_line_and_not_the_line_of_an_id_it_is_the_start_of(self):
        out = arb.support_prd(self.prd(), ["US-1.1"], self.LIMIT)
        self.assertIn("US-1.1 the first criterion", out)
        self.assertNotIn("US-1.10 the tenth", out)
        self.assertNotIn("US-1.2 the second", out)

    def test_a_checks_id_with_a_suffix_keeps_the_line_of_its_criterion(self):
        for sid in ("US-1.2-empty", "US-1.2a", "US-1.2"):
            with self.subTest(sid=sid):
                out = arb.support_prd(self.prd(), [sid], self.LIMIT)
                self.assertIn("US-1.2 the second criterion", out)
                self.assertNotIn("US-1.10 the tenth", out)

    def test_the_tenth_criterion_is_kept_for_its_own_id_only(self):
        out = arb.support_prd(self.prd(), ["US-1.10-x"], self.LIMIT)
        self.assertIn("US-1.10 the tenth", out)
        self.assertNotIn("US-1.1 the first", out)

    def test_a_prd_under_the_limit_is_returned_whole(self):
        prd = self.prd()
        self.assertEqual(arb.support_prd(prd, ["US-1.1"], len(prd) + 1), prd)


def mock_ctx(**cfg) -> mock.Mock:
    return mock.Mock(cfg={"total_budget_usd": 10.0, "models": {"default": "m", "ship": "s", "issue_prune": "p"}, "node_budget_usd": {"default": 3.0},
                          "timeouts_s": {"default": 100}, "effort": {"default": None}, **cfg})


class SupportNodeConfiguration(unittest.TestCase):
    """Item 2: the keys of the reading of the PRD are written once by `load_config`, never by a node at run time."""
    NODE = "holdout_support"

    def toml_without(self, extra: str = "") -> Path:
        text = "\n".join(ln for ln in (ROOT / "config.toml").read_text().splitlines() if not re.match(r"holdout_support = (\"|\d)", ln))
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        p = d / "config.toml"
        p.write_text(text + extra)
        return p

    def settings(self, cfg: dict) -> tuple:
        return (cfg["models"][self.NODE], cfg["node_budget_usd"][self.NODE], cfg["timeouts_s"][self.NODE], cfg["effort"][self.NODE])

    def test_load_config_carries_the_node_for_the_default_and_the_cheap_profile(self):
        base = cli.load_config()
        self.assertEqual(self.settings(base), ("claude-haiku-5-5", 0.5, 300, "low"))
        cheap = cli.load_config("cheap")
        self.assertEqual(self.settings(cheap), (cheap["models"]["default"], 0.5, 300, cheap["effort"]["default"]))   # model_all and effort_all reach it

    def test_a_file_that_lacks_the_keys_gets_what_the_node_used_to_fill_in(self):
        cfg = cli.load_config(path=self.toml_without())
        self.assertEqual(self.settings(cfg), (cfg["models"]["issue_prune"], 0.5, 300, "low"))

    def test_a_model_the_operator_set_is_kept(self):
        text = self.toml_without().read_text().replace("[models]\n", f'[models]\n{self.NODE} = "claude-sonnet-5-5"\n', 1)
        p = self.toml_without()
        p.write_text(text)
        self.assertEqual(cli.load_config(path=p)["models"][self.NODE], "claude-sonnet-5-5")
        self.assertEqual(arb.support_settings({"models": {"default": "m", self.NODE: "x"}})["model"], "x")

    def test_support_settings_is_a_pure_read_with_the_old_fallbacks(self):
        cfg = {"models": {"default": "m", "ship": "s"}}
        before = copy.deepcopy(cfg)
        self.assertEqual(arb.support_settings(cfg), {"model": "s", "budget": 0.5, "timeout": 300, "effort": "low"})
        self.assertEqual(arb.support_settings({"models": {"default": "m"}})["model"], "m")
        self.assertEqual(cfg, before)

    def test_the_estimates_leave_the_configuration_as_it_was_and_price_the_node_at_its_own_cap(self):
        ctx = mock_ctx(holdout_support=True)
        before = copy.deepcopy(ctx.cfg)
        with_it = nodes.work_estimate(ctx, {}, arbitrations=1)
        self.assertEqual(ctx.cfg, before)
        ctx.cfg["holdout_support"] = False
        self.assertAlmostEqual(with_it - nodes.work_estimate(ctx, {}, arbitrations=1), 0.5)

    def test_a_node_that_is_in_the_configuration_is_priced_at_its_own_cap(self):
        ctx = mock_ctx()
        ctx.cfg["node_budget_usd"][self.NODE] = 0.25
        self.assertEqual(nodes.node_cap(ctx, self.NODE), 0.25)


class SupportSessionDoesNotWriteTheConfiguration(hsup.Reader, tf.Base):
    """Item 2, a run: with a configuration built without `load_config`, `support_judged` runs the session on the node's values and leaves `ctx.cfg` as it was."""
    build = hsup.td.Arbitration.build
    store = hsup.td.Arbitration.store
    stored = hsup.td.Arbitration.stored
    report = hsup.td.Arbitration.report
    events = hsup.td.Arbitration.events
    implement_first = hsup.td.Arbitration.implement
    run_it = hsup.td.SharedCause.run_it
    RUN_ASK = hsup.td.Arbitration.RUN_ASK

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.support = None

    def implement(self, ws, n):
        return self.implement_first(ws, n)

    def test_the_session_gets_the_fallback_values_and_the_tables_are_not_written(self):
        for table in ("models", "node_budget_usd", "timeouts_s", "effort"):
            self.cfg[table].pop("holdout_support", None)
        seen = []
        real = nodes._call

        def spy(ctx, state, node, *a, **kw):
            if node == "holdout_support":
                seen.append((kw.get("pick"), kw.get("budget_cap"), kw.get("timeout_s"), kw.get("effort"), copy.deepcopy(ctx.cfg)))
            return real(ctx, state, node, *a, **kw)

        with mock.patch.object(nodes, "_call", spy):
            self.run_it(rounds=1)
        self.assertEqual(len(seen), 1)
        pick, cap, timeout, effort, cfg_then = seen[0]
        self.assertEqual((pick, cap, timeout, effort), (self.cfg["models"]["issue_prune"], 0.5, 300, "low"))
        self.assertEqual(self.llm.models["holdout_support"], self.cfg["models"]["issue_prune"])
        self.assertEqual(self.llm.efforts["holdout_support"], "low")
        for table in ("models", "node_budget_usd", "timeouts_s", "effort"):
            self.assertNotIn("holdout_support", cfg_then[table])
            self.assertNotIn("holdout_support", self.cfg[table])


FRONT = "---\nid: 001\ntitle: {title}\nstatus: open\n{source}\n---\n\n{body}\n"


def issue(title: str = "A thing", source: str = "source: review round 1 (major)", body: str = "text") -> str:
    return FRONT.format(title=title, source=source, body=body)


class FiledByReview(unittest.TestCase):
    """Item 3a: one reading of the frontmatter for the estimate of an attempt and the count of the review."""

    def test_the_source_key_is_what_counts(self):
        self.assertTrue(issuefiles.filed_by_review(issue()))
        self.assertTrue(issuefiles.filed_by_review(issue(source="source:   review round 2 (spec conflict)")))   # spacing
        self.assertTrue(issuefiles.filed_by_review(issue(source='source: "review round 3"')))              # quoted
        self.assertFalse(issuefiles.filed_by_review(issue(source="source: plan")))
        self.assertFalse(issuefiles.filed_by_review(issue(source="source: reviewer notes")))

    def test_the_words_in_another_key_or_in_the_body_do_not_count(self):
        self.assertFalse(issuefiles.filed_by_review(issue(title="source: review", source="source: plan")))
        self.assertFalse(issuefiles.filed_by_review(issue(source="notes: source: review round 1")))
        self.assertFalse(issuefiles.filed_by_review(issue(source="source: plan", body="source: review round 1")))
        self.assertFalse(issuefiles.filed_by_review("no frontmatter\nsource: review round 1\n"))

    def test_the_attempt_and_the_count_of_the_review_agree_on_each_text(self):
        ctx = mock_ctx()
        state = {"sessions": [{"node": "implement", "cost_usd": 0.4, "model": "m"}, {"node": "implement", "cost_usd": 0.1, "model": "m"},
                              {"node": "implement", "cost_usd": 0.1, "model": "m"}]}
        texts = {"a.md": issue(), "b.md": issue(title="source: review", source="source: plan"), "c.md": issue(source="source:   review round 2"),
                 "d.md": issue(source="source: plan", body="source: review")}
        fix, planned = nodes.fix_estimate(ctx, state), nodes.session_estimate(ctx, state, "implement")
        self.assertNotEqual(fix, planned)
        with mock.patch.object(nodes, "head_issue_text", lambda c, name: texts[name]):
            by_attempt = {n: nodes.attempt_estimate(ctx, state, n) == fix for n in texts}
            planned_open, fixes_open = nodes.issues_by_kind(ctx, state, [], [], [], list(texts))
        self.assertEqual(by_attempt, {"a.md": True, "b.md": False, "c.md": True, "d.md": False})
        self.assertEqual((planned_open, fixes_open), (2, 2))


class AttemptNeverBelowTheFloor(unittest.TestCase):
    """Item 3b: a run of sessions of cents priced an attempt at cents, and the guard let `implement` start a session with a cap that `call` could not use."""

    def test_the_attempt_is_priced_at_the_floor_of_a_session_at_least(self):
        ctx = mock_ctx()
        state = {"sessions": [{"node": "implement", "cost_usd": 0.02, "model": "m"}] * 3}
        for text in (issue(), issue(source="source: plan")):
            with mock.patch.object(nodes, "head_issue_text", lambda c, name, t=text: t):
                self.assertGreaterEqual(nodes.attempt_estimate(ctx, state, "a.md"), nodes.MIN_LEFT)
        self.assertLess(nodes.fix_estimate(ctx, state), nodes.MIN_LEFT)   # the estimate of the review is the cents: only the guard is floored

    def test_what_the_guard_lets_through_leaves_the_session_a_cap_of_at_least_the_floor(self):
        ctx = mock_ctx()
        state = {"sessions": [{"node": "implement", "cost_usd": 0.02, "model": "m"}, {"node": "review", "cost_usd": 0.02, "model": "m"}]}
        with mock.patch.object(nodes, "head_issue_text", lambda c, name: issue()):
            need = nodes.attempt_estimate(ctx, state, "a.md") + nodes.work_estimate(ctx, state)
        ctx.cfg["total_budget_usd"] = need - 0.001
        self.assertIsNotNone(nodes.budget_short(ctx, state, need))                     # a hair under: the guard stops
        ctx.cfg["total_budget_usd"] = need
        self.assertIsNone(nodes.budget_short(ctx, state, need))                        # exactly enough: the guard passes
        self.assertGreaterEqual(ctx.cfg["total_budget_usd"] - nodes.work_estimate(ctx, state), nodes.MIN_LEFT - 1e-9)   # and the room is the cap `implement` gives


class StopSitesDoNotWalkTheIssues(unittest.TestCase):
    """Item 3c: under "first" a stop prices one issue filed again, so it needs to know only that there is an amendment."""
    FOUND = [("001-a.md", {"verdict": "confirmed"}), ("002-b.md", {"verdict": "confirmed"})]   # records, as `amendable_conflicts` gives them

    def ctx(self, stop: str):
        return mock_ctx(budget_stop=stop, max_prd_amendments=2, total_budget_usd=100.0)

    def run_with(self, stop: str, fn):
        walks = []

        def reopened(ctx, state, olds, names=None):
            walks.append(list(olds))
            return [("003-c.md", "x")]

        with mock.patch.object(nodes, "amendable_conflicts", lambda c, s: list(self.FOUND)), \
                mock.patch.object(nodes, "head_issue_text", lambda c, n: issue()), mock.patch.object(nodes, "dependents_reopened", reopened):
            out = fn(self.ctx(stop))
        return out, walks

    def test_the_count_is_exact_for_the_grouping_and_a_flag_for_the_stops(self):
        exact, walks = self.run_with("first", lambda c: nodes.amend_refiles(c, {}))
        self.assertEqual((exact, len(walks)), (3, 1))                      # two issues and the one behind them
        flag, walks = self.run_with("first", lambda c: nodes.amend_refiles(c, {}, exact=False))
        self.assertEqual((flag, walks), (1, []))
        whole, walks = self.run_with("whole", lambda c: nodes.amend_refiles(c, {}, exact=False))
        self.assertEqual((whole, walks), (2, []))                          # as before: the number of conflicts

    def test_the_estimate_is_the_same_with_the_flag_as_with_the_count(self):
        for stop in ("first", "whole"):
            with self.subTest(stop=stop):
                both, _ = self.run_with(stop, lambda c: (nodes.stop_estimate(c, {}, 1, nodes.amend_refiles(c, {}), 2),
                                                        nodes.stop_estimate(c, {}, 1, nodes.amend_refiles(c, {}, exact=False), 2)))
                self.assertEqual(both[0], both[1])

    def test_amend_stop_does_not_walk_the_issues_under_first(self):
        out, walks = self.run_with("first", lambda c: nodes.amend_stop(c, {}))
        self.assertEqual((out, walks), ("", []))

    def test_the_review_stops_use_the_flag_and_the_grouping_the_count(self):
        src = inspect.getsource(nodes.review)
        self.assertEqual(src.count("amend_refiles(ctx, judged, exact=False)"), 2)
        self.assertEqual(len(re.findall(r"amend_refiles\(ctx, judged\)", src)), 1)   # the grouping, which prices the whole


class VariantBudgetStop(tf.VariantHelpers):
    """Item 3d: a bench variant may set `budget_stop`, to compare the two."""

    def test_both_values_are_accepted_and_reach_the_configuration_of_the_trial(self):
        for value in ("first", "whole"):
            with self.subTest(value=value):
                self.variant(f"b-{value}", f'budget_stop = "{value}"\n')
                v = variants.load(self.cfg, f"b-{value}")
                self.assertEqual(v["overlay"], {"budget_stop": value})
                self.assertEqual(variants.apply(self.cfg, v)["budget_stop"], value)

    def test_other_values_are_refused(self):
        self.idea("alpha")
        for bad in ('"sometimes"', "true", "1"):
            with self.subTest(bad=bad):
                self.refused("b-bad", f"budget_stop = {bad}\n", "budget_stop")

    def test_the_value_is_the_one_load_config_validates(self):
        self.assertIn("budget_stop", variants.KEYS)
        self.assertIn("budget_stop", (ROOT / "docs/bench.md").read_text())


class BugHunterTellsBothCases(unittest.TestCase):
    """Item 4: a review of a build with a stack runs in a set-up export (`exported(..., setup_cmd_of)` in `review`) unless the gate's set-up failed (then it is a
    bare export, and `run_facts` says so): the bug-hunter may not dismiss a missing package in a set-up checkout, and may not report one in the other two."""

    def text(self):
        return " ".join((ROOT / "plugin/agents/bug-hunter.md").read_text().split())

    def test_the_agent_says_what_holds_with_no_stack_with_a_set_up_stack_and_with_a_failed_set_up(self):
        text = self.text()
        self.assertIn("names no `stack`, the checkout has no installed dependencies", text)   # 1: no stack
        self.assertIn("a failure that is only a missing package or tool is not a finding", text)
        self.assertIn("With a `stack` whose set-up ran (your task says the checkout is set up) `run_cmd` works: a missing package or tool there is a finding", text)   # 2
        self.assertIn("If your task says the set-up failed, or says nothing about it, treat the checkout as one with no `stack`", text)   # 3

    def test_the_review_is_told_to_say_so_to_the_subagent_when_the_set_up_failed(self):
        from factory import promptparts
        stack = mock.Mock()
        with mock.patch.object(promptparts, "stage_lines", return_value=["- test: `x`"]):
            failed = " ".join(promptparts.run_facts(stack, "review", set_up=False).split())
            ran = " ".join(promptparts.run_facts(stack, "review", set_up=True).split())
        self.assertIn("tell it that the set-up failed", failed)
        self.assertIn("say that the checkout is set up", ran)


# the inherited tests of the helper classes belong to `test_factory`: not run twice
for _name in [n for n in dir(VariantBudgetStop) if n.startswith("test_") and n not in VariantBudgetStop.__dict__]:
    setattr(VariantBudgetStop, _name, None)


if __name__ == "__main__":
    unittest.main()
