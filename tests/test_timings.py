"""Where the time went (`factory/timings.py`): the wall time of a run split by session, gate stage, hidden-scenario run and check, the waits apart,
and the section of the report that adds up. Every run goes through the real graph with the suite's fake sessions and a fake clock (`Ctx.mono`
moves only when a fake session, a fake gate or a fake pause says so), so the sums are exact."""
from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import test_factory as tf
from factory import cli, nodes, timings
from factory.cli import Ctx
from factory.gate import StageRun
from factory.graph import END, FAILED, reopen
from factory.nodes import build_graph
from factory.llm import LLMResult

SESSION_S = {"implement": 40.0, "review": 20.0}   # any other node: DEFAULT_S
DEFAULT_S = 5.0
GATE_S = 15.0
STAGES = (("format", 2.0), ("tests", 10.0))   # of the 15 s a fake gate takes: 3 s are setup and the rest
PAUSE_S = 30


class Clock:
    def __init__(self):
        self.t = 1000.0


class Clocked:
    """A run whose every second is put there by the test: sessions, gates and pauses move `clock`, and nothing else does."""

    def setUp(self):
        super().setUp()
        self.clock = Clock()
        for patch in (mock.patch.object(Ctx, "mono", lambda ctx: self.clock.t),
                      mock.patch.object(Ctx, "sleep", lambda ctx, secs: setattr(self.clock, "t", self.clock.t + secs)),
                      mock.patch.object(nodes, "_gate", self.timed_gate(nodes._gate))):
            patch.start()
            self.addCleanup(patch.stop)

    def timed_gate(self, real):
        def gate(ctx, state, tree=None, mutation=True, clean_of=None):
            g = real(ctx, state, tree, mutation, clean_of)
            self.clock.t += GATE_S
            ran = [StageRun(name, True, secs) for name, secs in STAGES]
            if not g.ok:
                ran[-1] = StageRun("tests", False, STAGES[-1][1])
            return dataclasses.replace(g, stages=ran)
        return gate

    def llm_of(self, script):
        clock = self.clock

        class Slow(tf.FakeLLM):
            def __call__(self, prompt, *, model, **kw):
                clock.t += SESSION_S.get(kw["log_path"].stem.split("-", 1)[1], DEFAULT_S)
                return super().__call__(prompt, model=model, **kw)
        return Slow(script)

    def report(self) -> str:
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()


class Timed(Clocked, tf.Base):
    def run_timed(self, script, **cfg):
        state, _ = self.run_factory(self.llm_of(script), **cfg)
        return state


class Commands(Clocked, tf.PlanGateBase):
    """The commands that write the state of a run outside `Graph.run` (approve, deliver) add no time while no process ran."""
    DAY = 8 * 3600

    def saved(self):
        return json.loads(self.ctx().state_path.read_text())

    def test_approve_with_an_edit_after_a_long_gap_adds_only_the_work_that_followed(self):
        self.llm = self.llm_of(tf.happy_script())
        self.paused_run()
        first = self.saved()["timings"]
        self.assertEqual((first["segments"], first["wall_s"]), (1, 4 * DEFAULT_S))   # research, decide, prd, plan review
        self.clock.t += self.DAY   # the operator reads the PRD
        tf.write(self.ws, "docs/PRD.md", "# edited by hand\n")
        code, _ = self.main("approve", "app")
        self.assertEqual(code, 0)
        t = self.saved()["timings"]
        self.assertEqual(t["segments"], 2)
        worked = sum(v["s"] for v in t["session"].values()) + t["gate"]["all"]["s"]
        self.assertEqual(t["wall_s"], worked)   # everything the clock moved by was a session or a gate
        self.assertLess(t["wall_s"], 3600)
        self.assertNotIn("8 h", self.report())

    def test_deliver_after_a_long_gap_is_a_segment_of_its_own(self):
        self.paused_run()
        state = self.saved()
        state["timings"] = {"wall_s": 100.0, "segments": 1, "seg_base": 0.0, "seg_t0": self.clock.t - 100}   # the earlier process's clock
        self.clock.t += self.DAY

        def redeliver(cfg, ws, st, ref=None):
            self.clock.t += 7.0
            return True, "delivered"
        with mock.patch.object(cli.change, "redeliver", redeliver), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.deliver_command(self.cfg, self.ws, state, None), 0)
        t = self.saved()["timings"]
        self.assertEqual((t["segments"], t["wall_s"]), (2, 107.0))

    def test_a_checkpoint_before_the_process_opened_its_segment_adds_nothing(self):
        state = {"timings": {"wall_s": 50.0, "segments": 1, "seg_base": 0.0, "seg_t0": 0.0}}
        ctx = self.ctx()
        self.clock.t += self.DAY
        ctx.checkpoint(state)
        self.assertEqual(state["timings"]["wall_s"], 50.0)


def failing_first(ws, n):
    """The first attempt at the first issue fails its test, the next ones pass."""
    if n == 1:
        tf.add_test(ws, "bad", "self.fail('alpha')")
    else:
        (ws / "tests/test_bad.py").unlink(missing_ok=True)
        tf.add_test(ws, f"feature{n}")
    return {"done": True, "summary": f"did {n}"}


def rows(text: str) -> dict[tuple[str, str], tuple[int, float]]:
    """{(category, item): (runs, total s)} of the section's table, the item without its note."""
    out = {}
    for m in re.finditer(r"^\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*(\d*)\s*\|\s*(-?[\d.]+)\s*\|", text.split("## Where the time went")[1], flags=re.M):
        out[(m[1], re.sub(r" \(.*", "", m[2]))] = (int(m[3] or 0), float(m[4]))
    return out


class Section(Timed):
    def test_two_issues_and_a_failed_gate_are_counted_by_stage_and_by_node(self):
        state = self.run_timed(tf.happy_script(implement=failing_first), max_attempts_per_issue=3)
        self.assertEqual(state["node"], END)
        t = state["timings"]
        implements = [s for s in state["sessions"] if s["node"] == "implement"]
        self.assertEqual(len(implements), 3)   # issue 1 twice (the first fails), issue 2 once
        self.assertEqual(t["session"]["implement"], {"n": 3, "s": 3 * SESSION_S["implement"]})
        self.assertEqual(t["session"]["review"]["s"], SESSION_S["review"] * t["session"]["review"]["n"])
        gates = t["gate"]["all"]["n"]
        self.assertGreaterEqual(gates, 4)
        self.assertEqual((t["stage"]["format"]["n"], t["stage"]["format"]["s"], t["stage"]["format"]["fail"]), (gates, 2.0 * gates, 0))
        self.assertEqual((t["stage"]["tests"]["n"], t["stage"]["tests"]["fail"]), (gates, 1))   # the red attempt's gate: one red tests stage
        self.assertEqual(t["gate"]["all"]["s"], GATE_S * gates)

    def test_the_rows_add_up_to_the_work_time_and_nothing_is_unaccounted_with_a_fake_clock(self):
        self.run_timed(tf.happy_script(implement=failing_first), max_attempts_per_issue=3)
        text = self.report()
        self.assertIn("## Where the time went", text)
        table = rows(text)
        work = table[("total work time", "")][1]
        measured = sum(s for (cat, item), (n, s) in table.items() if cat not in ("total work time", "orchestrator and unaccounted"))
        self.assertAlmostEqual(measured + table[("orchestrator and unaccounted", "git, staging, prompts, probes")][1], work, delta=0.2)
        self.assertAlmostEqual(table[("orchestrator and unaccounted", "git, staging, prompts, probes")][1], 0.0, delta=0.2)
        self.assertEqual(table[("session", "implement")], (3, 120.0))
        self.assertEqual(table[("gate stage", "tests")][0], table[("gate stage", "format")][0])
        self.assertIn("setup, export, service start and other", {item for _, item in table})
        order = [s for (cat, _), (_, s) in table.items() if cat not in ("total work time", "orchestrator and unaccounted")]
        self.assertEqual(order, sorted(order, reverse=True))
        self.assertRegex(text, r"The largest single item is \S+ [^:]+: [\d.]+ s, [\d.]+% of the work time\.")
        self.assertIn("1 red", text)

    def test_a_pause_for_an_outage_is_a_wait_and_not_work(self):
        outages = []

        def implement(ws, n):
            if not outages:
                outages.append(n)
                return LLMResult(ok=False, error="connection reset", cost_usd=0.0, infra=True)
            return tf.happy_script()["implement"](ws, n)
        began = self.clock.t
        state = self.run_timed(tf.happy_script(implement=implement), infra_backoff_s=PAUSE_S, max_infra_retries=2)
        self.assertEqual(state["node"], END)
        self.assertEqual(state["timings"]["wait"]["outage"], {"n": 1, "s": float(PAUSE_S)})
        self.assertAlmostEqual(state["timings"]["wall_s"], self.clock.t - began, delta=0.01)   # the wall time holds the pause ...
        table = rows(self.report())
        work = table[("total work time", "")][1]
        self.assertAlmostEqual(work, self.clock.t - began - PAUSE_S, delta=0.2)   # ... the work time does not
        self.assertIn("API outage", self.report().replace("outage ", "API outage ", 1))
        self.assertRegex(self.report(), rf"outage {PAUSE_S}\.0 s \(1 waits\)")
        self.assertEqual(table[("session", "implement")][0], 3)   # the session that met the outage was a session, and took its time

    def test_a_resumed_run_adds_its_segments_and_not_the_time_between_them(self):
        ctx = lambda: Ctx(ws=self.ws, cfg=self.cfg, llm=self.llm_of(tf.happy_script()), prompts=tf.ROOT / "prompts", quiet=True)
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0}
        self.cfg["max_node_retries"] = 0
        state = build_graph().run(ctx(), state, max_steps=3)   # the step limit stops it
        self.assertEqual(state["node"], FAILED)
        first = state["timings"]["wall_s"]
        self.assertEqual(first, sum(v["s"] for v in state["timings"]["session"].values()) + state["timings"].get("gate", {}).get("all", {}).get("s", 0))
        self.assertGreater(first, 0)
        self.clock.t += 86400   # a day with no process
        reopen(state)
        state = build_graph().run(ctx(), state)
        self.assertEqual(state["node"], END)
        t = state["timings"]
        self.assertEqual(t["segments"], 2)
        self.assertGreater(t["wall_s"], first)
        self.assertLess(t["wall_s"], 86400)   # the day is not in it
        self.assertEqual(sum(v["s"] for v in t["session"].values()) + t["gate"]["all"]["s"], t["wall_s"])
        self.assertIn("over 2 process segments", self.report())

    def test_an_old_state_with_no_timings_has_no_section_and_a_damaged_one_does_not_break_the_report(self):
        old = {"node": "end", "sessions": [{"node": "implement", "seconds": 3.0}], "node_seconds": {"implement": {"session": 3.0}}}
        self.assertEqual(timings.report_lines(old), [])
        self.assertEqual(timings.report_lines({}), [])
        self.assertEqual(timings.report_lines({"timings": "x"}), [])
        bad = {"timings": {"wall_s": 50.0, "segments": "x", "session": {"implement": {"n": "x", "s": float("inf")}, "review": {"n": 2, "s": 10.0}},
                           "stage": [1], "wait": {"outage": {"n": 1, "s": -5}}, "scenario": {"ship": "x"}}}
        text = "\n".join(timings.report_lines(bad))
        self.assertIn("| session | review | 2 | 10.0 | 5.0 | 20.0% |", text)
        self.assertNotIn("inf", text)

    def test_a_run_without_the_keys_reports_as_before(self):
        state = self.run_timed(tf.happy_script())
        text = self.report()
        self.assertIn("## Run metrics", text)   # what was there stays
        state.pop("timings")
        self.assertEqual(nodes.run_metrics_lines(state)[:1], ["## Run metrics"])
        self.assertEqual(timings.report_lines(state), [])


class Damaged(Timed):
    """A `state.json` edited by hand: the measurement is repaired or skipped, and the run ends as it would without it."""
    BAD = [{"timings": "x"},
           {"timings": {"session": [1], "gate": [], "stage": 5, "check": "x", "scenario": 7, "service": [], "wait": {"outage": 3}, "seen": {}}},
           {"timings": {"session": {"implement": 4}, "gate": {"all": [1]}, "stage": {"tests": "x"}, "seen": {"a": 1}, "errors": "x", "wall_s": "x"}}]

    def test_the_run_ends_as_it_would_without_timings(self):
        plain = self.run_timed(tf.happy_script())
        for bad in self.BAD:
            self.setUp()
            state, _ = self.run_factory(self.llm_of(tf.happy_script()), state={"slug": "app", "idea": "a test app", "cost_usd": 0.0, **bad})
            self.assertEqual((state["node"], state["committed_test_count"], state["tag"]), (END, plain["committed_test_count"], plain["tag"]), bad)
            self.assertIsInstance(state["timings"], dict)
            self.assertIn("## Where the time went", self.report())

    def test_no_public_function_raises_and_a_failed_measurement_is_counted_and_said(self):
        class Boom:
            tree = "t"

            @property
            def stages(self):
                raise RuntimeError("no")
        for bad in self.BAD:
            state = dict(bad)
            timings.add(state, "stage", "tests", 1.0)
            timings.gate_done(state, 1.0, SimpleNamespace(tree="t", stages=[StageRun("tests", True, 1.0)]))
            with timings.waiting(SimpleNamespace(), state, "outage"):
                pass
            timings.served_done(state, SimpleNamespace(ready_s="x", init_s=None, reset_seconds=[], resets="y"))
            timings.tick(SimpleNamespace(timing_open=True), state)
            timings.begin(SimpleNamespace(), state)
            timings.report_lines(state)
        state = {}
        timings.gate_done(state, 1.0, Boom())
        self.assertEqual(state["timings"]["errors"], 1)
        state["timings"]["wall_s"] = 10.0
        self.assertIn("1 measurements failed", "\n".join(timings.report_lines(state)))


class Recording(unittest.TestCase):
    def test_a_stage_run_again_on_the_same_tree_is_a_re_run_and_a_kept_verdict_is_no_run(self):
        state = {}
        g = SimpleNamespace(tree="t" * 40, stages=[StageRun("tests", True, 4.0), StageRun("mutation", True, 90.0, True)])
        timings.gate_done(state, 6.0, g)
        timings.gate_done(state, 6.0, g)
        t = state["timings"]
        self.assertEqual(t["stage"]["tests"], {"n": 2, "s": 8.0, "fail": 0, "re": 1, "re_s": 4.0})
        self.assertEqual(t["stage"]["mutation"], {"n": 0, "s": 0.0, "cached": 2})
        self.assertEqual(t["gate"]["all"], {"n": 2, "s": 12.0})

    def test_the_record_is_bounded(self):
        state = {}
        for i in range(timings.MAX_KEYS + 20):
            timings.add(state, "scenario", f"review-{i}", 1.0)
        self.assertEqual(len(state["timings"]["scenario"]), timings.MAX_KEYS + 1)
        self.assertEqual(state["timings"]["scenario"][timings.OTHER]["n"], 20)
        for i in range(500):
            timings.gate_done(state, 1.0, SimpleNamespace(tree=f"{i:x}"[::-1].ljust(40, "0"), stages=[StageRun("tests", True, 1.0)]))
        self.assertEqual(len(state["timings"]["seen"]), timings.MAX_SEEN)

    def test_a_hidden_scenario_run_is_recorded_under_its_label(self):
        state = {}
        clock = SimpleNamespace(t=0.0)
        ctx = SimpleNamespace(mono=lambda: clock.t, cfg={})

        def fake_run(ctx_, state_, tree, scenarios, plain, setup_from):
            clock.t += 7.0
            return []
        with mock.patch.object(nodes, "_run_scenarios", fake_run):
            nodes.run_scenarios(ctx, state, "tree", [], label="review-2")
            nodes.run_scenarios(ctx, state, "tree", [])
        self.assertEqual(state["timings"]["scenario"], {"review-2": {"n": 1, "s": 7.0}, "other": {"n": 1, "s": 7.0}})
        text = "\n".join(timings.report_lines({"timings": {"wall_s": 20.0, **state["timings"]}}))
        self.assertIn("| hidden scenarios | review-2 | 1 | 7.0 | 7.0 | 35.0% |", text)


if __name__ == "__main__":
    unittest.main()
