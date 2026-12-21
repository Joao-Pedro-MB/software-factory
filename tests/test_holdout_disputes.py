"""A hidden scenario that a review disputed is settled by an arbiter: a private session on the scenario writer's side of the wall.

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
The scenarios of these builds read `app.txt`, which the first issue's implementer writes ("hello"); the scaffold has no such file, so
a scenario that expects "hello" fails on the scaffold (it discriminates) and passes on HEAD.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_change_ship as ts
import test_factory as tf
from factory import disputes as dp
from factory import gitops, holdout, holdout as hs, nodes
from factory.graph import END
from factory.llm import LLMResult

MARK = "SECRET-MARKER"
CODE = "BUILD-CODE-MARKER"
GOOD = {"id": "US-1.1", "title": "criterion US-1.1", "cmd": "echo ok", "expect": {"exit_code": 0}}
WRONG = {"id": "US-2.3", "title": "criterion US-2.3", "cmd": f"cat app.txt && echo {MARK} >&2", "expect": {"exit_code": 0, "stdout_contains": ["goodbye"]}}
FIXED = {**WRONG, "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}


PRD_BYE = "# PRD v1\n\nThe program prints goodbye: `cat app.txt` shows it.\n"
PRD_HELLO = "# PRD v1\n\nThe program prints hello: `cat app.txt` shows it.\n"   # the words the corrections of these tests name (`prd_words`) must be in it


def prd_hello(ws, n):
    tf.write(ws, "docs/PRD.md", PRD_HELLO)
    return {"summary": "ok"}


def prd_bye(ws, n):
    tf.write(ws, "docs/PRD.md", PRD_BYE)
    return {"summary": "ok"}


def disputing(*ids: str):
    """A review that ships and disputes each of `ids` with evidence, at every round."""
    def review(ws, n):
        return {"verdict": "ship", "summary": "s", "findings": [],
                "holdout_disputes": [{"id": i, "reason": "the PRD says hello", "evidence": "ran cat app.txt, got hello"} for i in ids]}
    return review


def row(sid="US-2.3", verdict="scenario", scenario=None, **extra) -> dict:
    out = {"id": sid, "verdict": verdict, "reason": f"the PRD says hello, not goodbye {MARK}"}
    if verdict == "scenario":
        out.update(step="expect.stdout_contains", prd_words="prints hello", scenario=copy.deepcopy(FIXED if scenario is None else scenario))
    return {**out, **extra}


def answering(*rows):
    return lambda ws, n: {"verdicts": [copy.deepcopy(r) for r in rows]}


SHARED_TITLE = "do many failing hidden checks share one mistake"


def single_only(arbiter, test):
    """`arbiter` for the single arbitrations only: a shared-cause pass (more than five checks failing, with disputes: the tests of the cap of five) gets no answer."""
    return lambda ws, n: {} if SHARED_TITLE in test.llm.prompts[-1][1] else arbiter(ws, n)


def singles(test) -> int:
    return len([1 for n, p in test.llm.prompts if n == "holdout_arbiter" and SHARED_TITLE not in p])


class Arbitration(tf.Base):
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.seen = {}

    def implement(self, ws, n):
        tf.add_test(ws, f"feature{n}")
        if n == 1:
            tf.write(ws, "app.txt", "hello\n")
            tf.write(ws, "src/app.py", f"# {CODE}\n")
        return {"done": True, "summary": f"did {n}"}

    def arbiter_sees(self, ws, n):
        self.seen = {"src": (ws / "src").exists(), "app": (ws / "app.txt").exists(), "prd": (ws / "docs/PRD.md").exists(),
                     "files": sorted(str(p.relative_to(ws)) for p in ws.rglob("*") if p.is_file() and ".git" not in p.parts)}
        return self.answer(ws, n)

    answer = staticmethod(answering(row()))

    def build(self, review=None, arbiter=None, scenarios=None, rounds=2, prd=prd_hello, **cfg):
        script = tf.happy_script(holdout=tf.writes(scenarios or [GOOD, WRONG]), implement=self.implement,
                                 review=review or disputing("US-2.3"), holdout_arbiter=arbiter or self.arbiter_sees, prd=prd)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=rounds, **cfg)
        return state

    @property
    def store(self) -> Path:
        return hs.store_for(self.cfg, self.ws)

    def stored(self) -> dict:
        return {sc["id"]: sc for sc in json.loads((self.store / "scenarios.json").read_text())["scenarios"]}

    def issues_for(self, sid="us-2-3"):
        return [p for p, _ in tf.list_issues(self.ws) if sid in p.name]

    def report(self) -> str:
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def events(self) -> list[dict]:
        path = self.ctx_.run_dir / "events.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    # ---- a scenario that is wrong is rewritten

    def test_a_scenario_the_arbiter_finds_wrong_is_rewritten_and_the_dispute_is_settled(self):
        state = self.build()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(self.llm.calls.count("review"), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])
        self.assertEqual(state["holdout"]["failing"], [])
        self.assertEqual(state["holdout"]["passed"], 2)
        self.assertEqual(self.issues_for(), [])
        self.assertEqual(state["holdout"]["disputed"], [])

    def test_the_other_scenarios_stay_byte_for_byte_and_the_title_is_the_stored_one(self):
        self.build(arbiter=answering(row(scenario={**FIXED, "title": "something else entirely"})))
        before = json.dumps(hs.validate({"scenarios": [GOOD]}, 5)["scenarios"][0], sort_keys=True)
        stored = self.stored()
        self.assertEqual(json.dumps(stored["US-1.1"], sort_keys=True), before)
        self.assertEqual(stored["US-2.3"]["title"], WRONG["title"])

    def test_the_report_lists_the_settled_check_and_the_event_has_ids_and_counts(self):
        self.build()
        report = self.report()
        self.assertIn("## Hidden checks settled after a dispute", report)
        self.assertIn("- US-2.3: rewritten after the dispute and now passing", report)
        self.assertNotIn("Disputed holdout scenarios", report)
        ev = [e for e in self.events() if e["kind"] == "holdout_arbitrated"]
        self.assertEqual(len(ev), 1, ev)
        self.assertEqual((ev[0]["ids"], ev[0]["settled"], ev[0]["overruled"], ev[0]["unsettled"]), (["US-2.3"], 1, 0, 0))

    def test_a_build_with_no_dispute_has_no_arbitration_and_no_section(self):
        review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []}
        state = self.build(review=review, scenarios=[GOOD, {**WRONG, "expect": {"exit_code": 0}}])
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 0)
        self.assertNotIn("arbitrated", state["holdout"])
        self.assertNotIn("Hidden checks settled", self.report())

    # ---- the wall

    def test_the_arbiter_works_on_the_writers_side_and_nothing_of_it_leaves(self):
        self.build()
        self.assertFalse(self.seen["src"] or self.seen["app"], self.seen["files"])      # never the build's code
        self.assertTrue(self.seen["prd"])
        self.assertEqual(self.llm.persist[self.llm.calls.index("holdout_arbiter")], False)   # a private session: no transcript
        self.assertEqual(sorted(self.llm.tools["holdout_arbiter"]), sorted(nodes.READ))
        arbiter = next(p for n, p in self.llm.prompts if n == "holdout_arbiter")
        self.assertIn(f"echo {MARK}", arbiter)          # the scenario as stored
        self.assertIn("goodbye", arbiter)               # what its failing run printed
        self.assertNotIn(CODE, arbiter)
        for f in self.ws.rglob("*"):
            if ".git" not in f.relative_to(self.ws).parts and f.is_file():
                self.assertNotIn(MARK, f.read_text(errors="replace"), str(f))
        self.assertNotIn(MARK, gitops.git(self.ws, "log", "--all", "-p"))
        for node, prompt in self.llm.prompts:
            if node not in ("holdout_arbiter", "holdout_support"):
                self.assertNotIn(f"echo {MARK}", prompt, node)
                self.assertNotIn("cat app.txt", prompt, node)
        text = self.ctx_.state_path.read_text()
        self.assertNotIn(f"echo {MARK}", text)
        self.assertNotIn("PRD says hello, not goodbye", text)       # the arbiter's reason stays beside the store
        self.assertNotIn("PRD says hello, not goodbye", (self.ctx_.run_dir / "events.jsonl").read_text())
        self.assertNotIn("PRD says hello, not goodbye", (self.ctx_.log_dir / "run.log").read_text())
        self.assertNotIn("PRD says hello, not goodbye", self.report())
        kept = (self.store / "arbitrations.json").read_text()
        self.assertIn("PRD says hello, not goodbye", kept)

    def test_the_session_log_of_the_arbiter_moves_beside_the_store(self):
        self.build()
        (self.ctx_.log_dir / "012-holdout_arbiter.json").write_text(f"prompt with {MARK}")
        (self.ctx_.log_dir / "013-review.json").write_text("review log")
        nodes.keep_private_logs(self.ctx_, self.store, "holdout_arbiter")
        self.assertFalse((self.ctx_.log_dir / "012-holdout_arbiter.json").exists())
        self.assertTrue((self.ctx_.log_dir / "013-review.json").exists())
        self.assertIn(MARK, (self.store / "logs" / "012-holdout_arbiter.json").read_text())

    def test_the_reviewers_reason_is_shown_as_fenced_data(self):
        self.build()
        arbiter = next(p for n, p in self.llm.prompts if n == "holdout_arbiter")
        self.assertIn("the PRD says hello", arbiter)
        self.assertIn("```", arbiter)

    # ---- a scenario that is right goes back

    def test_a_scenario_the_arbiter_finds_right_is_overruled_and_filed_like_one_nobody_disputed(self):
        state = self.build(arbiter=answering(row(verdict="code")), rounds=2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "code", "settled": False}])
        self.assertEqual(len(self.issues_for()), 1)                       # an issue with its id and title only
        self.assertNotIn(MARK, self.issues_for()[0].read_text())
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertEqual(state["holdout"]["disputed"], [])
        self.assertIn("US-2.3: overruled", self.report())

    def test_an_overruled_scenario_that_fails_at_the_last_round_stays_a_failing_check(self):
        state = self.build(arbiter=answering(row(verdict="code")), rounds=1)
        self.assertEqual(self.issues_for(), [])                           # the last round sends no work back
        self.assertIn("US-2.3", [x["id"] for x in state["holdout"]["failing"]])
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("disputed by the reviewer", " ".join(state["partial_reasons"]))   # the arbiter overruled the dispute

    def test_a_scenario_disputed_in_round_one_and_failing_again_is_not_arbitrated_twice(self):
        state = self.build(arbiter=answering(row(verdict="code")), rounds=3)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(self.llm.calls.count("review"), 3)
        self.assertEqual(len(state["holdout"]["arbitrated"]), 1)

    # ---- a rewrite that cannot be trusted keeps the old scenario

    def refused(self, scenario, verdict="scenario", **cfg):
        answer = {**row(), "scenario": scenario}
        state = self.build(arbiter=answering(answer), rounds=1, **cfg)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": verdict, "settled": False}])
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 disputed by the reviewer", " ".join(state["partial_reasons"]))
        self.assertIn("US-2.3: left as it was", self.report())
        return state

    def test_a_rewrite_that_also_passes_on_the_tree_without_the_behaviour_is_refused(self):
        self.refused({**FIXED, "cmd": "echo hello", "expect": {"exit_code": 0, "stdout_contains": ["hello"]}})     # weakened to nothing

    def test_a_rewrite_that_fails_on_head_is_refused(self):
        self.refused({**FIXED, "expect": {"exit_code": 0, "stdout_contains": ["nowhere"]}})

    def test_a_rewrite_that_weakens_the_check_is_refused_with_its_reason_and_the_check_still_fails(self):
        for answer, reason in (({**row(), "scenario": {**FIXED, "expect": {"stdout_contains": ["hello"]}}}, "drops `expect.exit_code`, which its `step` does not name"),
                               ({**row(), "step": "expect.exit_code, expect.stdout_contains", "scenario": {**FIXED, "expect": {"stdout_contains": ["hello"]}}},
                                "asserts less exactly on the exit status"),
                               ({**row(), "step": "cmd", "scenario": {**FIXED, "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}},
                                "takes something out of `expect.stdout_contains`, which its `step` does not name"),
                               ({**row(), "prd_words": "the PRD says hello"}, "is not in docs/PRD.md")):
            with self.subTest(reason=reason):
                self.setUp()
                state = self.build(arbiter=answering(answer), rounds=1)
                self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
                self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
                self.assertIn(reason, dp.read_log(self.store)[0]["refused"])
                self.assertIn("US-2.3", [x["id"] for x in state["holdout"]["failing"]])
                self.assertEqual(state["outcome"], "partial")
                self.assertIn("1 disputed by the reviewer", " ".join(state["partial_reasons"]))
                self.tearDown()

    # ---- one more ask when a correction is refused before it is run (2026-12-19)

    def again_after(self, second: dict):
        """An arbiter whose first answer quotes the PRD in its own words, and whose answer when it is asked again about the refusal is `second`."""
        def arbiter(ws, n):
            prompt = self.llm.prompts[-1][1]
            return {"verdicts": [copy.deepcopy(second if "Your corrected scenarios were refused" in prompt else row(prd_words="the PRD wants hello"))]}
        return arbiter

    def test_a_correction_refused_for_its_paraphrased_quote_is_asked_about_once_more_and_the_corrected_answer_is_taken(self):
        state = self.build(arbiter=self.again_after(row()))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        again = [p for n, p in self.llm.prompts if n == "holdout_arbiter"][1]
        told = again.split("Your corrected scenarios were refused")[1]
        self.assertIn(f"- US-2.3: {dp.CITATION_REFUSAL}", told)
        self.assertIn("the WHOLE of `prd_words` must be one unbroken run copied character for character", told)
        self.assertIn('are not in docs/PRD.md as one unbroken quote: "the PRD wants hello"', told)   # the arbiter's own words, shown back
        self.assertIn("docs/PRD.md:3: The program prints hello", told)                            # a line of the PRD to copy from
        self.assertTrue(dp.read_log(self.store)[0]["reasked"])

    def test_the_ask_again_shows_the_prd_line_of_the_criterion_and_no_value_of_the_check(self):
        prd = "# PRD\n\n- US-1.1: a unrelated line\n- US-1.10: the program prints hello and a newline\n- US-2.3: the program prints hello, a newline after it\n"
        scen = {**WRONG, "cmd": "cat app.txt && echo ZZCMDVALUE >&2", "stdin": "ZZSTDINVALUE\n", "files": {"in.txt": "ZZFILEVALUE"}, "expect": {"exit_code": 0, "stdout_contains": ["ZZEXPECTVALUE"]}}
        def write_prd(ws, n):
            tf.write(ws, "docs/PRD.md", prd)
            return {"summary": "ok"}
        fixed = {**scen, "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}
        def arbiter(ws, n):
            if "Your corrected scenarios were refused" in self.llm.prompts[-1][1]:
                return {"verdicts": [row(prd_words="the program prints hello, a newline after it", scenario=fixed)]}
            return {"verdicts": [row(prd_words="prints its id and a newline", scenario=fixed)]}
        state = self.build(arbiter=arbiter, scenarios=[GOOD, scen], prd=write_prd)
        told = [p for n, p in self.llm.prompts if n == "holdout_arbiter"][1].split("Your corrected scenarios were refused")[1]
        self.assertIn('as one unbroken quote: "prints its id and a newline"', told)
        self.assertIn("docs/PRD.md:5: - US-2.3: the program prints hello, a newline after it", told)
        self.assertIn("US-2.3 is carried by docs/PRD.md:5", told)
        self.assertNotIn("docs/PRD.md:3:", told)                                                    # the line of `US-1.1` is neither its criterion's nor near
        self.assertIn("do not retype it from memory", told)
        for value in ("ZZCMDVALUE", "ZZSTDINVALUE", "ZZFILEVALUE", "ZZEXPECTVALUE", "in.txt"):     # the whole of what the second ask adds: no value of the check
            self.assertNotIn(value, told)
        for kept in (self.llm.prompts, ):   # the help is the arbiter's alone: not in the log, the events, the state
            self.assertTrue(any("is carried by docs/PRD.md" in p for n, p in kept if n == "holdout_arbiter"))
            self.assertFalse(any("is carried by docs/PRD.md" in p for n, p in kept if n != "holdout_arbiter"))
        self.assertNotIn("is carried by docs/PRD.md", json.dumps(state))
        self.assertEqual(state["holdout"]["arbitrated"][0]["settled"], True)                        # the exact quote of the second answer is taken

    def test_a_refusal_of_another_kind_gets_no_prd_lines(self):
        def arbiter(ws, n):
            if "Your corrected scenarios were refused" in self.llm.prompts[-1][1]:
                return {"verdicts": [row()]}
            return {"verdicts": [row(scenario={**FIXED, "id": "US-2.4"})]}
        self.build(arbiter=arbiter)
        told = [p for n, p in self.llm.prompts if n == "holdout_arbiter"][1].split("Your corrected scenarios were refused")[1]
        self.assertIn("- US-2.3: the corrected scenario has another id", told)
        self.assertNotIn("docs/PRD.md:", told)
        self.assertNotIn("one unbroken quote", told)

    def test_a_second_refusal_is_final_and_the_check_still_fails(self):
        state = self.build(arbiter=self.again_after(row(prd_words="the PRD still wants hello")), rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
        self.assertIn("`prd_words`", dp.read_log(self.store)[0]["refused"])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertIn("US-2.3", [x["id"] for x in state["holdout"]["failing"]])
        self.assertEqual(state["outcome"], "partial")

    def test_a_correction_withdrawn_when_asked_again_is_an_overruled_dispute(self):
        state = self.build(arbiter=self.again_after(row(verdict="code")), rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "code", "settled": False}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])

    # ---- one more ask when a RUN refuses a correction (the tree that lacks the behaviour, HEAD)

    RUN_ASK = "Your corrected scenarios were run and refused"

    def after_run(self, first: dict, second):
        """An arbiter whose first answer is `first` and whose answer when asked again about a refusal after a run is `second` (a row, or a function of the ws and n)."""
        def arbiter(ws, n):
            if self.RUN_ASK in self.llm.prompts[-1][1]:
                return second(ws, n) if callable(second) else {"verdicts": [copy.deepcopy(second)]}
            return {"verdicts": [copy.deepcopy(first)]}
        return arbiter

    def run_ask(self) -> str:
        return [p for n, p in self.llm.prompts if n == "holdout_arbiter" and self.RUN_ASK in p][0].split(self.RUN_ASK)[1]

    WEAK = {**FIXED, "cmd": "echo hello"}                                                  # passes on the scaffold: it would check nothing
    CONTROL = {**FIXED, "cmd": "echo hello && cat app.txt >&2", "expect": {"exit_code": 0, "stdout_contains": ["hello"], "stderr_contains": ["hello"]}}   # + a control

    def test_a_correction_that_passes_on_the_tree_without_the_behaviour_is_asked_about_once_more_and_the_strengthened_answer_is_stored(self):
        state = self.build(arbiter=self.after_run(row(scenario=self.WEAK), row(scenario=self.CONTROL)))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(self.stored()["US-2.3"]["cmd"], self.CONTROL["cmd"])
        self.assertEqual(self.stored()["US-2.3"]["expect"], self.CONTROL["expect"])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        told = self.run_ask()
        for words in ("scaffold", "positive control", "`code`", "echo hello", "` && `", "`>&2`", "`$HOLDOUT_TMP`", "`files`, `stdin`"):
            self.assertIn(words, told)
        log = dp.read_log(self.store)
        self.assertEqual([(e["id"], e["reasked"], e["settled"], e["refused"]) for e in log], [("US-2.3", True, True, "")])

    def test_a_second_answer_that_still_passes_on_the_tree_without_the_behaviour_stays_refused_and_the_check_fails(self):
        weak = row(scenario=self.WEAK)
        state = self.build(arbiter=self.after_run(weak, row(scenario={**self.CONTROL, "cmd": "echo hello && echo hello >&2"})), rounds=1)   # a control the scaffold passes too
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)                       # once more, never again
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
        self.assertIn("lacks the behaviour", dp.read_log(self.store)[0]["refused"])
        self.assertTrue(dp.read_log(self.store)[0]["reasked"])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertIn("US-2.3", [x["id"] for x in state["holdout"]["failing"]])
        self.assertEqual(state["outcome"], "partial")

    def test_a_second_answer_that_is_not_the_first_correction_plus_a_control_is_refused_for_good(self):
        c = self.CONTROL
        for what, second, reason in (
                ("another fixture", {**c, "files": {"x.txt": "y"}}, "changes `files` or `stdin`"),
                ("another stdin", {**c, "stdin": "x"}, "changes `files` or `stdin`"),
                ("another command", {**c, "cmd": "cat app.txt >&2 && echo hello"}, "not the `cmd` of the first correction unchanged"),
                ("a control that runs first", {**c, "cmd": "cat app.txt; echo hello"}, "not the `cmd` of the first correction unchanged"),
                ("a dropped expectation", {**c, "expect": {"stdout_contains": ["hello"], "stderr_contains": ["hello"]}}, "drops `expect.exit_code`"),
                ("a looser expectation", {**c, "expect": {"exit_code": 0, "stdout_contains": ["hel"], "stderr_contains": ["hello"]}}, "takes something out of"),
                ("nothing added", {**c, "expect": self.WEAK["expect"]}, "adds no expectation")):
            with self.subTest(what):
                self.setUp()
                state = self.build(arbiter=self.after_run(row(scenario=self.WEAK), row(scenario=second)), rounds=1)
                self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
                self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
                self.assertIn(reason, dp.read_log(self.store)[0]["refused"])
                self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
                self.tearDown()

    def test_a_second_answer_that_is_no_scenario_verdict_leaves_the_first_refusal_and_counts_as_asked(self):
        for what, second in (("retire", row(verdict="retire", changes_quote="the quoted line of Changes")), ("nothing", {"verdicts": []})):
            with self.subTest(what):
                self.setUp()
                arb = self.after_run(row(scenario=self.WEAK), (lambda ws, n, s=second: s) if what == "nothing" else second)
                state = self.build(arbiter=arb, rounds=1)
                self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
                log = dp.read_log(self.store)
                self.assertEqual([(e["verdict"], e["reasked"], e["settled"], e["refused"]) for e in log],
                                 [("scenario", True, False, nodes.REFUSED_ON_BASE)])      # the first entry stands, marked as asked
                self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
                self.tearDown()

    def test_a_correction_that_fails_on_head_is_asked_about_with_its_output_and_code_withdraws_it(self):
        state = self.build(arbiter=self.after_run(row(scenario={**FIXED, "expect": {"exit_code": 0, "stdout_contains": ["nowhere"]}}), row(verdict="code")), rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        told = self.run_ask()
        self.assertIn("fails on HEAD", told)
        self.assertIn("hello", told.split("What it printed and returned there")[1])         # the run's own output on HEAD
        self.assertIn("words of the PRD the build breaks", told)
        self.assertIn("Do not soften", told)
        shown = told.split("What it printed and returned there")[1]
        token = next(line for line in shown.splitlines() if "hello" in line).strip()      # a line of the run's output on HEAD
        for text in ((self.store / dp.LOG).read_text(), self.ctx_.state_path.read_text(), (self.ctx_.run_dir / "events.jsonl").read_text(), self.report()):
            self.assertNotIn(token, text)                                                 # the output goes to the ask only
        self.assertNotIn("head_output", (self.store / dp.LOG).read_text())
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "code", "settled": False}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])

    def test_a_correction_that_failed_on_head_and_is_corrected_on_the_second_ask_is_stored(self):
        first = row(scenario={**FIXED, "expect": {"exit_code": 0, "stdout_contains": ["nowhere"]}})
        state = self.build(arbiter=self.after_run(first, row()))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])

    def test_a_scenario_that_was_asked_about_again_for_the_floor_is_not_asked_again_for_a_run(self):
        floor_then_run = self.again_after(row(scenario={**FIXED, "cmd": "echo hello"}))   # a floor refusal first, then (when asked) a correction a run refuses
        state = self.build(arbiter=floor_then_run, rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertIn("lacks the behaviour", dp.read_log(self.store)[0]["refused"])
        self.assertEqual(state["outcome"], "partial")                                      # a second ask for the run reason would have made it three calls

    def refusals(self, **entry):
        e = {"id": "US-2.3", "refused": nodes.REFUSED_ON_BASE, "reasked": False, **entry}
        return nodes.run_refusals({}, {"US-2.3": e}, {"US-2.3": {"verdict": "scenario"}}, {})

    def test_only_a_run_refusal_that_was_not_asked_about_is_asked_about(self):
        self.assertEqual(list(self.refusals()), ["US-2.3"])
        self.assertEqual(list(self.refusals(refused=nodes.REFUSED_ON_HEAD)), ["US-2.3"])
        self.assertEqual(self.refusals(reasked=True), {})                                  # once for a scenario in a run
        self.assertEqual(self.refusals(refused=dp.TRIAGE_DEFERRED, deferred=True), {})     # a held triage correction is no refusal
        self.assertEqual(self.refusals(refused="the corrected scenario fails the floor"), {})
        e = {"id": "US-2.3", "refused": nodes.REFUSED_ON_BASE, "reasked": False}
        found = {"US-2.3": {"verdict": "scenario"}}
        self.assertEqual(nodes.run_refusals({}, {"US-2.3": e}, found, {}, already={"US-2.3"}), {})             # asked once in this run, by either kind
        self.assertEqual(nodes.run_refusals({"change": {"base_tree": "x"}}, {"US-2.3": e}, found, {}), {})                       # a change run: a base refusal is final
        with mock.patch.object(nodes, "scenario_kind", lambda state, sid: "change"):
            self.assertEqual(list(nodes.run_refusals({"change": {"base_tree": "x"}}, {"US-2.3": {**e, "refused": nodes.REFUSED_ON_HEAD}}, found, {})), ["US-2.3"])

    def test_the_budget_guard_leaves_the_run_refusal(self):
        weak = row(scenario=self.WEAK)
        real = nodes.budget_short
        short = lambda ctx, st, est: (0.0, est) if self.llm.calls.count("holdout_arbiter") and est != nodes.session_estimate(ctx, st, "holdout_support") else real(ctx, st, est)   # noqa: E731   # the reading of the PRD is paid
        with mock.patch.object(nodes, "budget_short", side_effect=short):
            state = self.build(arbiter=self.after_run(weak, row()), rounds=1)
        self.assertIn("the budget cannot pay asking the arbiter again about its refused corrections", (self.ctx_.log_dir / "run.log").read_text())
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
        self.assertFalse(dp.read_log(self.store)[0]["reasked"])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])

    def test_a_failed_session_when_asked_once_more_leaves_the_first_refusal_and_is_logged(self):
        weak = row(scenario=self.WEAK)
        state = self.build(arbiter=self.after_run(weak, lambda ws, n: LLMResult(ok=False, error="boom", ran=True)), rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
        self.assertIn("lacks the behaviour", dp.read_log(self.store)[0]["refused"])
        self.assertIn("asked again about corrections refused after a run", (self.store / "errors.log").read_text())
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])

    def test_a_scenario_is_asked_about_again_once_in_a_run(self):
        found = {"US-2.3": {"verdict": "scenario", "reason": "r", "step": "expect.stdout_contains", "prd_words": "not a quote", "scenario": dict(FIXED)}}
        stored = {"US-2.3": hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]}
        with mock.patch.object(nodes, "head_prd_text", lambda ctx: PRD_HELLO), mock.patch.object(nodes, "arbiter_asked") as asked:
            got, again = nodes.reask_refused(mock.Mock(), {}, Path("/nonexistent"), "", found, stored, [{"id": "US-2.3", "reasked": True}])
        self.assertEqual((got, again), (found, set()))
        asked.assert_not_called()

    def test_a_rewrite_that_is_not_a_scenario_is_refused(self):
        for bad, what in (({**FIXED, "id": "US-9.9"}, "another id"), ({**FIXED, "expect": {}}, "no assertion"),
                          ({**FIXED, "extra": 1}, "unknown key"), ({**FIXED, "cmd": "[[ -f app.txt ]]"}, "bashism"), (dict(WRONG), "unchanged")):
            with self.subTest(what):
                self.setUp()
                self.refused(bad)
                self.tearDown()

    def test_an_answer_whose_scenario_is_not_an_object_is_no_answer(self):
        for bad in (None, "text", [FIXED]):
            with self.subTest(str(bad)[:10]):
                self.setUp()
                self.refused(bad, verdict="none")
                self.tearDown()

    def test_without_a_tree_to_discriminate_on_the_rewrite_is_accepted_and_the_report_says_so(self):
        weak = {**FIXED, "cmd": "echo hello", "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}
        with mock.patch.object(nodes, "discriminating_tree", return_value=None):
            state = self.build(arbiter=answering(row(scenario=weak)))
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True, "unchecked": True}])
        self.assertEqual(self.stored()["US-2.3"]["cmd"], "echo hello")
        self.assertIn("could not be shown to fail without the behaviour", self.report())

    # ---- an answer that is no answer, a session that failed

    def test_a_malformed_answer_leaves_the_scenario_as_it_was_and_the_run_goes_on(self):
        for junk in (None, {}, {"verdicts": "x"}, {"verdicts": [{"id": "US-2.3"}]}, {"verdicts": [row(verdict="maybe")]},
                     {"verdicts": [{**row(), "step": ""}]}, {"verdicts": [{**row(), "prd_words": " "}]}, {"verdicts": [{**row(), "reason": ""}]},
                     {"verdicts": [row(sid="US-1.1")]}):
            with self.subTest(junk=str(junk)[:40]):
                self.setUp()
                state = self.build(arbiter=lambda ws, n, j=junk: copy.deepcopy(j), rounds=1)
                self.assertEqual(state["node"], END, state.get("failure"))
                self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
                self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "none", "settled": False}])
                self.assertEqual(state["outcome"], "partial")
                self.tearDown()

    def test_a_failed_session_does_not_fail_the_run(self):
        state = self.build(arbiter=lambda ws, n: LLMResult(ok=False, error="boom", ran=True), rounds=1)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "none", "settled": False}])
        self.assertEqual(state["outcome"], "partial")

    def test_an_outage_is_not_an_arbitration_and_the_next_round_asks_again(self):
        def arbiter(ws, n):
            return LLMResult(ok=False, error="overloaded", infra=True) if n == 1 else answering(row())(ws, n)

        def review(ws, n):
            return {**disputing("US-2.3")(ws, n), "verdict": "changes" if n == 1 else "ship", "findings": [{"severity": "major", "title": "Crash", "detail": "d", "evidence": "ran x, traceback"}] if n == 1 else []}
        state = self.build(review=review, arbiter=arbiter, rounds=3)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])

    # ---- the cap, the budget, a dispute that is not one

    def test_a_reviewer_that_disputes_everything_gets_five_arbitrations_a_run(self):
        ids = [f"US-3.{i}" for i in range(1, 8)]
        many = [{**WRONG, "id": i, "title": f"criterion {i}"} for i in ids]
        state = self.build(review=disputing(*ids), arbiter=single_only(answering(*[row(sid=i, verdict="code") for i in ids]), self), scenarios=many, rounds=1)
        self.assertEqual(dp.MAX_ARBITRATIONS, 5)
        self.assertEqual(singles(self), 1)
        self.assertEqual([a["id"] for a in state["holdout"]["arbitrated"]], ids[:5])
        self.assertEqual([d["id"] for d in state["holdout"]["disputed"]], ids[5:])      # the rest stand as disputes, as before
        prompt = next(p for n, p in self.llm.prompts if n == "holdout_arbiter" and SHARED_TITLE not in p)
        self.assertNotIn("US-3.6", prompt)

    def test_the_cap_is_for_the_run_not_the_round(self):
        ids = [f"US-3.{i}" for i in range(1, 8)]
        many = [{**WRONG, "id": i, "title": f"criterion {i}"} for i in ids]
        state = self.build(review=disputing(*ids), arbiter=single_only(answering(*[row(sid=i, verdict="code") for i in ids]), self), scenarios=many, rounds=3)
        self.assertEqual(len(state["holdout"]["arbitrated"]), 5)
        self.assertEqual(singles(self), 1)         # the two the cap left are not asked about in a later round
        self.assertEqual(dp.MAX_ARBITRATIONS, 5)

    def test_a_dispute_without_evidence_is_not_a_dispute_and_is_not_arbitrated(self):
        review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [],
                                "holdout_disputes": [{"id": "US-2.3", "reason": "meh", "evidence": " "}]}
        state = self.build(review=review, rounds=2)
        self.assertTrue(all(e.get("after_fix") for e in state["holdout"].get("arbitrated", [])))   # the dispute asked nothing: only the failing after a fix (round 2) did
        self.assertEqual(len([r for r in self.llm.prompts if r[0] == "holdout_arbiter" and "No one disputed" not in r[1]]), 0)
        self.assertEqual(len(self.issues_for()), 1)

    def test_a_scenario_a_finding_already_covers_is_not_arbitrated(self):
        f = {"severity": "major", "title": "t", "detail": "d", "evidence": "ran it", "holdout_ids": ["US-2.3"]}
        def review(ws, n):
            return {"verdict": "changes", "summary": "s", "findings": [f] if n == 1 else [],
                    "holdout_disputes": [{"id": "US-2.3", "reason": "r", "evidence": "e"}] if n == 1 else []}
        state = self.build(review=review, rounds=2)
        self.assertTrue(all(e.get("after_fix") for e in state["holdout"].get("arbitrated", [])))   # in round 1 a finding covered it; only round 2, after the fix, asked
        self.assertEqual(len([r for r in self.llm.prompts if r[0] == "holdout_arbiter" and "No one disputed" not in r[1]]), 0)

    def test_the_budget_guard_asks_whether_the_session_can_be_paid(self):
        ctx = self.ctx()
        state = {"sessions": [{"node": "holdout", "cost_usd": 0.4}], "cost_usd": 1.0}
        with_one = nodes.work_estimate(ctx, state, arbitrations=1)
        self.assertAlmostEqual(with_one - nodes.work_estimate(ctx, state), nodes.session_estimate(ctx, state, "holdout_arbiter") + nodes.session_estimate(ctx, state, "holdout_support"))   # the reading of its correction is paid with it
        self.assertAlmostEqual(nodes.session_estimate(ctx, state, "holdout_arbiter"), nodes.session_estimate(ctx, state, "holdout"))   # like the writer's
        self.assertGreater(with_one, nodes.work_estimate(ctx, state))

    def test_no_money_no_arbitration_and_the_scenario_stays_failing_as_today(self):
        nb = {k: 1.0 for k in self.cfg["node_budget_usd"]}
        self.llm = None
        results = {}
        for total in (13.5, 14.5):   # the arbiter's session and the reading of its correction are both paid for first
            self.setUp()
            script = tf.happy_script(holdout=tf.writes([GOOD, WRONG]), implement=self.implement, review=disputing("US-2.3"), holdout_arbiter=answering(row()), prd=prd_hello)
            fake = tf.FakeLLM(script, cost=1.0)
            state, self.ctx_ = self.run_factory(fake, max_review_rounds=1, total_budget_usd=total, node_budget_usd=nb)
            results[total] = (state["node"], fake.calls.count("holdout_arbiter"), state.get("outcome"))
            self.tearDown()
        self.assertEqual(results[13.5], (END, 0, "partial"))
        self.assertEqual(results[14.5], (END, 1, "complete"))

    # ---- the order of the writes, a kill at each step

    def test_a_kill_after_the_store_write_is_finished_from_the_record_beside_the_store(self):
        real = dp.write_log

        def wrapper(store, entries):
            if any(e.get("settled") is True for e in entries):
                raise Killed
            return real(store, entries)
        script = tf.happy_script(holdout=tf.writes([GOOD, WRONG]), implement=self.implement, review=disputing("US-2.3"), holdout_arbiter=answering(row()), prd=prd_hello)
        self.llm = tf.FakeLLM(script)
        with mock.patch.object(dp, "write_log", wrapper):
            with self.assertRaises(Killed):
                self.run_factory(self.llm, max_review_rounds=2)
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])                 # the store was written
        on_disk = json.loads((self.ws / ".factory/state.json").read_text())
        self.assertNotIn("arbitrated", on_disk.get("holdout", {}))                            # the state was not
        on_disk["node"] = "review"
        final, self.ctx_ = self.run_factory(self.llm, state=on_disk, max_review_rounds=2)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)                          # not asked again
        self.assertEqual(final["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertIn("US-2.3: rewritten after the dispute and now passing", self.report())
        self.assertEqual(final["outcome"], "complete", final.get("partial_reasons"))

    def killed_before_the_store_write(self):
        real = hs.save

        def wrapper(store, data):
            if any(sc.get("expect") == FIXED["expect"] for sc in data["scenarios"]):
                raise Killed
            return real(store, data)
        script = tf.happy_script(holdout=tf.writes([GOOD, WRONG]), implement=self.implement, review=disputing("US-2.3"), holdout_arbiter=answering(row()), prd=prd_hello)
        self.llm = tf.FakeLLM(script)
        with mock.patch.object(hs, "save", wrapper):
            with self.assertRaises(Killed):
                self.run_factory(self.llm, max_review_rounds=1)
        on_disk = json.loads((self.ws / ".factory/state.json").read_text())
        on_disk["node"] = "review"
        return on_disk

    def test_a_kill_before_the_store_write_is_finished_on_resume_from_the_record(self):
        on_disk = self.killed_before_the_store_write()
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        final, self.ctx_ = self.run_factory(self.llm, state=on_disk, max_review_rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)          # not asked again
        self.assertEqual(final["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])
        self.assertNotIn("interrupted", json.dumps(final["holdout"]["arbitrated"]))
        self.assertEqual(final["holdout"]["failing"], [])                      # the corrected scenario passes: nothing is left failing
        self.assertNotIn('"new"', (self.store / dp.LOG).read_text())          # the scenario is kept in the record only while it is pending

    def test_a_kill_whose_record_cannot_rebuild_the_scenario_is_interrupted_and_the_check_stands(self):
        on_disk = self.killed_before_the_store_write()
        log = json.loads((self.store / dp.LOG).read_text())
        for e in log["arbitrations"]:
            e.pop("new", None)
        (self.store / dp.LOG).write_text(json.dumps(log))
        final, self.ctx_ = self.run_factory(self.llm, state=on_disk, max_review_rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(final["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False, "interrupted": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertEqual(final["outcome"], "partial")
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("interrupted, the check stands as it was", report)
        self.assertNotIn("the corrected one was refused", report)

    def test_a_round_repeated_after_its_commit_failed_does_not_arbitrate_again(self):
        real = nodes.commit
        fired = []

        def wrapper(ctx, message, *a, **kw):
            if message.startswith("docs(factory): review round 1") and not fired:
                fired.append(1)
                raise nodes.NodeError("the commit failed")
            return real(ctx, message, *a, **kw)
        with mock.patch.object(nodes, "commit", wrapper):
            state = self.build()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])

    # ---- an amendment afterwards

    def test_the_amendments_rewrite_of_the_store_keeps_a_settled_scenario_of_an_unaffected_criterion(self):
        self.build()
        old = hs.load(self.store)
        new = {"scenarios": [GOOD, WRONG], "uncovered": []}      # what a second writer would write for the amended criterion
        state = {"amend_rewrite": 1, "prd_amendments": [{"round": 1, "issues": ["x"], "outcome": "changed", "criteria": ["US-1.1"]}]}
        with mock.patch.object(nodes, "amended_criteria", return_value=["US-1.1"]):
            merged = nodes.merged_store(self.ctx(), state, new, 40)
        by_id = {sc["id"]: sc for sc in merged["scenarios"]}
        self.assertEqual(by_id["US-2.3"], {sc["id"]: sc for sc in old["scenarios"]}["US-2.3"])
        self.assertEqual(by_id["US-2.3"]["expect"], FIXED["expect"])


class Killed(BaseException):
    """Stands for SIGKILL."""


class TheDiscriminatingTree(tf.Base):
    def commit_file(self, name: str) -> str:
        gitops.init(self.ws)
        tf.write(self.ws, name, "x")
        gitops.git(self.ws, "add", "-A")
        gitops.git(self.ws, "commit", "-qm", name)
        return gitops.head_tree(self.ws)

    def test_a_product_build_uses_the_tree_the_first_writer_saw(self):
        tree = self.commit_file("a.txt")
        self.commit_file("b.txt")
        self.assertEqual(nodes.discriminating_tree(self.ctx(), {"holdout_tree": tree}), tree)

    def test_none_when_nothing_usable_is_recorded(self):
        self.commit_file("a.txt")
        ctx = self.ctx()
        for state in ({}, {"holdout_tree": "nope"}, {"holdout_tree": "0" * 40}, {"holdout_tree": 5}, {"change": {"project": "x"}}, {"change": {"base_tree": "zz"}},
                      {"change": {"base_tree": 3}, "holdout_tree": "0" * 40}):
            with self.subTest(state=state):
                self.assertIsNone(nodes.discriminating_tree(ctx, state))

    def test_a_change_run_uses_the_tree_before_the_change_not_the_writers(self):
        tree = self.commit_file("a.txt")
        later = self.commit_file("b.txt")
        self.assertNotEqual(tree, later)
        self.assertEqual(nodes.discriminating_tree(self.ctx(), {"change": {"base_tree": tree}, "holdout_tree": later}), tree)
        self.assertIsNone(nodes.discriminating_tree(self.ctx(), {"change": {"project": "x"}, "holdout_tree": later}))


class TheModule(unittest.TestCase):
    def test_the_answer_is_read_for_the_ids_asked_about_once_each(self):
        out = {"verdicts": [row(), row(sid="US-9.9"), row(verdict="code"), {"id": "US-2.4", "verdict": "code", "reason": "ok"}]}
        got = dp.answers(out, ["US-2.3", "US-2.4"])
        self.assertEqual(sorted(got), ["US-2.3", "US-2.4"])
        self.assertEqual(got["US-2.3"]["verdict"], "scenario")           # the first answer for an id
        self.assertEqual(got["US-2.4"]["verdict"], "code")

    def test_a_scenario_answer_needs_the_step_the_words_and_a_scenario(self):
        for missing in ("step", "prd_words", "scenario", "reason"):
            r = row()
            r.pop(missing)
            self.assertEqual(dp.answers({"verdicts": [r]}, ["US-2.3"]), {}, missing)

    def test_a_correction_keeps_the_id_the_title_and_one_assertion(self):
        old = hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]
        new, why = dp.corrected(old, {**FIXED, "title": "other"})
        self.assertEqual((new["id"], new["title"]), (old["id"], old["title"]), why)
        for bad in ({**FIXED, "id": "US-2.4"}, {**FIXED, "expect": {}}, dict(WRONG), None, [], {**FIXED, "cmd": ""}):
            self.assertIsNone(dp.corrected(old, bad)[0], bad)

    def test_a_correction_names_words_of_the_prd(self):
        old = hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]
        step = "expect.stdout_contains"
        self.assertEqual(dp.corrected(old, FIXED, step=step, prd_words="prints  hello:\n cat app.txt", prd=PRD_HELLO)[1], "")   # white space and backticks aside
        for words in ("prints goodbye", "hello", "", None):
            with self.subTest(words=words):
                new, why = dp.corrected(old, FIXED, step=step, prd_words=words, prd=PRD_HELLO)
                self.assertIsNone(new)
                self.assertIn("`prd_words`", why)
        self.assertIsNone(dp.corrected(old, FIXED, step=step, prd_words="prints hello", prd="")[0])   # HEAD has no PRD: nothing can be quoted

    def test_a_paraphrase_is_still_refused_and_an_exact_quote_accepted_and_the_reason_is_unambiguous(self):
        old = hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]
        step = "expect.stdout_contains"
        new, why = dp.corrected(old, FIXED, step=step, prd_words="the PRD says hello", prd=PRD_HELLO)
        self.assertEqual((new, why), (None, dp.CITATION_REFUSAL))
        for text in ("the WHOLE of `prd_words` must be one unbroken run copied character for character from docs/PRD.md", "at least 8 characters", "a paraphrase or a summary is refused"):
            self.assertIn(text, why)
        self.assertNotIn("\n", why)
        self.assertEqual(dp.corrected(old, FIXED, step=step, prd_words="The program prints hello: `cat app.txt`", prd=PRD_HELLO)[1], "")

    def test_the_help_of_a_citation_refusal(self):
        prd = "# PRD\n\n- US-1.1: the first\n- US-1.10: the tenth prints its id\nThe program prints its id and then a newline.\n- US-1.2: second\n"
        got = dp.citation_help({"US-1.1": "prints its id and a newline"}, prd)
        self.assertIn("  US-1.1 is carried by docs/PRD.md:3: - US-1.1: the first", got)
        self.assertNotIn("US-1.1 is carried by docs/PRD.md:4", got)                                # `US-1.1` is not a prefix of `US-1.10`
        self.assertIn("  docs/PRD.md:5: The program prints its id and then a newline.", got.split("Nearest lines of the PRD to your words:")[1])
        self.assertEqual([n for n, _ in dp.criterion_lines("US-1.10", prd)], [4])
        self.assertEqual([n for n, _ in dp.criterion_lines("US-1.2a", prd)], [6])
        self.assertEqual(dp.criterion_lines("US-1.1", ""), [])
        closing = f"Copy the quote from the PRD text (the lines shown or any other), do not retype it from memory. `{dp.CUT}` marks where a long line is cut here: it is not part of the PRD."
        self.assertEqual(dp.citation_help({"US-1.1": "words that are nowhere"}, ""),
                         "Your `prd_words` for US-1.1 are not in docs/PRD.md as one unbroken quote: \"words that are nowhere\"\n" + closing + "\n")
        self.assertEqual(dp.citation_help({"US-1.1": ""}, prd), "")                                # nothing cited: nothing to show
        self.assertEqual(dp.nearest_lines("prints its id and a newline", "# PRD\nits\nan id\n"), [])   # a run shorter than a quote may be is not near

    def test_a_long_line_is_shown_around_the_words_it_shares_and_what_is_shown_can_be_copied(self):
        long = "x " * 400 + "and it prints them sorted by `name`. " + "y " * 300
        prd = f"# PRD\n\n- US-1.1: {long}\nanother line\n"
        got = dp.citation_help({"US-1.1": "prints them sorted by the name"}, prd)
        self.assertLess(max(len(line) for line in got.splitlines()), dp.MAX_PRD_LINE + 60)
        (n, shown), = dp.nearest_lines("prints them sorted by the name", prd)
        self.assertEqual(n, 3)
        self.assertIn("and it prints them sorted by name", shown)                                  # the part of the line that holds the shared run, as the check reads it
        self.assertTrue(shown.startswith(dp.CUT + " ") and shown.endswith(" " + dp.CUT))
        self.assertTrue(dp.prd_quoted(shown[len(dp.CUT) + 1:-len(dp.CUT) - 1], prd))                # what stands between the marks is a quote of the PRD
        self.assertIn("  US-1.1 is carried by docs/PRD.md:3\n", got)                                # shown above as a near line: named by its number here
        head = dp.criterion_lines("US-1.1", prd)[0][1]
        self.assertTrue(head.startswith("- US-1.1: x x") and head.endswith(" " + dp.CUT))          # alone, a criterion's long line is shown from its start
        self.assertTrue(dp.prd_quoted(head[:-len(dp.CUT) - 1], prd))

    def test_ids_that_share_one_citation_get_the_nearest_lines_once(self):
        prd = "# PRD\n\n- US-6.9: nine\n- US-6.10: ten\nThe program prints its id and a newline.\n"
        got = dp.citation_help({"US-6.9": "prints its id and a newline", "US-6.10": "prints its id and a newline", "US-7.1": "something else entirely"}, prd)
        self.assertEqual(got.count("Nearest lines of the PRD"), 1)                                 # three ids, two citations; the second has no line near it
        first = got.split("Your `prd_words` for US-7.1")[0]
        self.assertIn("for US-6.9, US-6.10 are not in docs/PRD.md", first)
        self.assertEqual(first.count("Nearest lines"), 1)
        self.assertEqual(first.count("docs/PRD.md:5:"), 1)
        self.assertIn("US-6.9 is carried by docs/PRD.md:3: - US-6.9: nine", first)
        self.assertIn("US-6.10 is carried by docs/PRD.md:4: - US-6.10: ten", first)
        self.assertEqual(got.count("do not retype it from memory"), 1)                             # said once, at the end
        self.assertTrue(got.rstrip().endswith("it is not part of the PRD."))
        self.assertLessEqual(len(dp.citation_help({f"US-1.{i}": f"words number {i} of it" for i in range(1, 400)}, prd)), dp.MAX_CITATION_HELP)
        two = dp.citation_help({"US-6.9a": "prints the id, a newline", "US-6.9b": "prints the id, a newline"}, prd)   # two checks of one criterion
        self.assertEqual(two.count("docs/PRD.md:3: - US-6.9: nine"), 1)
        self.assertIn("  US-6.9b is carried by docs/PRD.md:3\n", two)

    def test_a_citation_many_ids_share_over_long_lines_is_cut_to_the_bound_and_not_dropped(self):
        prd = "\n".join(["# PRD", ""] + [f"- US-3.{i}: " + f"word{i} " * 70 for i in range(1, 7)] + [f"| US-3.{i} | " + f"cell{i} " * 70 + "|" for i in range(1, 7)]
                        + ["The program prints exactly `WEB-1` and a newline."])
        words = "prints its id and a newline " + "z" * 250
        for n in (1, 4, 5, 6):                                                                     # the real run: five ids and one paraphrase
            got = dp.citation_help({f"US-3.{i}": words for i in range(1, n + 1)}, prd)
            self.assertLessEqual(len(got), dp.MAX_CITATION_HELP)
            self.assertIn("are not in docs/PRD.md as one unbroken quote", got)
            self.assertIn("docs/PRD.md:15: The program prints exactly WEB-1 and a newline.", got)    # the near line comes first: it is what a quote is copied from
            self.assertIn("  US-3.1 is carried by docs/PRD.md:3: - US-3.1: word1", got)
            self.assertIn("do not retype it from memory", got)
        self.assertNotIn("left out", dp.citation_help({"US-3.1": words}, prd))
        self.assertIn("Some lines did not fit here and are left out", got)                         # six ids, two long lines each: said, not silent
        after = dp.citation_help({**{f"US-3.{i}": words for i in range(1, 7)}, "US-9.9": "exactly WEB-1 then newline"}, prd)
        self.assertIn("Your `prd_words` for US-9.9 are not", after)                                 # a small citation after a big one is still shown
        self.assertLessEqual(len(after), dp.MAX_CITATION_HELP)

    def floor(self, before: dict, after: dict, step: str = "expect.stdout_contains") -> str:
        old = hs.validate({"scenarios": [{**WRONG, "expect": before}]}, 1)["scenarios"][0]
        new, why = dp.corrected(old, {**WRONG, "expect": after}, step=step, prd_words="prints hello", prd=PRD_HELLO)
        self.assertEqual(new is None, bool(why))
        return why

    def test_a_correction_may_not_drop_an_expectation_its_step_does_not_name(self):
        why = self.floor({"exit_code": 0, "stdout_contains": ["goodbye"], "stderr_not_contains": ["Traceback"]}, {"exit_code": 0, "stdout_contains": ["hello"]})
        self.assertIn("drops `expect.stderr_not_contains`, which its `step` does not name", why)
        self.assertEqual(self.floor({"exit_code": 0, "stdout_contains": ["goodbye"], "stderr_not_contains": ["Traceback"]}, {"exit_code": 0, "stdout_contains": ["hello"]},
                                    step="expect.stdout_contains and expect.stderr_not_contains"), "")
        why = self.floor({"exit_code": 0, "stdout_contains": ["a", "goodbye"], "files": {"out.txt": "x"}}, {"exit_code": 0, "stdout_contains": ["a", "hello"]},
                         step="expect.stdout_contains")
        self.assertIn("drops `expect.files`", why)

    def test_a_correction_may_not_take_a_string_out_of_an_expectation_its_step_does_not_name(self):
        why = self.floor({"exit_code": 0, "stdout_contains": ["goodbye"], "files_absent": ["a.tmp", "b.tmp"]},
                         {"exit_code": 0, "stdout_contains": ["hello"], "files_absent": ["a.tmp"]})
        self.assertIn("takes something out of `expect.files_absent`", why)
        self.assertEqual(self.floor({"exit_code": 0, "stdout_contains": ["goodbye"], "files_absent": ["a.tmp"]},
                                    {"exit_code": 0, "stdout_contains": ["hello"], "files_absent": ["a.tmp", "b.tmp"]}), "")    # adding is no weakening

    def test_an_exact_output_takes_the_place_of_a_contains_its_step_does_not_name_only_when_it_holds_it(self):
        before = {"exit_code": 0, "stdout_contains": ["goodbye"], "stdout_not_contains": ["Traceback"]}
        self.assertEqual(self.floor(before, {"exit_code": 0, "stdout": "goodbye, world\n"}, "expect.stdout"), "")
        self.assertIn("`expect.stdout_contains`", self.floor(before, {"exit_code": 0, "stdout": "hello\n"}, "expect.stdout"))
        self.assertIn("`expect.stdout_not_contains`", self.floor(before, {"exit_code": 0, "stdout": "goodbye Traceback\n"}, "expect.stdout"))
        self.assertIn("drops `expect.stdout_contains`", self.floor(before, {"exit_code": 0, "stdout_json": {"a": "goodbye"}}, "expect.stdout_json"))

    def test_an_exact_expectation_may_not_become_a_looser_one_whatever_the_step(self):
        for before, after, step, thing in (({"exit_code": 0, "stdout": "goodbye\n"}, {"exit_code": 0, "stdout_contains": ["hello"]}, "expect.stdout", "what it prints"),
                                           ({"exit_code": 2, "stdout_contains": ["goodbye"]}, {"stdout_contains": ["goodbye"]}, "expect.exit_code", "the exit status"),
                                           ({"exit_code": 0, "stdout_contains": ["goodbye"]}, {"exit_code": 0, "stdout_not_contains": ["goodbye"]}, "expect.stdout_contains", "what it prints"),
                                           ({"exit_code": 0, "files": {"o.txt": "x"}}, {"exit_code": 0, "files_absent": ["p.txt"]}, "expect.files", "the files it leaves"),
                                           ({"exit_code": 0, "stdout_json": {"a": 1}}, {"exit_code": 0, "stderr_contains": ["a"]}, "expect", "what it prints")):
            with self.subTest(before=before):
                why = self.floor(before, after, step)
                self.assertIn(f"asserts less exactly on {thing}", why)
                self.assertNotIn("goodbye", why)                                           # keys and what they look at, never a value

    def test_what_the_floor_leaves_to_the_arbiter_stays_acceptable(self):
        self.assertEqual(self.floor({"exit_code": 0, "stdout_contains": ["goodbye"]}, {"exit_code": 0, "stdout": "hello\n"}, "expect.stdout, expect.stdout_contains"), "")   # named
        self.assertEqual(self.floor({"exit_code": 0, "stderr_contains": ["goodbye"]}, {"exit_code": 0, "stdout_contains": ["hello"]}, "expect.stderr_contains"), "")   # printed elsewhere
        self.assertEqual(self.floor({"exit_code": 1, "stdout_contains": ["goodbye"]}, {"exit_code": 2, "stdout_contains": ["goodbye"]}, "expect.exit_code"), "")
        self.assertEqual(self.floor({"exit_code": 0, "stdout_contains": ["goodbye"]}, {"exit_code": 0, "stdout_contains": ["hello"]}, "expect"), "")     # `expect` alone names them all

    def test_a_correction_of_the_fixtures_or_the_command_with_the_expectations_as_they_were_is_accepted(self):
        old = hs.validate({"scenarios": [{**WRONG, "cmd": "cat data/in.txt", "files": {"data/in.txt": "hello\n"}}]}, 1)["scenarios"][0]
        for raw, step in (({**old, "files": {"in.txt": "hello\n"}, "cmd": "cat in.txt"}, "files"),     # a fixture renamed (24 of 24 corrections of one real build)
                          ({**old, "files": {"data/in.txt": "hello there\n"}}, "files"),             # a fixture's content
                          ({**old, "cmd": "cat ./data/in.txt"}, "cmd")):                              # the command alone
            with self.subTest(step=step, cmd=raw["cmd"]):
                new, why = dp.corrected(old, raw, step=step, prd_words="The program prints hello", prd=PRD_HELLO)
                self.assertEqual(why, "")
                self.assertEqual(new["expect"], old["expect"])

    def test_the_log_is_bounded_and_a_damaged_one_is_nothing(self):
        d = Path(__import__("tempfile").mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        self.assertEqual(dp.read_log(d), [])
        (d / dp.LOG).write_text("{not json")
        self.assertEqual(dp.read_log(d), [])
        (d / dp.LOG).write_text(json.dumps({"arbitrations": [{"id": "A-1", "verdict": "code", "settled": False, "round": 1}, {"id": "../x", "verdict": "code"},
                                                             {"id": "A-1", "verdict": "scenario"}, "junk"] + [{"id": f"B-{i}", "verdict": "code", "settled": False}
                                                                                                           for i in range(50)]}))
        got = dp.read_log(d)
        self.assertEqual(got[0]["id"], "A-1")
        self.assertEqual(len(got), len({e["id"] for e in got}))
        self.assertLessEqual(len(got), 2 * dp.MAX_ARBITRATIONS)

    def test_a_pending_entry_is_settled_by_whether_the_store_has_its_scenario(self):
        d = Path(__import__("tempfile").mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        new = hs.validate({"scenarios": [FIXED]}, 1)["scenarios"][0]
        entry = {"id": "US-2.3", "verdict": "scenario", "settled": None, "digest": dp.digest(new), "round": 1}
        hs.save(d, {"scenarios": [hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]], "uncovered": []})
        self.assertIs(dp.settle_pending(d, [dict(entry)])[0]["settled"], False)
        hs.save(d, {"scenarios": [new], "uncovered": []})
        self.assertIs(dp.settle_pending(d, [dict(entry)])[0]["settled"], True)

    def test_the_state_records_hold_ids_verdicts_and_nothing_else(self):
        got = dp.records([{"id": "US-2.3", "verdict": "scenario", "settled": True, "digest": "x", "reason": MARK, "unchecked": True, "round": 1},
                          {"id": "US-2.4", "verdict": "code", "settled": False, "reason": MARK}])
        self.assertEqual(got, [{"id": "US-2.3", "verdict": "scenario", "settled": True, "unchecked": True},
                               {"id": "US-2.4", "verdict": "code", "settled": False}])
        self.assertNotIn(MARK, json.dumps(got))

    def test_the_config_names_the_arbiter_like_the_other_judges(self):
        cfg = tf.load_config()
        self.assertIn("holdout_arbiter", cfg["models"])
        self.assertIn("holdout_arbiter", cfg["effort"])
        self.assertTrue((tf.ROOT / "prompts/holdout_arbiter.md").is_file())
        for placeholder in ("$prd", "$cases"):
            self.assertIn(placeholder, (tf.ROOT / "prompts/holdout_arbiter.md").read_text())

    def test_the_prompts_say_what_a_correction_may_not_do(self):
        # 2026-12-19: the floor of a correction (`dp.floor_problem`), the quote of the PRD, and (the arbiter's) the one more ask on a refusal
        for name in ("holdout_arbiter", "holdout_shared"):
            text = " ".join((tf.ROOT / f"prompts/{name}.md").read_text().split())
            self.assertIn("an expectation your `step` does not name must stay", text, name)
            self.assertIn("`stdout` may not become `stdout_contains`, and an `exit_code` may not be dropped", text, name)
            self.assertIn("`prd_words` must be words of `docs/PRD.md`, at least eight characters, copied exactly", text, name)
        self.assertIn("is asked about once more, with the reason; a second refusal is final", " ".join((tf.ROOT / "prompts/holdout_arbiter.md").read_text().split()))
        for name in ("holdout", "holdout_change", "holdout_arbiter", "holdout_shared"):   # the positive control of an empty-output scenario
            self.assertIn("positive control in the same `cmd`", " ".join((tf.ROOT / f"prompts/{name}.md").read_text().split()), name)


GREET_BAD = tc.scenario("KEEP-1", "python3 -c \"from app import greet; print(repr(greet('')))\"", {"exit_code": 0, "stdout_contains": ["'hello '"]})
GREET_RIGHT = {**GREET_BAD, "expect": {"exit_code": 0, "stdout_contains": ["nobody"]}}
CHANGES = "the greeting of an empty name"      # a `Changes:` entry of a project with no earlier PRD: a phrase


def kept_row(verdict="scenario", **extra):
    out = {"id": "KEEP-1", "verdict": verdict, "reason": "an empty name is no name"}
    if verdict == "scenario":
        out.update(step="expect.stdout_contains", prd_words="greet", scenario=copy.deepcopy(GREET_RIGHT))
    if verdict == "retire":
        out["changes_quote"] = CHANGES
    return {**out, **extra}


class AfterAFix(tf.Base):
    """A hidden scenario that fails in two rounds running although the issue filed for it was tried (done, or given up with no code change) is
    arbitrated without anyone disputing it: a run in which nobody could dispute it (the reviewer could not run the program) ended partial with correct code."""
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.seen = {}

    build = Arbitration.build
    store = Arbitration.store
    stored = Arbitration.stored
    issues_for = Arbitration.issues_for
    report = Arbitration.report
    events = Arbitration.events
    implement_first = Arbitration.implement
    GAVE_UP = "not done: no code changed, the code already does what docs/PRD.md says"

    def implement(self, ws, n):
        if n <= 2:   # the two planned issues
            return self.implement_first(ws, n)
        tf.add_test(ws, f"try{n}")
        return {"done": False, "summary": self.GAVE_UP}

    quiet = staticmethod(lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []})

    def run_it(self, arbiter, rounds=3, **cfg):
        return self.build(review=self.quiet, arbiter=arbiter, rounds=rounds, **cfg)

    def test_the_scenario_is_arbitrated_in_the_second_round_without_a_dispute_and_a_right_rewrite_ends_the_run_complete_with_no_blocked_issue(self):
        state = self.run_it(answering(row()))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True, "after_fix": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], FIXED["expect"])
        self.assertEqual(state["holdout"]["failing"], [])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertTrue(state.get("withdrawn"), "the fix issue is withdrawn, so it is in no count")
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertEqual(len(self.issues_for()), 1)                 # the round-1 issue only: none was filed again

    def test_the_arbiter_is_told_a_fix_was_tried_with_the_implementers_own_words_fenced(self):
        self.run_it(answering(row()))
        prompt = [p for n, p in self.llm.prompts if n == "holdout_arbiter"][0]
        flat = " ".join(prompt.split())
        self.assertIn("fix was attempted", flat)
        self.assertIn("the scenario still fails", flat)
        self.assertIn(self.GAVE_UP, flat)

    def test_code_is_recorded_the_issue_is_filed_as_today_and_the_scenario_is_never_arbitrated_again(self):
        state = self.run_it(answering(row(verdict="code")))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "code", "settled": False, "after_fix": True}])
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertEqual(state["outcome"], "partial")
        self.assertGreaterEqual(len(self.issues_for()), 2)          # filed again after the arbitration

    def test_a_refused_rewrite_leaves_things_as_they_are(self):
        state = self.run_it(answering(row(scenario={**FIXED, "cmd": "echo hello"})))     # passes on the base too: it checks nothing
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)    # the refusal after a run is put back once (2026-12-19), and refused again

    def test_a_weakened_rewrite_is_refused_and_the_run_ends_as_with_no_answer_at_all(self):
        def outcome(arbiter):
            self.setUp()
            state = self.run_it(arbiter)
            got = (state["outcome"], state["partial_reasons"], sorted(self.statuses().items()), state.get("withdrawn"), self.stored()["US-2.3"]["expect"],
                   [x["id"] for x in state["holdout"]["failing"]], dp.read_log(self.store)[0].get("refused", "") if dp.read_log(self.store) else "")
            self.tearDown()
            return got
        weak = outcome(answering(row(scenario={**FIXED, "expect": {"stdout_contains": ["hello"]}}, step="expect.exit_code and expect.stdout_contains")))   # the exit code dropped
        none = outcome(lambda ws, n: {"verdicts": []})
        self.assertIn("asserts less exactly on the exit status", weak[-1])
        self.assertEqual(weak[:-1], none[:-1])                      # the fix issue, its status and every count as if no rewrite had been offered
        self.assertEqual(weak[0], "partial")
        self.assertIsNone(weak[3])

    def test_a_scenario_that_fails_for_the_first_time_or_whose_fix_is_not_yet_tried_is_not_arbitrated(self):
        self.run_it(answering(row()), rounds=1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 0)

    def test_the_report_says_which_were_settled_because_they_kept_failing_after_a_fix(self):
        self.run_it(answering(row()))
        text = self.report()
        self.assertIn("## Hidden checks settled after a dispute", text)
        self.assertIn("US-2.3: rewritten after it kept failing following a fix", text)
        self.assertNotIn("rewritten after the dispute", text)

    def test_a_dispute_still_triggers_as_before_and_is_not_marked_as_after_a_fix(self):
        state = self.build(review=disputing("US-2.3"), arbiter=answering(row()), rounds=2)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])


class InAChangeRun(ts.ShipBase):
    """A change run's store has the change's criteria, `KEEP-*` scenarios (existing behaviour that must stay) and a regression suite. Only a scenario of a
    change criterion may be rewritten; the others are overruled or retired."""
    extras = ()

    def implement(self, ws, n):      # greet('') changes: a regression that no test of the project covers
        tf.write(ws, "app.py", "def greet(name):\n    return f'hello {name}' if name else 'nobody'\n\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def run_it(self, arbiter, changes="none", scenarios=None, review=None, **over):
        self.cfg["use_holdouts"] = True
        script = self.script(implement=self.implement, holdout=tc.writer(*(scenarios or [tc.NEW_BYE, tc.BYE_B, GREET_BAD])), holdout_arbiter=arbiter,
                             review=review or disputing_kept(), prd=tc.prd_writer(tc.change_prd(changes=changes)), **over)
        self.code = self.change("add a farewell", script=script)
        self.st = self.state()
        return self.st

    def stored(self):
        return {sc["id"]: sc for sc in holdout.load(holdout.store_for(self.cfg, self.cws()))["scenarios"]}

    def test_a_kept_behaviour_scenario_is_never_rewritten_and_the_regression_it_caught_is_not_delivered_as_complete(self):
        st = self.run_it(answering(kept_row("scenario")), changes=CHANGES)
        self.assertEqual(self.stored()["KEEP-1"]["expect"], GREET_BAD["expect"])
        self.assertEqual(st["outcome"], "partial")
        self.assertNotEqual([a for a in st["holdout"]["arbitrated"] if a["id"] == "KEEP-1"], [{"id": "KEEP-1", "verdict": "scenario", "settled": True}])
        self.assertEqual([a["settled"] for a in st["holdout"]["arbitrated"] if a["id"] == "KEEP-1"], [False])

    def test_a_kept_scenario_the_arbiter_finds_right_is_overruled_as_ever(self):
        st = self.run_it(answering(kept_row("code")), changes=CHANGES)
        self.assertEqual(st["holdout"]["arbitrated"], [{"id": "KEEP-1", "verdict": "code", "settled": False}])
        self.assertEqual(self.stored()["KEEP-1"]["expect"], GREET_BAD["expect"])

    def test_with_changes_none_a_disputed_kept_scenario_is_overruled_without_a_session(self):
        st = self.run_it(answering(kept_row("retire")), changes="none")
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 0)
        self.assertEqual(st["holdout"]["arbitrated"], [{"id": "KEEP-1", "verdict": "code", "settled": False}])
        self.assertEqual(st["outcome"], "partial")

    def test_a_scenario_is_retired_when_the_arbiter_quotes_the_changes_entry_that_alters_what_it_checks(self):
        st = self.run_it(answering(kept_row("retire")), changes=CHANGES)
        self.assertEqual(st["holdout"]["arbitrated"], [{"id": "KEEP-1", "verdict": "retire", "settled": True}])
        self.assertNotIn("KEEP-1", self.stored())
        self.assertIn("KEEP-1", st["change"]["retired"])
        self.assertEqual(st["outcome"], "complete", st.get("partial_reasons"))
        report = tc.sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md")
        self.assertIn("KEEP-1: retired", report)
        self.assertEqual(st["holdout"]["failing"], [])
        self.assertEqual(st["holdout"]["total"], 2)

    def test_a_retirement_needs_a_quote_that_is_in_the_changes_line(self):
        for quote in ("", "an invented entry", "x"):
            with self.subTest(quote=quote):
                self.setUp()
                st = self.run_it(answering(kept_row("retire", changes_quote=quote)), changes=CHANGES)
                self.assertIn("KEEP-1", self.stored())
                self.assertEqual([a["settled"] for a in st["holdout"]["arbitrated"]], [False])
                self.assertEqual(st["outcome"], "partial")
                self.tearDown()

    def test_the_prompt_says_what_a_kept_scenario_is_and_the_prd_of_a_change_does_not_describe_it(self):
        self.run_it(answering(kept_row("code")), changes=CHANGES)
        prompt = next(p for n, p in self.llm.prompts if n == "holdout_arbiter")
        self.assertIn("KEEP", prompt)
        self.assertIn("does not describe the behaviour the project already has", prompt)
        self.assertIn(f"Changes: {CHANGES}", prompt)
        self.assertIn("kept behaviour", prompt)

    def test_a_change_criterion_scenario_keeps_the_rule_of_a_build_it_must_fail_on_the_original_project_and_pass_now(self):
        wrong = tc.scenario("US-1.2", "python3 -c \"from app import bye; print(bye('b'))\"", {"exit_code": 0, "stdout_contains": ["bye c"]})
        right = {**wrong, "expect": {"exit_code": 0, "stdout_contains": ["bye b"]}}
        weak = {**wrong, "cmd": "echo bye b", "expect": {"exit_code": 0, "stdout_contains": ["bye b"]}}
        review = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [], "holdout_disputes": [{"id": "US-1.2", "reason": "r", "evidence": "e"}]}
        row_ = lambda sc: {"id": "US-1.2", "verdict": "scenario", "reason": "the PRD", "step": "expect", "prd_words": "US-1.2: criterion 2", "scenario": sc}
        st = self.run_it(answering(row_(right)), scenarios=[tc.NEW_BYE, wrong], review=review)
        self.assertEqual(st["holdout"]["arbitrated"], [{"id": "US-1.2", "verdict": "scenario", "settled": True}])
        self.assertEqual(st["outcome"], "complete", st.get("partial_reasons"))
        self.setUp()
        st = self.run_it(answering(row_(weak)), scenarios=[tc.NEW_BYE, wrong], review=review)
        self.assertEqual([a["settled"] for a in st["holdout"]["arbitrated"]], [False])
        self.assertEqual(self.stored()["US-1.2"]["expect"], wrong["expect"])

    def test_the_kinds_of_scenario_of_a_change_run(self):
        state = {"change": {"regression_ids": ["REG1"]}, "criteria": {"required": ["US-1.1", "US-1.2"]}}
        kinds = {sid: nodes.scenario_kind(state, sid) for sid in ("US-1.1", "US-1.2-b", "KEEP-1", "REG1", "US-9.9")}
        self.assertEqual(kinds, {"US-1.1": "change", "US-1.2-b": "change", "KEEP-1": "kept", "REG1": "kept", "US-9.9": "kept"})
        self.assertEqual(nodes.scenario_kind({}, "US-1.1"), "")


def disputing_kept():
    def review(ws, n):
        return {"verdict": "ship", "summary": "s", "findings": [],
                "holdout_disputes": [{"id": "KEEP-1", "reason": "an empty name is no name", "evidence": "ran greet(''), got 'nobody'"}]}
    return review


class WithAStack(tf.StackedRunHelpers):
    """A build that has a stack and freezes its tests settles a dispute the same way."""
    STACK_FILES = {**tf.StackedBase.STACK_FILES, "bin/ids.py": tf.FROZEN_IDS_PROGRAM}

    def test_a_disputed_scenario_is_settled_in_a_stack_build(self):
        def implement(ws, n):
            if n == 1:
                tf.write(ws, "tests/test_one.py", tf.frozen_test("one"))
                tf.write(ws, "app.txt", "hello\n")
            else:
                tf.write(ws, "tests/test_two.py", tf.frozen_test("two"))
            return {"done": True, "summary": f"did {n}"}
        script = self.script(holdout=tf.writes([GOOD, WRONG]), implement=implement, review=disputing("US-2.3"), holdout_arbiter=answering(row()), prd=prd_hello)
        state, ctx = self.run_stack_build(script, stages=tf.frozen_stages(self.log), quality={"stacks": ["demo"], "red_check": False}, use_holdouts=True)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


class TheTreesARewriteIsJudgedOn(unittest.TestCase):
    """`nodes.rewritten`: which tree a corrected scenario must fail on, how that tree is set up, and what a run there that never reached an
    assertion counts as (2026-12-18: a change run compares with the owner's project as it was, as its own base run does)."""

    STORED = {"id": "US-1.1", "cmd": "./app hi", "files": {"in.txt": "a"}, "expect": {"exit_code": 0, "stdout_contains": ["hi"]}}

    def judge(self, state: dict, results: list[dict], new: dict | None = None, triage: bool = False):
        calls: list[tuple[str, str | None]] = []
        new = new or {"id": "US-1.1"}

        def run(ctx, st, tree, scenarios, plain=False, setup_from=None):
            calls.append((tree, setup_from))
            return [results[len(calls) - 1]]

        entry: dict = {"triage": True} if triage else {}
        with mock.patch.object(nodes, "run_scenarios", run), mock.patch.object(nodes.dp, "corrected", lambda old, raw, **k: (new, None)), \
                mock.patch.object(nodes, "head_prd_text", lambda ctx: ""), \
                mock.patch.object(nodes, "discriminating_tree", lambda ctx, st: "t" * 40), mock.patch.object(nodes.gitops, "head_tree", lambda ws: "h" * 40), \
                mock.patch.object(nodes.dp, "digest", lambda new: "d"):
            return nodes.rewritten(mock.Mock(), state, entry, self.STORED, {}, False), entry, calls

    def test_in_a_change_run_a_rewrite_that_could_not_run_on_the_owners_project_is_refused(self):
        ok, entry, calls = self.judge({"change": {"base_tree": "b" * 40, "target_tree": "t" * 40}}, [{"ok": False, "inconclusive": True}])
        self.assertFalse(ok)
        self.assertIn("could not be judged", entry["refused"])
        self.assertEqual(calls, [("t" * 40, "b" * 40)])   # the owner's tree, set up with the survey's command; HEAD is never reached

    def test_in_a_change_run_a_rewrite_that_fails_there_and_passes_now_is_taken(self):
        ok, entry, calls = self.judge({"change": {"base_tree": "b" * 40}}, [{"ok": False, "inconclusive": False}, {"ok": True}])
        self.assertTrue(ok, entry)
        self.assertEqual(calls[1], ("h" * 40, None))

    def test_in_a_build_a_rewrite_that_could_not_run_on_the_skeleton_is_refused_as_in_a_change_run(self):
        ok, entry, calls = self.judge({}, [{"ok": False, "inconclusive": True}, {"ok": True}])   # 126, 127 or a timeout there: no assertion was reached
        self.assertFalse(ok)
        self.assertIn("could not be judged on the tree that lacks the behaviour", entry["refused"])
        self.assertEqual(calls, [("t" * 40, None)])   # HEAD is never reached

    def test_in_a_build_a_correction_of_the_fixtures_alone_that_could_not_run_on_the_skeleton_goes_on_to_head(self):
        # 2026-12-19: the scaffold may lack the program and a build's scenarios are never run there when stored; a correction that only renames the
        # fixtures (`nodes.renaming`) gives the program what the stored check gave it and discriminates no worse. 2026-12-20: only a renaming, no longer
        # any change of the fixtures or stdin (a renamed file the command still reads under its old name, a swapped content, an easier input)
        fixtures = {**self.STORED, "files": {"input.txt": "a"}}
        ok, entry, calls = self.judge({}, [{"ok": False, "inconclusive": True}, {"ok": True}], new=fixtures)
        self.assertTrue(ok, entry)
        self.assertEqual(calls, [("t" * 40, None), ("h" * 40, None)])
        for what, changed in (("cmd", {**fixtures, "cmd": "./app hi --x"}), ("expect", {**fixtures, "expect": {"exit_code": 0, "stdout_contains": ["hi", "x"]}}),
                              ("content", {**self.STORED, "files": {"in.txt": "b"}}), ("stdin", {**fixtures, "stdin": "a\n"})):
            with self.subTest(changed=what):
                ok, entry, calls = self.judge({}, [{"ok": False, "inconclusive": True}, {"ok": True}], new=changed)
                self.assertFalse(ok)
                self.assertIn("could not be judged", entry["refused"])
                self.assertEqual(len(calls), 1)

    def test_on_the_triage_road_even_a_renaming_needs_a_conclusive_failure_on_the_skeleton(self):
        ok, entry, calls = self.judge({}, [{"ok": False, "inconclusive": True}, {"ok": True}], new={**self.STORED, "files": {"input.txt": "a"}}, triage=True)
        self.assertFalse(ok)
        self.assertIn("could not be judged", entry["refused"])
        self.assertEqual(len(calls), 1)

    def test_in_a_change_run_a_correction_of_the_fixtures_alone_that_could_not_run_on_the_owners_project_is_still_refused(self):
        ok, entry, calls = self.judge({"change": {"base_tree": "b" * 40, "target_tree": "t" * 40}}, [{"ok": False, "inconclusive": True}, {"ok": True}],
                                      new={**self.STORED, "files": {"input.txt": "a"}})
        self.assertFalse(ok)
        self.assertIn("could not be judged", entry["refused"])

    def test_in_a_build_a_rewrite_that_fails_an_assertion_on_the_skeleton_and_passes_now_is_taken(self):
        ok, entry, calls = self.judge({}, [{"ok": False, "inconclusive": False}, {"ok": True}])
        self.assertTrue(ok, entry)
        self.assertEqual(calls, [("t" * 40, None), ("h" * 40, None)])

    def test_the_tree_of_a_change_run_is_the_owners_and_an_older_state_falls_back(self):
        ctx = mock.Mock()
        with mock.patch.object(nodes.gitops, "git", lambda ws, *a, **k: a[-1].split("^")[0]):
            self.assertEqual(nodes.discriminating_tree(ctx, {"change": {"base_tree": "b" * 40, "target_tree": "a" * 40}}), "a" * 40)
            self.assertEqual(nodes.discriminating_tree(ctx, {"change": {"base_tree": "b" * 40}}), "b" * 40)
            self.assertEqual(nodes.discriminating_tree(ctx, {"holdout_tree": "c" * 40}), "c" * 40)


if __name__ == "__main__":
    unittest.main()


def probing(*probes, then=None):
    """An arbiter that asks for `probes` in its first answer (no verdicts yet) and gives `then(prompt)` when it is asked again with what they printed."""
    def arbiter(ws, n, llm):
        prompt = llm.prompts[-1][1]
        if "What your probes printed" not in prompt:
            return {"verdicts": [], "probes": [dict(x) for x in probes]}
        return {"verdicts": [copy.deepcopy(r) for r in (then(prompt) if then else [row()])]}
    return arbiter


class Probes(tf.Base):
    """The arbiter may ask for up to three probes in its first answer: scenario-shaped commands the orchestrator runs on HEAD, as it runs a hidden scenario, and
    shows it what each printed in a second ask of the same arbitration. The wall holds: the commands and their output stay with the record beside the store."""
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    build = Arbitration.build
    store = Arbitration.store
    stored = Arbitration.stored
    report = Arbitration.report
    events = Arbitration.events
    implement = Arbitration.implement
    arbiter_sees = None

    def run_it(self, *probes, then=None, **cfg):
        arb = probing(*probes, then=then)
        return self.build(arbiter=lambda ws, n: arb(ws, n, self.llm), **cfg)

    def arbiter_prompts(self):
        return [p for n, p in self.llm.prompts if n == "holdout_arbiter"]

    def test_probes_run_on_head_are_shown_in_a_second_ask_and_the_verdict_after_them_stands(self):
        state = self.run_it({"id": "US-2.3", "cmd": "cat app.txt"})
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)
        second = self.arbiter_prompts()[1]
        self.assertIn("What your probes printed", second)
        self.assertIn("hello", second.split("What your probes printed")[1])                   # what `cat app.txt` printed on HEAD
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])   # one arbitration, not two
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(state["holdout"]["probes_run"], 1)

    def test_no_probes_asked_is_one_ask_as_before(self):
        state = self.build(arbiter=answering(row()))
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertNotIn("probes_run", state["holdout"])
        self.assertNotIn("What your probes printed", self.arbiter_prompts()[0])

    def test_at_most_three_probes_run_and_an_invalid_one_is_shown_as_not_run_with_the_mechanical_reason(self):
        probes = [{"id": "US-2.3", "cmd": "echo one"}, {"id": "US-2.3", "cmd": "[[ -n x ]] && echo two"}, {"id": "US-2.3", "cmd": "echo three"},
                  {"id": "US-2.3", "cmd": "echo four"}]
        state = self.run_it(*probes)
        second = self.arbiter_prompts()[1].split("What your probes printed")[1]
        self.assertIn("one", second)
        self.assertIn("not run", second)
        self.assertIn("three", second)
        self.assertNotIn("four", second)
        self.assertEqual(state["holdout"]["probes_run"], 2)       # the invalid one did not run

    def test_a_probe_that_times_out_is_shown_as_timed_out_and_the_arbitration_goes_on(self):
        state = self.run_it({"id": "US-2.3", "cmd": "sleep 5; echo LATE"}, holdout_scenario_timeout_s=1)
        second = self.arbiter_prompts()[1].split("What your probes printed")[1]
        self.assertIn("timed out after 1s", second)
        self.assertEqual(second.count("LATE"), 1)    # in the command, not in what it printed
        self.assertEqual(state["holdout"]["arbitrated"][0]["verdict"], "scenario")

    def test_a_probe_gets_the_scenarios_fixture_files_and_stdin(self):
        self.run_it({"id": "US-2.3", "cmd": "cat in.txt; cat; echo $HOLDOUT_TMP | grep -c holdout", "stdin": "FROM-STDIN\n", "files": {"in.txt": "FIXTURE\n"}})
        second = self.arbiter_prompts()[1].split("What your probes printed")[1]
        for want in ("FIXTURE", "FROM-STDIN"):
            self.assertIn(want, second)

    def test_the_probes_and_their_output_stay_in_the_store_and_the_state_and_events_get_counts_only(self):
        state = self.run_it({"id": "US-2.3", "cmd": f"cat app.txt; echo {MARK}"})
        kept = json.loads((self.store / "probes.json").read_text())
        self.assertIn(MARK, json.dumps(kept))
        self.assertIn("hello", json.dumps(kept))
        for text in (json.dumps(state), self.report(), json.dumps(self.events())):
            self.assertNotIn(MARK, text)
        self.assertIn("1 probe(s) run", self.report())
        ev = [e for e in self.events() if e["kind"] == "holdout_probed"]
        self.assertEqual([(e["count"]) for e in ev], [1])

    def test_a_budget_that_cannot_pay_the_second_ask_leaves_the_first_answer_alone(self):
        with mock.patch.object(nodes, "budget_short", side_effect=lambda ctx, st, est: (0.0, est) if self.llm.calls.count("holdout_arbiter") else None):
            state = self.run_it({"id": "US-2.3", "cmd": "cat app.txt"})
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)
        self.assertEqual(self.stored()["US-2.3"]["expect"], WRONG["expect"])
        self.assertNotIn("probes_run", state["holdout"])

    def test_the_arbiter_is_told_what_probes_are_for(self):
        self.build(arbiter=answering(row()))
        flat = " ".join(self.arbiter_prompts()[0].split())
        self.assertIn("up to three `probes`", flat)
        self.assertIn("the PRD's own example for the criterion, word for word", flat)
        self.assertIn("how the program is called", flat)


def shared_scenario(i: int, fixed: bool = False) -> dict:
    """One of eight checks that call the program the same wrong way: they expect `goodbye`, and the PRD (and the build) say `hello`."""
    return {"id": f"US-1.{i}", "title": f"criterion US-1.{i}", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": ["hello" if fixed else "goodbye"]}}


GOOD_B = {"id": "US-9.9", "title": "criterion US-9.9", "cmd": "echo ok", "expect": {"exit_code": 0}}
EIGHT = [shared_scenario(i) for i in range(1, 9)]


def pass_answer(prompt: str, *, shared=True, probes=(), fixes=None, only_first=False, then=None, step="expect.stdout_contains", words="prints hello"):
    """The answer of a shared-cause pass to its prompt (the pass's prompt has its own title): the first ask gives `probes` when there are some."""
    if probes and "What your probes printed" not in prompt:
        return {"probes": [dict(x) for x in probes]}
    ids = [f"US-1.{i}" for i in range(1, 9)]
    fixes = fixes or {}
    return {"shared": shared, "reason": f"every check calls the program with `cat app.txt` and expects goodbye, the PRD says hello {MARK}",
            "corrections": [{"id": i, "step": step, "prd_words": words, "scenario": fixes.get(i, shared_scenario(int(i[-1]), fixed=True))}
                            for i in ids] if shared else []}


def sharing(**kw):
    """An arbiter that answers a shared-cause pass as `pass_answer` says, and a single arbitration (it should not be asked) with `code`."""
    def arbiter(ws, n, llm):
        prompt = llm.prompts[-1][1]
        if "do many failing hidden checks share one mistake" in prompt:
            return pass_answer(prompt, **kw)
        return {"verdicts": [row(i, "code") for i in ("US-1.1",)]}
    return arbiter


def face_shared(i: int, fixed: bool = False) -> dict:
    """One of eight checks that supply their fixture under another name than their helper reads (`wrong_on_its_face`), with ids `US-1.<i>`: corrected by renaming it."""
    return {"id": f"US-1.{i}", "title": f"criterion US-1.{i}", "cmd": f"sh \"$HOLDOUT_TMP/check.sh\" && echo {MARK} >&2",
            "files": {"check.sh": "cat app.txt >/dev/null && cat \"$HOLDOUT_TMP/1.out\"\n", "1.out" if fixed else "q1.out": "hello\n"},
            "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}


FACE8 = [face_shared(i) for i in range(1, 9)]
FACE_FIXES = {f"US-1.{i}": face_shared(i, fixed=True) for i in range(1, 9)}


class SharedCause(tf.Base):
    """More failing hidden checks than the grouping bound, and a sign that the build may be right: one arbiter session sees all of them and says whether they share a mistake
    that lies in the scenarios. Each correction is checked as a single rewrite is, so a wrong claim corrects nothing."""
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True

    build = Arbitration.build
    store = Arbitration.store
    stored = Arbitration.stored
    report = Arbitration.report
    events = Arbitration.events
    issues_for = Arbitration.issues_for
    implement_first = Arbitration.implement
    arbiter_sees = None

    def implement(self, ws, n):
        return self.implement_first(ws, n)

    def run_it(self, review=None, rounds=2, scenarios=None, arbiter=None, prd=prd_hello, **kw):
        arb = arbiter or sharing(**kw)
        return self.build(review=review or disputing("US-1.1"), arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=scenarios or [GOOD_B, *EIGHT], rounds=rounds, prd=prd)

    def pass_prompts(self):
        return [p for n, p in self.llm.prompts if n == "holdout_arbiter" and "do many failing hidden checks share one mistake" in p]

    def test_a_shared_mistake_is_corrected_in_every_scenario_and_the_next_run_of_the_checks_passes_and_the_build_is_complete(self):
        state = self.run_it(probes=[{"id": "US-1.1", "cmd": "cat app.txt"}])
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(len(self.pass_prompts()), 2)                       # the pass: its first ask and the second with what the probe printed
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)        # no single arbitration beside it
        self.assertIn("hello", self.pass_prompts()[1].split("What your probes printed")[1])      # the probe ran on HEAD
        stored = self.stored()
        for i in range(1, 9):
            self.assertEqual(stored[f"US-1.{i}"]["expect"], {"exit_code": 0, "stdout_contains": ["hello"]})
        self.assertEqual(state["holdout"]["failing"], [])
        rec = state["holdout"]["shared_passes"]
        self.assertEqual([(p["round"], p["verdict"], p["shown"], len(p["corrected"]), p["refused"]) for p in rec], [(1, "shared", 8, 8, {})])
        self.assertEqual(state["holdout"]["probes_run"], 1)
        self.assertEqual(len([a for a in state["holdout"]["arbitrated"] if a.get("shared")]), 8)
        self.assertIn("rewritten by the shared-cause pass and now passing", self.report())
        self.assertIn("shared-cause pass (round 1): 8 failing check(s)", self.report())
        ev = [e for e in self.events() if e["kind"] == "holdout_shared"]
        self.assertEqual([(e["shown"], e["verdict"], e["corrected"], e["refused"]) for e in ev], [(8, "shared", 8, 0)])
        for text in (json.dumps(state), self.report(), json.dumps(self.events())):
            self.assertNotIn(MARK, text)                                       # the arbiter's reasons stay beside the store

    def test_a_scenario_a_single_arbitration_answered_code_before_is_shown_to_the_pass_marked_and_corrected_and_both_records_stay(self):
        real = nodes.shared_cause_pass
        late = lambda ctx, state, store, rnd, *a, **k: (a[4], set()) if rnd == 1 else real(ctx, state, store, rnd, *a, **k)   # round 1: before the pass existed
        with mock.patch.object(nodes, "shared_cause_pass", side_effect=late):
            state = self.run_it(rounds=3)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        prompt = self.pass_prompts()[0]
        self.assertEqual(prompt.count("answered `code`"), 1)                                      # only US-1.1 had a single arbitration
        self.assertIn("An earlier arbitration of this scenario alone answered `code`", prompt.split("### Scenario US-1.1")[1].split("### Scenario US-1.2")[0])
        self.assertEqual(self.stored()["US-1.1"]["expect"]["stdout_contains"], ["hello"])
        rows = [(a["id"], a["verdict"], a["settled"], a.get("shared", False)) for a in state["holdout"]["arbitrated"] if a["id"] == "US-1.1"]
        self.assertEqual(rows, [("US-1.1", "code", False, False), ("US-1.1", "scenario", True, True)])   # the earlier code stays in the log
        self.assertIn("US-1.1: answered `code` when it was judged alone; the shared-cause pass then corrected it", self.report())

    def test_a_correction_that_also_passes_on_the_tree_lacking_the_behaviour_is_refused_and_its_check_still_fails(self):
        bad = {**shared_scenario(3, fixed=True), "cmd": "echo hello"}          # passes on the scaffold too: it checks nothing
        state = self.run_it(fixes={"US-1.3": bad})
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["goodbye"])
        self.assertEqual(self.stored()["US-1.4"]["expect"]["stdout_contains"], ["hello"])
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((len(rec["corrected"]), list(rec["refused"])), (7, ["US-1.3"]))
        self.assertIn("passes on the tree that lacks the behaviour", rec["refused"]["US-1.3"])
        self.assertIn("Refused (the check stands as it was): US-1.3", self.report())
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if "holdout scenario(s) fail: US-1.3" in r], state["partial_reasons"])

    BAD3 = {**shared_scenario(3, fixed=True), "cmd": "echo hello"}                       # passes on the scaffold: it checks nothing
    CONTROL3 = {**shared_scenario(3, fixed=True), "cmd": "echo hello && cat app.txt >&2",
                "expect": {"exit_code": 0, "stdout_contains": ["hello"], "stderr_contains": ["hello"]}}

    def run_again(self, second, disputed=("US-1.1",), single=None, rounds=2, **cfg):
        arb = sharing(fixes={"US-1.3": self.BAD3})

        def arbiter(ws, n):
            prompt = self.llm.prompts[-1][1]
            if "were run and refused" in prompt:
                return second(ws, n) if callable(second) else {"verdicts": [second]}
            if single is not None and "do many failing hidden checks share one mistake" not in prompt:
                return single(ws, n)
            return arb(ws, n, self.llm)
        return self.build(review=disputing(*disputed), arbiter=arbiter, scenarios=[GOOD_B, *EIGHT], rounds=rounds, **cfg)

    def asked_run(self):
        return len([1 for n, p in self.llm.prompts if n == "holdout_arbiter" and "were run and refused" in p])

    def test_the_after_run_re_ask_of_a_shared_cause_pass_runs_on_the_escalated_model_and_none_is_asked_before_a_run(self):
        self.cfg["models"] = {**self.cfg["models"], "holdout_arbiter": CHEAP}
        picks, real = [], nodes.arbiter_asked

        def spy(*a, **kw):
            picks.append(kw.get("pick", ""))
            return real(*a, **kw)
        with mock.patch.object(nodes, "arbiter_asked", side_effect=spy):
            state = self.run_again(row("US-1.3", scenario=self.CONTROL3), escalation={"implement": [CHEAP, STRONG]})
        self.assertEqual(picks, ["", STRONG])                                          # the pass, then its one after-run re-ask
        self.assertEqual(state["escalated_reasks"], [{"kind": "run_refused", "ids": ["US-1.3"], "count": 1, "model": STRONG}])

    def test_a_shared_correction_accepted_when_asked_once_more_counts_as_corrected(self):
        state = self.run_again(row("US-1.3", scenario=self.CONTROL3))
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((len(rec["corrected"]), rec["refused"]), (8, {}))
        self.assertEqual(self.stored()["US-1.3"]["expect"], self.CONTROL3["expect"])
        self.assertEqual([e["refused"] for e in dp.read_log(self.store) if e["id"] == "US-1.3"], [""])
        ev = [e for e in self.events() if e["kind"] == "holdout_shared"]
        self.assertEqual([(e["corrected"], e["refused"]) for e in ev], [(8, 0)])

    def test_a_shared_correction_still_refused_after_the_second_ask_leaves_the_scenario_failing(self):
        state = self.run_again(row("US-1.3", scenario={**self.CONTROL3, "cmd": "echo hello && echo hello >&2"}))
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((len(rec["corrected"]), list(rec["refused"])), (7, ["US-1.3"]))
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["goodbye"])
        self.assertEqual(self.asked_run(), 1)
        self.assertEqual(dp.read_shared(self.store)["reasked"], ["US-1.3"])               # ids only, kept though the entry is dropped

    def test_a_scenario_asked_once_more_by_the_shared_pass_is_not_asked_again_by_the_single_arbitration(self):
        weak_again = lambda ws, n: {"verdicts": [row("US-1.3", scenario=self.BAD3)]}      # noqa: E731
        state = self.run_again(weak_again, disputed=("US-1.1", "US-1.3"), single=weak_again)
        self.assertEqual(singles(self) - self.asked_run(), 1)                                # the disputed scenario was arbitrated singly after the pass
        self.assertEqual(self.asked_run(), 1)                                               # but not asked again
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["goodbye"])
        self.assertEqual(state["outcome"], "partial")

    def test_a_kill_inside_the_second_ask_of_the_pass_leaves_no_ruling_and_the_disputed_scenario_is_arbitrated_singly(self):
        single = lambda ws, n: {"verdicts": [row("US-1.3", scenario=shared_scenario(3, fixed=True))]}   # noqa: E731

        def killed(ws, n):
            raise Killed
        with self.assertRaises(Killed):
            self.run_again(killed, disputed=("US-1.1", "US-1.3"), single=single)
        on_disk = json.loads((self.ws / ".factory/state.json").read_text())
        on_disk["node"] = "review"
        final, self.ctx_ = self.run_factory(self.llm, state=on_disk, max_review_rounds=2)
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["hello"])     # the single arbitration took it
        self.assertEqual(self.asked_run(), 1)
        self.assertEqual(singles(self) - self.asked_run(), 1)
        self.assertEqual(final["outcome"], "complete", final.get("partial_reasons"))

    def test_a_stopped_service_in_the_run_of_the_second_answer_leaves_no_ruling_either(self):
        real = nodes.rewritten
        fired = []

        def rewritten(ctx, state, entry, old, raw, plain):
            if any("were run and refused" in p for _, p in self.llm.prompts) and not fired:
                fired.append(1)
                raise nodes.sandbox_mod.EnvironmentFailed("the machine stopped")
            return real(ctx, state, entry, old, raw, plain)
        single = lambda ws, n: {"verdicts": [row("US-1.3", scenario=shared_scenario(3, fixed=True))]}   # noqa: E731
        with mock.patch.object(nodes, "rewritten", rewritten):
            try:
                state = self.run_again(row("US-1.3", scenario=self.CONTROL3), disputed=("US-1.1", "US-1.3"), single=single)
            except nodes.sandbox_mod.EnvironmentFailed:
                state = None
        self.assertEqual(fired, [1])
        if state is None:   # the run stopped: what a later run reads is what the record says
            on_disk = json.loads((self.ws / ".factory/state.json").read_text())
            on_disk["node"] = "review"
            state, self.ctx_ = self.run_factory(self.llm, state=on_disk, max_review_rounds=2)
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["hello"])     # the single arbitration took it: no refused entry ruled it out
        self.assertNotEqual(state["node"], "failed", state.get("failure"))

    def test_a_correction_that_drops_an_expectation_is_refused_by_the_same_floor_and_its_check_still_fails(self):
        weak = {**shared_scenario(3, fixed=True), "expect": {"stdout_contains": ["hello"]}}       # the exit code dropped, the step names stdout_contains only
        state = self.run_it(fixes={"US-1.3": weak})
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((len(rec["corrected"]), list(rec["refused"])), (7, ["US-1.3"]))
        self.assertIn("drops `expect.exit_code`, which its `step` does not name", rec["refused"]["US-1.3"])
        self.assertEqual(self.stored()["US-1.3"]["expect"]["stdout_contains"], ["goodbye"])
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue([r for r in state["partial_reasons"] if "holdout scenario(s) fail: US-1.3" in r], state["partial_reasons"])

    # ---- asked before any fix issue: most of the checks fail together on a green build, nobody disputed anything

    QUIET = staticmethod(lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []})

    def issue_names(self):
        return [p.name for p, _ in tf.list_issues(self.ws) if "fail-together" in p.name or "holdout-scenario" in p.name]

    def test_most_checks_failing_together_on_a_green_build_go_to_the_shared_pass_before_any_fix_issue_and_a_fixture_correction_files_none(self):
        state = self.run_it(review=self.QUIET, rounds=3, scenarios=[GOOD_B, *FACE8], fixes=FACE_FIXES, step="files")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.issue_names(), [])                              # no fix issue was ever filed
        self.assertEqual(state["review_rounds"], 1)
        rec = state["holdout"]["shared_passes"]
        self.assertEqual([(p["round"], p["verdict"], len(p["corrected"]), p["first"]) for p in rec], [(1, "shared", 8, True)])
        self.assertEqual(dp.read_shared(self.store)["passes"][0]["ids"], [f"US-1.{i}" for i in range(1, 9)])   # the ids whose corrections it took
        ev = [e for e in self.events() if e["kind"] == "holdout_shared"]
        self.assertEqual([(e["shown"], e["verdict"], e["first"]) for e in ev], [(8, "shared", True)])
        for text in (json.dumps(state), self.report(), json.dumps(self.events())):
            self.assertNotIn(MARK, text)

    def test_a_first_pass_does_not_take_a_correction_that_changes_what_is_expected_a_build_that_misreads_the_prd_is_not_complete_and_its_checks_stay(self):
        """The reviewer's mirror: the PRD says goodbye, the build prints hello, eight right checks expect goodbye. The first pass (wrongly) rules `shared` and gives corrections
        that expect hello: not taken before a fix was tried, so the checks stay as stored and are filed in the fix issue."""
        calls = []

        def arbiter(ws, n, llm):
            prompt = llm.prompts[-1][1]
            if SHARED_TITLE not in prompt:
                return {"verdicts": []}
            calls.append(1)
            if len(calls) > 1:   # any later look at them says the build is wrong
                return pass_answer(prompt, shared=False)
            return pass_answer(prompt, words="The program prints")
        state = self.run_it(review=self.QUIET, rounds=3, arbiter=arbiter, prd=prd_bye)
        self.assertNotEqual(state["outcome"], "complete")
        self.assertEqual({sc["expect"]["stdout_contains"][0] for sc in self.stored().values() if sc["id"].startswith("US-1.")}, {"goodbye"})
        self.assertTrue([n for n in self.issue_names() if "fail-together" in n])           # filed in the fix issue of round 1
        first = state["holdout"]["shared_passes"][0]
        self.assertEqual((first["first"], first["verdict"], first["corrected"], len(first["refused"])), (True, "shared", [], 8))
        self.assertEqual(first["ids"], [])                                                  # it took none: it bars none

    def test_a_first_pass_that_answers_code_bars_nothing_the_checks_reach_the_after_fix_road_and_the_later_pass(self):
        state = self.run_it(review=self.QUIET, rounds=3, shared=False)
        self.assertTrue([n for n in self.issue_names() if "fail-together" in n])
        self.assertEqual(len(self.pass_prompts()), 2)                          # round 2: the fix was tried and the checks still fail: a pass of the dispute road shows them again
        self.assertEqual([(p["round"], p["verdict"], p["first"]) for p in state["holdout"]["shared_passes"]], [(1, "code", True), (2, "code", False)])
        self.assertEqual(dp.read_shared(self.store)["passes"][0]["ids"], [])
        self.assertEqual(state["holdout"]["shared_code"], [f"US-1.{i}" for i in range(1, 9)])   # only the second pass wrote them

    def test_the_first_pass_is_made_once_a_run_and_has_a_count_of_its_own(self):
        def p(r, first):
            return {"round": r, "verdict": "code", "shown": 1, "also": [], "corrected": [], "refused": {}, "probes": 0, "ids": [], "first": first}
        kept = dp.kept_passes([p(1, True), p(2, False), p(3, False), p(4, False), p(5, True)])
        self.assertEqual([(x["round"], x["first"]) for x in kept], [(1, True), (2, False), (3, False)])
        state = self.run_it(review=self.QUIET, rounds=4, shared=True, scenarios=[GOOD_B, *FACE8], fixes={i: {**FACE_FIXES[i], "cmd": "echo hello"} for i in FACE_FIXES}, step="files")   # every correction refused
        self.assertEqual(len([x for x in state["holdout"]["shared_passes"] if x["first"]]), 1)
        self.assertEqual(dp.read_shared(self.store)["passes"][0]["ids"], [])       # refused: nothing barred
        self.assertEqual(dp.read_shared(None), {"passes": [], "code": [], "reasked": []})
        (self.store / dp.SHARED).write_text(json.dumps({"passes": [{"round": 1, "verdict": "code", "shown": 3}], "code": []}))
        self.assertEqual((dp.read_shared(self.store)["passes"][0]["ids"], dp.read_shared(self.store)["passes"][0]["first"]), ([], False))

    def test_the_pass_is_priced_with_the_fix_issues_a_code_ruling_would_file_one_for_each_story(self):
        two = [GOOD_B, *[{**shared_scenario(i), "id": f"US-{1 + i // 5}.{i}", "title": f"criterion US-{1 + i // 5}.{i}"} for i in range(1, 9)]]
        real_estimate = nodes.work_estimate
        asked = []

        def estimate(ctx, state, *a, **k):
            if k.get("arbitrations") == 2:
                asked.append(k)
            return real_estimate(ctx, state, *a, **k)
        arb = sharing(shared=False)
        with mock.patch.object(nodes, "work_estimate", estimate):
            self.build(review=self.QUIET, arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=two, rounds=2)
        self.assertEqual(asked[0], {"fixes": 2, "arbitrations": 2})

    def test_a_build_that_is_half_done_is_not_asked_before_the_fix_issues(self):
        passing = [{"id": f"US-3.{i}", "title": f"criterion US-3.{i}", "cmd": "echo ok", "expect": {"exit_code": 0}} for i in range(1, 10)]
        arb = sharing()
        self.build(review=self.QUIET, arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=[*passing, *EIGHT], rounds=1)
        self.assertEqual(len(self.pass_prompts()), 0)
        arb = sharing()
        self.build(review=self.QUIET, arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=[GOOD_B, *EIGHT[:5]], rounds=1)   # five fail: filed one by one as ever
        self.assertEqual(len(self.pass_prompts()), 0)

    def test_the_rule_is_the_threshold_of_the_pass_and_most_of_the_checks_run_on_a_green_gate(self):
        self.assertTrue(nodes.failing_together([f"c{i}" for i in range(6)], 11, True))
        self.assertFalse(nodes.failing_together([f"c{i}" for i in range(6)], 12, True))        # exactly half is not most
        self.assertFalse(nodes.failing_together([f"c{i}" for i in range(5)], 5, True))         # the bound of one by one
        self.assertFalse(nodes.failing_together([f"c{i}" for i in range(9)], 9, False))        # the gate is red: the build is unfinished

    def test_the_budget_guard_prices_the_pass_with_its_fix_issue_and_a_short_budget_files_the_issues_as_today(self):
        real_estimate, real_short = nodes.work_estimate, nodes.budget_short
        asked = []

        def estimate(ctx, state, *a, **k):
            if k.get("arbitrations") == 2:
                asked.append(k)
                return 123456.0
            return real_estimate(ctx, state, *a, **k)
        short = lambda ctx, state, est: (1.0, 0.0) if est == 123456.0 else real_short(ctx, state, est)   # noqa: E731
        with mock.patch.object(nodes, "work_estimate", estimate), mock.patch.object(nodes, "budget_short", short):
            state = self.run_it(review=self.QUIET, rounds=2)
        self.assertEqual(asked[0], {"fixes": 1, "arbitrations": 2})
        self.assertEqual(len(self.pass_prompts()), 0)
        self.assertTrue([n for n in self.issue_names() if "fail-together" in n])
        self.assertEqual(state["holdout"].get("shared_passes", []), [])

    def test_a_pass_that_answers_code_changes_nothing_and_the_grouped_issues_are_filed_as_today(self):
        state = self.run_it(shared=False)
        self.assertEqual(len(self.pass_prompts()), 1)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 1)           # not arbitrated singly either
        self.assertEqual({sc["expect"]["stdout_contains"][0] for sc in self.stored().values() if sc["id"].startswith("US-1.")}, {"goodbye"})
        self.assertEqual(state["holdout"]["shared_passes"][0]["verdict"], "code")
        self.assertTrue([p for p, _ in tf.list_issues(self.ws) if "hidden-checks-fail-together" in p.name])
        self.assertIn("found no mistake shared by the checks", self.report())
        self.assertEqual(state["outcome"], "partial")

    def test_no_sign_that_the_build_may_be_right_is_no_pass(self):
        """A build half done: some of the checks fail, not most of them, and nobody disputed any: no pass (the ones that do not fail make the build look unfinished)."""
        quiet = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []}
        arb = sharing()
        passing = [{"id": f"US-3.{i}", "title": f"criterion US-3.{i}", "cmd": "echo ok", "expect": {"exit_code": 0}} for i in range(1, 10)]
        self.build(review=quiet, arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=[*passing, *EIGHT], rounds=1)   # 8 fail of 17: not most of them
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 0)

    def test_five_failing_checks_or_fewer_are_no_pass(self):
        arb = sharing()
        self.build(review=disputing("US-1.1"), arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=[GOOD_B, *EIGHT[:5]], rounds=1)
        self.assertEqual(len(self.pass_prompts()), 0)

    def test_a_fix_that_was_tried_in_the_round_before_is_a_sign_when_nobody_disputed(self):
        gave_up = AfterAFix.GAVE_UP

        def implement(ws, n):
            if n <= 2:
                return self.implement_first(ws, n)
            tf.add_test(ws, f"try{n}")
            return {"done": False, "summary": gave_up}
        self.implement = implement
        quiet = lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []}
        with mock.patch.object(nodes, "failing_together", return_value=False):   # the road before any fix issue is not the one this test is about
            state = self.run_it(review=quiet, rounds=3)
        self.assertEqual(len(self.pass_prompts()), 1)
        self.assertEqual([p["round"] for p in state["holdout"]["shared_passes"]], [2])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_the_pass_is_made_once_a_round_and_twice_a_run_at_most(self):
        state = self.run_it(shared=False, rounds=4)
        self.assertLessEqual(len(self.pass_prompts()), 1)                      # the ids it judged are not shown again
        self.assertLessEqual(len(state["holdout"]["shared_passes"]), 2)

    def test_the_shown_scenarios_are_bounded_and_the_rest_are_named_as_also_failing(self):
        many = [shared_scenario(i) for i in range(1, 9)]
        with mock.patch.object(nodes, "MAX_SHARED_SHOWN", 6):
            arb = sharing(shared=False)
            state = self.build(review=disputing("US-1.1"), arbiter=lambda ws, n: arb(ws, n, self.llm), scenarios=[GOOD_B, *many], rounds=1)
        prompt = self.pass_prompts()[0]
        self.assertIn("### Scenario US-1.6", prompt)
        self.assertNotIn("### Scenario US-1.7", prompt)
        self.assertIn("US-1.7, US-1.8", prompt)
        self.assertEqual((state["holdout"]["shared_passes"][0]["shown"], state["holdout"]["shared_passes"][0]["also"]), (6, ["US-1.7", "US-1.8"]))


def wrong_on_its_face(i: int, fixed: bool = False, **expect) -> dict:
    """A hidden check whose helper reads `1.out` while the check supplies `q1.out` (the shape of a real build's failing checks): wrong on its face, and
    corrected by renaming the fixture alone. The helper needs the build's `app.txt`, so the corrected check still fails on the scaffold."""
    return {"id": f"US-3.{i}", "title": f"criterion US-3.{i}", "cmd": f"sh \"$HOLDOUT_TMP/check.sh\" && echo {MARK} >&2",
            "files": {"check.sh": "cat app.txt >/dev/null && cat \"$HOLDOUT_TMP/1.out\"\n", "1.out" if fixed else "q1.out": "hello\n"},
            "expect": expect or {"exit_code": 0, "stdout_contains": ["hello"]}}


FACE = [wrong_on_its_face(i) for i in range(1, 6)]


def face_row(i: int, verdict: str = "scenario", **extra) -> dict:
    out = {"id": f"US-3.{i}", "verdict": verdict, "reason": f"the helper reads 1.out {MARK}"}
    if verdict == "scenario":
        out.update(step="files", prd_words="The program prints hello", scenario=wrong_on_its_face(i, fixed=True))
    return {**out, **extra}


class Triage(tf.Base):
    """2026-12-19: failing hidden checks that no finding explains and nobody disputed are judged by the arbiter once, BEFORE their fix issues are filed
    (`nodes.triage_failing`). A correction that keeps every expectation as stored settles the check with no fix tried; anything else is filed as ever."""

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.cfg["holdout_triage"] = True

    build = Arbitration.build
    store = Arbitration.store
    stored = Arbitration.stored
    report = Arbitration.report
    events = Arbitration.events
    implement = Arbitration.implement
    arbiter_sees = None
    quiet = staticmethod(lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []})

    def run_it(self, arbiter, scenarios=None, rounds=2, **cfg):
        return self.build(review=self.quiet, arbiter=arbiter, scenarios=scenarios or [GOOD, *FACE], rounds=rounds, **cfg)

    def fix_issues(self) -> list[str]:
        return sorted(p.name for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name)

    def arbiter_calls(self) -> int:
        return self.llm.calls.count("holdout_arbiter")

    def test_five_checks_wrong_on_their_face_are_settled_before_any_fix_and_no_fix_issue_is_filed(self):
        state = self.run_it(answering(*(face_row(i) for i in range(1, 6))))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.fix_issues(), [])
        self.assertEqual(self.llm.calls.count("implement"), 2)                # the two planned issues: no fix was tried
        self.assertEqual(self.arbiter_calls(), 1)                             # one session for the five
        self.assertEqual(state["holdout"]["failing"], [])
        self.assertEqual([(a["id"], a["verdict"], a["settled"], a.get("triage")) for a in state["holdout"]["arbitrated"]],
                         [(f"US-3.{i}", "scenario", True, True) for i in range(1, 6)])
        for i in range(1, 6):
            self.assertIn(f"- US-3.{i}: settled before any fix was tried", self.report())
            self.assertEqual(sorted(self.stored()[f"US-3.{i}"]["files"]), ["1.out", "check.sh"])
        ev = [e for e in self.events() if e["kind"] == "holdout_triaged"]
        self.assertEqual([(e["settled"], e["code"], e["held"], e["left"]) for e in ev], [(5, 0, 0, 0)])
        self.assertEqual([e for e in self.events() if e["kind"] == "holdout_arbitrated"], [])
        prompt = next(p for n, p in self.llm.prompts if n == "holdout_arbiter")
        self.assertIn("no fix has been tried for it yet", prompt)
        self.assertNotIn("The reviewer's reason and evidence", prompt)

    def test_the_wall_holds_for_a_triage(self):
        state = self.run_it(answering(face_row(1, "code"), *(face_row(i) for i in range(2, 6))))
        for f in self.ws.rglob("*"):
            if ".git" not in f.relative_to(self.ws).parts and f.is_file():
                self.assertNotIn(MARK, f.read_text(errors="replace"), str(f))
        self.assertNotIn(MARK, gitops.git(self.ws, "log", "--all", "-p"))
        for node, prompt in self.llm.prompts:
            if node not in ("holdout_arbiter", "holdout_support"):
                self.assertNotIn("q1.out", prompt, node)
        for text in (self.ctx_.state_path.read_text(), (self.ctx_.run_dir / "events.jsonl").read_text(), self.report()):
            self.assertNotIn(MARK, text)
            self.assertNotIn("q1.out", text)
        self.assertEqual(state["outcome"], "partial")

    def test_a_code_ruling_files_the_fix_issue_as_today_and_is_the_checks_one_ruling(self):
        state = self.run_it(answering(face_row(1, "code")), scenarios=[GOOD, FACE[0]], rounds=3)
        self.assertEqual(len(self.fix_issues()), 2)                          # round 1's, and round 2's after the fix did not take: as without triage
        self.assertEqual(self.arbiter_calls(), 1)                             # the after-fix road does not arbitrate it again
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-3.1", "verdict": "code", "settled": False, "triage": True}])
        self.assertEqual(self.stored()["US-3.1"]["cmd"], FACE[0]["cmd"])
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("- US-3.1: judged before any fix was tried; the arbiter found the code wrong", self.report())

    def test_a_correction_that_changes_what_is_expected_is_held_and_the_after_fix_arbitration_judges_it_once(self):
        weak = {**wrong_on_its_face(1, fixed=True), "expect": {"stdout_contains": ["hello"]}}          # the exit code dropped: a weakening
        def arbiter(ws, n):
            return {"verdicts": [face_row(1, scenario=weak, step="expect.exit_code")]}
        state = self.run_it(arbiter, scenarios=[GOOD, FACE[0]], rounds=4)
        # the triage (held: no second ask spent on it), then once after the fix with its one more ask on the floor's refusal; never again in rounds 3 and 4
        self.assertEqual(self.arbiter_calls(), 3)
        rows = [(a["verdict"], a["settled"], a.get("triage", False), a.get("deferred", False), a.get("after_fix", False)) for a in state["holdout"]["arbitrated"]]
        self.assertEqual(rows, [("scenario", False, True, True, False), ("scenario", False, False, False, True)])
        log = dp.read_log(self.store)
        self.assertEqual(log[0]["refused"], dp.TRIAGE_DEFERRED)
        self.assertIn("asserts less exactly on the exit status", log[1]["refused"])     # the floor, after the fix as ever
        self.assertGreaterEqual(len(self.fix_issues()), 2)
        self.assertEqual(self.stored()["US-3.1"]["expect"], FACE[0]["expect"])
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("- US-3.1: judged before any fix was tried; the arbiter's correction changed more than the names of its fixtures", self.report())
        self.assertEqual([e["held"] for e in self.events() if e["kind"] == "holdout_triaged"], [1])

    def test_a_held_correction_that_is_right_is_taken_after_the_fix_and_the_run_is_complete(self):
        right = {**wrong_on_its_face(1, fixed=True), "expect": {"exit_code": 0, "stdout_contains": ["hello"], "stderr_contains": [MARK]}}   # more, not less
        def arbiter(ws, n):
            return {"verdicts": [face_row(1, scenario=right, step="cmd and expect.stderr_contains")]}
        state = self.run_it(arbiter, scenarios=[GOOD, FACE[0]], rounds=3)
        self.assertEqual(self.arbiter_calls(), 2)
        self.assertEqual([(a["settled"], a.get("triage", False)) for a in state["holdout"]["arbitrated"]], [(False, True), (True, False)])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual([self.llm.calls.count("holdout_support"), [r["round"] for r in state["holdout"]["support"]]], [1, [2]])   # the triage held it and asked no reader; the arbitration after the fix reads it once

    def test_a_correction_that_changes_the_input_with_the_expectations_as_stored_is_held(self):
        # cmd reads the fixture; the stored one has the hard input and the correction an easy one: what is expected is as stored, but it is no harness fix
        stored = {"id": "US-3.1", "title": "criterion US-3.1", "cmd": "cat \"$HOLDOUT_TMP/in.txt\" app.txt", "files": {"in.txt": "goodbye\n"},
                  "expect": {"exit_code": 0, "stdout_contains": ["hello"], "stdout_not_contains": ["goodbye"]}}
        for easy in ({**stored, "files": {"in.txt": "hi\n"}}, {**stored, "stdin": "x\n"}):
            with self.subTest(changed=sorted(k for k in easy if easy[k] != stored.get(k))):
                self.setUp()
                state = self.run_it(answering(face_row(1, scenario=easy, step="files")), scenarios=[GOOD, stored], rounds=1 + 1)
                triaged = [a for a in state["holdout"]["arbitrated"] if a.get("triage")]
                self.assertEqual([(a["verdict"], a["settled"], a.get("deferred", False)) for a in triaged], [("scenario", False, True)])
                self.assertEqual(len(self.fix_issues()), 1)
                self.tearDown()
        kept = hs.validate({"scenarios": [stored]}, 1)["scenarios"][0]   # as the store keeps it
        self.assertTrue(nodes.triage_takes(kept, {**stored, "files": {"data/input.txt": "goodbye\n"}, "cmd": "cat \"$HOLDOUT_TMP/data/input.txt\" app.txt"}))   # a path, not the content
        self.assertFalse(nodes.triage_takes(kept, {**stored, "files": {"in.txt": "hi\n"}}))

    def test_a_correction_refused_twice_before_any_run_files_the_fix_issue_and_leaves_one_arbitration_after_it(self):
        def arbiter(ws, n):
            return {"verdicts": [face_row(1, prd_words="the PRD says app dot txt")]}        # never words of the PRD
        state = self.run_it(arbiter, scenarios=[GOOD, FACE[0]], rounds=3)
        self.assertEqual(self.arbiter_calls(), 3)                             # the triage, its one more ask, the arbitration after the fix (no second ask: once a run)
        log = dp.read_log(self.store)
        self.assertEqual([(e["triage"], e["reasked"], e["after_fix"]) for e in log], [(True, True, False), (False, False, True)])
        self.assertTrue(all("`prd_words`" in e["refused"] for e in log))
        self.assertGreaterEqual(len(self.fix_issues()), 1)
        self.assertEqual(state["outcome"], "partial")

    def test_mixed(self):
        weak = {**wrong_on_its_face(4, fixed=True), "expect": {"exit_code": 0, "stdout_contains": ["hel"]}}
        state = self.run_it(answering(face_row(1), face_row(2), face_row(3, "code"), face_row(4, scenario=weak, step="expect.stdout_contains")), rounds=2)
        got = [(a["id"], a["verdict"], a["settled"], a.get("deferred", False)) for a in state["holdout"]["arbitrated"] if a.get("triage")]
        self.assertEqual(got, [("US-3.1", "scenario", True, False), ("US-3.2", "scenario", True, False), ("US-3.3", "code", False, False),
                               ("US-3.4", "scenario", False, True), ("US-3.5", "none", False, False)])
        after = [(a["id"], a["verdict"], a["settled"]) for a in state["holdout"]["arbitrated"] if not a.get("triage")]
        self.assertEqual(after, [("US-3.4", "scenario", True), ("US-3.5", "none", False)])   # round 2, after the fix: the held one and the one with no answer, once each
        self.assertEqual(self.arbiter_calls(), 2)
        self.assertEqual([n.split("-fails")[0] for n in self.fix_issues()],
                         [f"{n:03d}-holdout-scenario-us-3-{i}" for n, i in ((3, 3), (4, 4), (5, 5))])
        ev = [e for e in self.events() if e["kind"] == "holdout_triaged"][0]
        self.assertEqual((ev["settled"], ev["code"], ev["held"], ev["left"]), (2, 1, 1, 1))
        self.assertIn("- US-3.5: judged before any fix was tried; the arbiter gave no usable answer", self.report())

    def test_no_triage_in_the_last_round(self):
        state = self.run_it(answering(*(face_row(i) for i in range(1, 6))), rounds=1)
        self.assertEqual(self.arbiter_calls(), 0)
        self.assertEqual(state["outcome"], "partial")

    def triaged(self) -> list:
        return [e for e in dp.read_log(self.store) if e["triage"]] + [e for e in self.events() if e["kind"] == "holdout_triaged"]

    def test_more_failing_checks_than_are_filed_one_by_one_are_not_triaged(self):
        self.run_it(answering(*(face_row(i) for i in range(1, 7))), scenarios=[GOOD, *FACE, wrong_on_its_face(6)])
        self.assertEqual(self.triaged(), [])

    def test_the_budget_guard_files_the_fix_issues_as_today(self):
        real = nodes.budget_short

        def short(ctx, state, need):   # the triage's price, and only it, cannot be paid
            return any(f.function == "triage_failing" for f in __import__("inspect").stack()) or real(ctx, state, need)
        with mock.patch.object(nodes, "budget_short", side_effect=short):
            self.run_it(answering(*(face_row(i) for i in range(1, 6))))
        self.assertEqual(self.triaged(), [])
        self.assertEqual(len(self.fix_issues()), 5)                           # round 1's, one each, as without triage

    def test_switched_off_the_run_is_the_run_without_triage(self):
        def outcome(on: bool, arbiter):
            self.setUp()
            self.cfg["holdout_triage"] = on
            state = self.run_it(arbiter)
            got = (state["outcome"], state["partial_reasons"], sorted(self.statuses().items()), self.llm.calls.count("implement"),
                   sorted((p.name, p.read_text()) for p, _ in tf.list_issues(self.ws)))
            calls = self.arbiter_calls()
            self.tearDown()
            return got, calls
        silent = lambda ws, n: {"verdicts": []}
        off, off_calls = outcome(False, silent)
        nothing, on_calls = outcome(True, silent)
        self.assertEqual((off_calls, on_calls), (1, 2))                         # off: the after-fix arbitration of round 2 only; on: the triage of round 1 before it
        self.assertEqual(off, nothing)                                          # an arbiter that says nothing leaves the run as with triage off
        self.assertEqual(len([n for n, _ in off[4] if "holdout-scenario" in n]), 5)


    def test_the_second_ask_of_a_triage_runs_on_the_escalated_model(self):
        self.cfg["models"] = {**self.cfg["models"], "holdout_arbiter": CHEAP}
        picks, real = [], nodes.arbiter_asked

        def spy(*a, **kw):
            picks.append(kw.get("pick", ""))
            return real(*a, **kw)

        def arbiter(ws, n):
            prompt = self.llm.prompts[-1][1]
            return {"verdicts": [face_row(1) if "Your corrected scenarios were refused" in prompt else face_row(1, prd_words="the PRD says hello")]}
        with mock.patch.object(nodes, "arbiter_asked", side_effect=spy):
            state = self.run_it(arbiter, scenarios=[GOOD, FACE[0]], escalation={"implement": [CHEAP, STRONG]})
        self.assertEqual(picks, ["", STRONG])                                          # the first ask is never escalated
        self.assertEqual(state["escalated_reasks"], [{"kind": "refused", "ids": ["US-3.1"], "count": 1, "model": STRONG}])
        self.assertTrue([a for a in state["holdout"]["arbitrated"] if a.get("triage")], state["holdout"]["arbitrated"])


class TriageRules(unittest.TestCase):
    """`nodes.triage_failing`'s bounds without a build: which checks it asks about and when it asks at all."""

    def setUp(self):
        import shutil
        import tempfile
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        hs.save(self.d, {"scenarios": [hs.validate({"scenarios": [sc]}, 1)["scenarios"][0] for sc in FACE], "uncovered": []})
        self.ctx = mock.Mock(holdout_store=self.d, cfg={"holdout_triage": True, "max_review_rounds": 4})
        self.results = [{"id": sc["id"], "ok": False, "why": "exit_code: got 1"} for sc in FACE]

    def asked(self, state=None, rnd=1, ids=None, entries=(), cfg=None):
        if entries:
            dp.write_log(self.d, list(entries))
        self.ctx.cfg.update(cfg or {})
        seen = []
        def arbitrated(ctx, state, store, rnd, todo, *a, **k):
            seen.append([d["id"] for d in todo])
            return [], set()
        with mock.patch.object(nodes, "arbitrated", arbitrated), mock.patch.object(nodes, "budget_short", lambda *a: False), \
                mock.patch.object(nodes, "work_estimate", lambda *a, **k: 0), mock.patch.object(nodes, "emit", lambda *a, **k: None):
            nodes.triage_failing(self.ctx, state or {}, rnd, ids or [sc["id"] for sc in FACE], self.results)
        return seen

    def test_the_failing_checks_of_a_round_are_asked_about_in_one_session(self):
        self.assertEqual(self.asked(), [[f"US-3.{i}" for i in range(1, 6)]])

    def test_switched_off_or_in_the_last_round_nothing_is_asked(self):
        self.assertEqual(self.asked(cfg={"holdout_triage": False}), [])
        self.ctx.cfg["holdout_triage"] = True
        self.assertEqual(self.asked(rnd=4), [])
        self.assertEqual(self.asked(rnd=4, state={"review_extra_rounds": 1}), [[f"US-3.{i}" for i in range(1, 6)]])

    def test_a_check_that_passed_before_or_has_a_fix_or_a_record_is_not_asked_about(self):
        state = {"holdout_failed": {"1": ["US-3.2", "US-3.3", "US-3.4", "US-3.5"]}, "hidden_fix": {"US-3.2": ["009-x.md"]}}
        entry = {"id": "US-3.3", "verdict": "code", "settled": False, "round": 1}
        self.assertEqual(self.asked(state=state, rnd=2, entries=[entry]), [["US-3.4", "US-3.5"]])   # 3.1 passed in round 1: a regression

    def test_two_sessions_a_run_and_none_in_a_round_of_a_shared_cause_pass(self):
        rows = [{"id": "US-9.1", "verdict": "none", "settled": False, "round": 1, "triage": True}, {"id": "US-9.2", "verdict": "none", "settled": False, "round": 2, "triage": True}]
        self.assertEqual(self.asked(rnd=3, entries=rows), [])
        (self.d / dp.LOG).unlink()
        dp.write_shared(self.d, {"passes": [{"round": 1, "verdict": "code", "shown": 6, "also": [], "corrected": [], "refused": {}, "probes": 0}], "code": []})
        self.assertEqual(self.asked(rnd=1), [])

    BASE = {"id": "US-1.1", "title": "t", "cmd": "app sum \"$HOLDOUT_TMP/in.txt\"", "files": {"in.txt": "abc\n"},
            "expect": {"exit_code": 1, "stderr_contains": ["error"]}}
    TWO = {**BASE, "cmd": "app diff \"$HOLDOUT_TMP/a.txt\" \"$HOLDOUT_TMP/b.txt\"", "files": {"a.txt": "1\n", "b.txt": "2\n"}}
    HELPER = {**BASE, "cmd": "sh \"$HOLDOUT_TMP/check.sh\"", "files": {"check.sh": "cat \"$HOLDOUT_TMP/1.out\"\n", "p1.out": "x\n"}}

    def takes(self, old: dict, new: dict) -> bool:
        return nodes.triage_takes(hs.validate({"scenarios": [old]}, 1)["scenarios"][0], new)

    def test_a_triage_holds_every_correction_that_is_more_than_a_renaming_of_fixtures(self):
        # 2026-12-20: the shapes a second review confirmed taken by the gate on contents as a multiset (`cmd` free, the path-to-content map not compared)
        for name, old, new in (("a flag the build invented", self.BASE, {**self.BASE, "cmd": "app sum --lenient \"$HOLDOUT_TMP/in.txt\""}),
                               ("a command that pipes its own input", self.BASE, {**self.BASE, "cmd": "printf \"-5\\n\" | app sum -", "files": {"unused.txt": "abc\n"}}),
                               ("contents swapped between paths", self.TWO, {**self.TWO, "files": {"a.txt": "2\n", "b.txt": "1\n"}}),
                               ("a file the command still reads under its old name", self.BASE, {**self.BASE, "files": {"other.txt": "abc\n"}}),
                               ("another suffix", self.BASE, {**self.BASE, "cmd": "app sum \"$HOLDOUT_TMP/in.csv\"", "files": {"in.csv": "abc\n"}}),
                               ("a content", self.BASE, {**self.BASE, "files": {"in.txt": "abd\n"}}),
                               ("stdin", self.BASE, {**self.BASE, "stdin": "x\n"})):
            with self.subTest(name):
                self.assertFalse(self.takes(old, new))
                self.assertFalse(nodes.fixtures_only(hs.validate({"scenarios": [old]}, 1)["scenarios"][0], hs.validate({"scenarios": [new]}, 1)["scenarios"][0]))

    def test_a_triage_takes_a_renaming_of_fixtures_with_or_without_the_name_in_the_command(self):
        for name, old, new in (("the name in cmd", self.BASE, {**self.BASE, "cmd": "app sum \"$HOLDOUT_TMP/data/in.txt\"", "files": {"data/in.txt": "abc\n"}}),
                               ("a helper's name, not in cmd", self.HELPER, {**self.HELPER, "files": {"check.sh": self.HELPER["files"]["check.sh"], "1.out": "x\n"}}),
                               ("p1.out to 1.out in cmd too", {**self.HELPER, "cmd": "sh \"$HOLDOUT_TMP/check.sh\" p1.out"},
                                {**self.HELPER, "cmd": "sh \"$HOLDOUT_TMP/check.sh\" 1.out", "files": {"check.sh": self.HELPER["files"]["check.sh"], "1.out": "x\n"}}),
                               ("two of one content", {**self.TWO, "files": {"a.txt": "1\n", "b.txt": "1\n"}},
                                {**self.TWO, "cmd": "app diff \"$HOLDOUT_TMP/c.txt\" \"$HOLDOUT_TMP/a.txt\"", "files": {"a.txt": "1\n", "c.txt": "1\n"}})):
            with self.subTest(name):
                self.assertTrue(self.takes(old, new))

    def test_the_report_says_only_what_the_gate_enforces(self):
        line = dp.triage_line("US-3.1", {"verdict": "scenario", "settled": True})
        self.assertIn("the correction only renamed its fixtures (the same contents under new names, its command changed only by those names, what it "
                      "expects and its stdin as stored)", line)
        self.assertNotIn("what it gives the program", line)
        self.assertIn("more than the names of its fixtures", dp.triage_line("US-3.1", {"verdict": "scenario", "settled": False, "deferred": True}))

    def test_triage_rows_do_not_use_the_cap_of_the_arbitrations_after_a_fix(self):
        rows = [{"id": f"US-3.{i}", "verdict": "none", "settled": False, "round": 1, "triage": True} for i in range(1, 6)]
        dp.write_log(self.d, rows)
        seen = []
        def arbitrated(ctx, state, store, rnd, todo, scenarios, ran, entries, plain, **k):
            seen.append([d["id"] for d in todo])
            return entries, set()
        disputes = [{"id": "US-3.1", "reason": "r", "evidence": "e"}]
        with mock.patch.object(nodes, "arbitrated", arbitrated), mock.patch.object(nodes, "budget_short", lambda *a: False), \
                mock.patch.object(nodes, "shared_cause_pass", lambda ctx, state, store, rnd, d, c, s, r, entries, p, first=False: (entries, set())):
            nodes.arbitrate_disputes(self.ctx, {}, 2, disputes, self.results, set())
        self.assertEqual(seen, [["US-3.1"]])            # five triage rows, and a dispute of one of them is still arbitrated once

    def test_the_record_keeps_a_triage_and_a_later_arbitration_of_one_check_and_only_a_ruling_closes_it(self):
        rows = [{"id": "US-3.1", "verdict": "scenario", "settled": False, "round": 1, "triage": True, "deferred": True},
                {"id": "US-3.1", "verdict": "scenario", "settled": True, "round": 2, "after_fix": True}]
        dp.write_log(self.d, rows)
        got = dp.read_log(self.d)
        self.assertEqual([(e["triage"], e["deferred"], e["settled"]) for e in got], [(True, True, False), (False, False, True)])
        self.assertEqual([dp.ruled(e) for e in got], [False, True])
        self.assertTrue(dp.ruled({**got[0], "verdict": "code"}))
        self.assertTrue(dp.ruled({**got[0], "settled": True}))
        self.assertEqual(dp.records(got)[0], {"id": "US-3.1", "verdict": "scenario", "settled": False, "triage": True, "deferred": True})

    def test_the_config_has_the_switch_on_and_the_prompt_says_what_a_triage_takes(self):
        # 2026-12-19: the prompt's pin for the triage before any fix
        self.assertIs(tf.load_config()["holdout_triage"], True)
        text = " ".join((tf.ROOT / "prompts/holdout_arbiter.md").read_text().split())
        self.assertIn("A case may also say that no fix has been tried yet", text)
        self.assertIn("a corrected scenario is taken only when it renames fixtures and nothing else", text)   # 2026-12-20: a renaming, enforced as one
        self.assertIn("`code` sends the work to the build and the scenario is not arbitrated again", text)


STRONG, TOP, CHEAP = "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"


class EscalationOnADoubtedCheck(tf.Base):
    """2026-12-19: a fix issue whose only ground is hidden checks the arbiter judged wrong (a correction held until a fix was tried) keeps its attempts on the
    base model; any other fix issue escalates as ever. Every build goes through the real graph: the triage, the fix issue, the failing attempt, the retry."""

    def setUp(self):
        super().setUp()
        self.cfg.update(use_holdouts=True, holdout_triage=True, max_attempts_per_issue=3, escalation={"implement": [STRONG, TOP]})
        self.models: list[str] = []

    store = Arbitration.store
    report = Arbitration.report
    events = Arbitration.events

    def run_factory(self, script, state=None, **cfg):
        outer = self

        class Recorder(tf.FakeLLM):
            def __call__(self, prompt, *, model, **kw):
                if kw["log_path"].stem.split("-", 1)[1] == "implement":
                    outer.models.append(model)
                return super().__call__(prompt, model=model, **kw)
        return super().run_factory(Recorder(script), state=state, **cfg)

    def implement(self, ws, n):
        """The planned issues are calls 1 and 2; the first attempt at the fix issue (call 3) fails the gate, the second goes green."""
        if n == 3:
            tf.add_test(ws, "bad", "self.fail('alpha')")
            return {"done": True, "summary": "tried"}
        (ws / "tests/test_bad.py").unlink(missing_ok=True)
        tf.add_test(ws, f"feature{n}")
        if n == 1:
            tf.write(ws, "app.txt", "hello\n")
        return {"done": True, "summary": f"did {n}"}

    def build(self, arbiter, scenarios, rounds=3, review=None):
        quiet = review or (lambda ws, n: {"verdict": "ship", "summary": "s", "findings": []})
        script = tf.happy_script(holdout=tf.writes(scenarios), implement=self.implement, review=quiet, holdout_arbiter=arbiter, prd=prd_hello)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=rounds)
        return state

    WEAK = {**wrong_on_its_face(1, fixed=True), "expect": {"stdout_contains": ["hello"]}}   # the exit code dropped: held, and refused after the fix

    def test_the_second_attempt_at_the_fix_of_a_held_check_stays_on_the_base_model(self):
        state = self.build(answering(face_row(1, scenario=self.WEAK, step="expect.exit_code")), [GOOD, FACE[0]])
        self.assertIn(state["holdout"]["arbitrated"][0], [{"id": "US-3.1", "verdict": "scenario", "settled": False, "triage": True, "deferred": True}])
        fix = [p.name for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name][0]
        self.assertEqual(self.models[:4], [STRONG] * 4)                                   # the planned two, the fix's first and second attempts: no TOP
        self.assertNotIn(TOP, self.models)
        self.assertEqual(state["issue_attempts"][fix], 2)
        self.assertEqual(state["escalation_held"], {fix: {"2": STRONG}})
        self.assertNotIn("escalated_attempts", state)
        ev = [e for e in self.events() if e["kind"] == "escalation_held"]
        self.assertEqual([(e["issue"], e["attempt"], e["model"], e["checks"]) for e in ev], [(fix, 2, STRONG, 1)])
        self.assertEqual([e for e in self.events() if e["kind"] == "attempt_escalated"], [])
        self.assertIn("Escalation held back: 1 attempt on 1 issue", self.report())
        self.assertNotIn("Escalated attempts", self.report())

    def test_a_check_the_arbiter_found_right_escalates_as_ever(self):
        state = self.build(answering(face_row(1, "code")), [GOOD, FACE[0]])
        fix = [p.name for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name][0]
        self.assertEqual(self.models[:4], [STRONG, STRONG, STRONG, TOP])
        self.assertEqual(state["escalated_attempts"], {fix: {"2": TOP}})
        self.assertNotIn("escalation_held", state)
        self.assertEqual([e for e in self.events() if e["kind"] == "escalation_held"], [])
        self.assertNotIn("Escalation held back", self.report())

    def test_an_issue_with_another_ground_escalates_even_when_the_check_is_held(self):
        # round 1 ships with no finding: the check is judged by the triage and held, its fix issue is filed. Round 2 files a finding that names the held check: that
        # issue is not one the orchestrator made for the check, and its failing attempt goes to the stronger model
        def review(ws, n):
            if n == 2:
                return {"verdict": "fix", "summary": "s", "findings": [{"severity": "major", "title": "the thing is wrong", "detail": "d", "evidence": "e", "holdout_ids": ["US-3.1"]}]}
            return {"verdict": "ship", "summary": "s", "findings": []}
        outer = self

        def implement(ws, n):
            if n == 5:   # the finding's issue fails its gate once
                tf.add_test(ws, "bad", "self.fail('beta')")
                return {"done": True, "summary": "tried"}
            return outer.implement(ws, n)
        script = tf.happy_script(holdout=tf.writes([GOOD, FACE[0]]), implement=implement, review=review, prd=prd_hello,
                                 holdout_arbiter=answering(face_row(1, scenario=self.WEAK, step="expect.exit_code")))
        state, _ = self.run_factory(script, max_review_rounds=3)
        first = state["holdout"]["arbitrated"][0]
        self.assertEqual((first["id"], first["verdict"], first["settled"], first.get("triage"), first.get("deferred")), ("US-3.1", "scenario", False, True, True))   # held first
        fix = [p.name for p, _ in tf.list_issues(self.ws) if "holdout-scenario" in p.name][0]
        finding = [n for n in state["issue_attempts"] if n != fix and state["issue_attempts"][n] > 1]
        self.assertEqual(len(finding), 1)
        self.assertNotIn(finding[0], state.get("escalation_held", {}))
        self.assertEqual(list(state["escalated_attempts"]), finding)
        self.assertEqual(self.models[:4], [STRONG] * 4)

    def test_the_decision_alone(self):
        cfg = {"models": {"default": STRONG, "implement": STRONG}, "escalation": {"implement": [STRONG, TOP]}}
        held = {"hidden_only": {"009-x.md": ["US-1", "US-2"]}, "issue_attempts": {"009-x.md": 2},
                "holdout": {"arbitrated": [{"id": "US-1", "verdict": "code", "settled": False, "triage": True}, {"id": "US-1", "verdict": "scenario", "settled": False},
                                           {"id": "US-2", "verdict": "scenario", "settled": False, "triage": True, "deferred": True}]}}
        self.assertEqual(nodes.attempt_choice(cfg, "implement", held, "009-x.md"), (STRONG, False, True))
        self.assertEqual(nodes.attempt_model(cfg, "implement", held, "009-x.md"), (STRONG, False))
        later = {**held, "holdout": {"arbitrated": [*held["holdout"]["arbitrated"], {"id": "US-2", "verdict": "code", "settled": False, "after_fix": True}]}}   # the latest word is the code's
        self.assertEqual(nodes.attempt_choice(cfg, "implement", later, "009-x.md"), (TOP, True, False))
        mixed = {**held, "holdout": {"arbitrated": held["holdout"]["arbitrated"][1:]}}   # US-1's latest is held, US-2's too
        self.assertEqual(nodes.attempt_choice(cfg, "implement", mixed, "009-x.md")[2], True)
        unjudged = {**held, "holdout": {"arbitrated": held["holdout"]["arbitrated"][2:]}}   # US-1 never ruled
        self.assertEqual(nodes.attempt_choice(cfg, "implement", unjudged, "009-x.md"), (TOP, True, False))
        settled = {**held, "holdout": {"arbitrated": [{"id": "US-1", "verdict": "scenario", "settled": True}, held["holdout"]["arbitrated"][2]]}}
        self.assertEqual(nodes.attempt_choice(cfg, "implement", settled, "009-x.md")[2], False)
        self.assertEqual(nodes.attempt_choice(cfg, "implement", {**held, "issue_attempts": {"009-x.md": 1}}, "009-x.md"), (STRONG, False, False))   # the first attempt is the base anyway
        self.assertEqual(nodes.attempt_choice(cfg, "implement", {**held, "hidden_only": {}}, "009-x.md"), (TOP, True, False))
        shared = {**held, "holdout": {**held["holdout"], "shared_code": ["US-2"]}}   # the shared-cause pass found the build wrong for US-2: no ruling of the log says so
        self.assertEqual(nodes.attempt_choice(cfg, "implement", shared, "009-x.md"), (TOP, True, False))
        cheap = {"models": {"default": STRONG, "implement": STRONG}, "escalation": {"implement": [CHEAP, STRONG]}}   # the base model is not the list's first
        self.assertEqual(nodes.attempt_choice(cfg | cheap, "implement", {**held, "issue_attempts": {"009-x.md": 1}}, "009-x.md"), (CHEAP, True, False))
        self.assertEqual(nodes.attempt_choice(cfg | cheap, "implement", held, "009-x.md"), (CHEAP, True, True))   # held on the first step's model, not the base
        self.assertEqual(nodes.escalation_lines({"escalation_held": {"a.md": {"2": STRONG}}})[1],
                         "Escalation held back: 1 attempt on 1 issue whose only ground is a hidden check the arbiter judged wrong, kept on the model of the first attempt: a.md (attempt 2)")


class EscalatedSecondAsk(tf.Base):
    """2026-12-20: the arbiter's second ask at a refused correction (both kinds) runs on the next model up when `[escalation]` is configured and the budget can
    pay for it; the first ask never does. Every build goes through the real graph with a recording model."""

    store = Arbitration.store
    report = Arbitration.report
    events = Arbitration.events
    stored = Arbitration.stored
    again_after = Arbitration.again_after
    after_run = Arbitration.after_run
    RUN_ASK = Arbitration.RUN_ASK
    WEAK = Arbitration.WEAK
    CONTROL = Arbitration.CONTROL

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.cfg["models"] = {**self.cfg["models"], "holdout_arbiter": CHEAP}
        self.models: list[str] = []

    def run_factory(self, script, state=None, **cfg):
        outer = self

        class Recorder(tf.FakeLLM):
            def __call__(self, prompt, *, model, **kw):
                if kw["log_path"].stem.split("-", 1)[1] == "holdout_arbiter":
                    outer.models.append(model)
                return super().__call__(prompt, model=model, **kw)
        return super().run_factory(Recorder(script), state=state, **cfg)

    def implement(self, ws, n):
        tf.add_test(ws, f"feature{n}")
        if n == 1:
            tf.write(ws, "app.txt", "hello\n")
        return {"done": True, "summary": f"did {n}"}

    def build(self, arbiter, **cfg):
        script = tf.happy_script(holdout=tf.writes([GOOD, WRONG]), implement=self.implement, review=disputing("US-2.3"), holdout_arbiter=arbiter, prd=prd_hello)
        state, self.ctx_ = self.run_factory(script, max_review_rounds=1, **cfg)
        return state

    LADDER = {"implement": [CHEAP, STRONG]}

    def test_the_second_ask_after_a_mechanical_refusal_runs_on_the_escalated_model_and_is_recorded(self):
        state = self.build(self.again_after(row()), escalation=self.LADDER)
        self.assertEqual(self.models, [CHEAP, STRONG])                                     # the first ask is never escalated
        self.assertEqual(state["escalated_reasks"], [{"kind": "refused", "ids": ["US-2.3"], "count": 1, "model": STRONG}])
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])   # the answer is taken as ever
        ev = [e for e in self.events() if e["kind"] == "reask_escalated"]
        self.assertEqual([(e["ask"], e["ids"], e["count"], e["model"]) for e in ev], [("refused", ["US-2.3"], 1, STRONG)])
        self.assertIn(f"asked again about 1 refused correction(s) (escalated: {STRONG})", (self.ctx_.log_dir / "run.log").read_text())
        self.assertIn(f"Escalated arbiter second asks: 1 ask about 1 refused correction, run on the next model up: US-2.3 (on {STRONG}, asked after a refusal before a run)", self.report())
        by_model = [(r["node"], r["model"]) for r in state["sessions"] if r["node"] == "holdout_arbiter"]
        self.assertEqual(by_model, [("holdout_arbiter", CHEAP), ("holdout_arbiter", STRONG)])   # the cost of each is booked on its model
        self.assertNotIn("SECRET", json.dumps(state["escalated_reasks"]))

    def test_the_second_ask_after_a_run_refusal_runs_on_the_escalated_model_for_both_refusals(self):
        for what, first, second in (("the tree without the behaviour", row(scenario=self.WEAK), row(scenario=self.CONTROL)),
                                    ("HEAD", row(scenario={**FIXED, "expect": {"exit_code": 0, "stdout_contains": ["nowhere"]}}), row())):
            with self.subTest(what):
                self.setUp()
                self.models = []
                state = self.build(self.after_run(first, second), escalation=self.LADDER)
                self.assertEqual(self.models, [CHEAP, STRONG])
                self.assertEqual(state["escalated_reasks"], [{"kind": "run_refused", "ids": ["US-2.3"], "count": 1, "model": STRONG}])
                self.assertIn(f"(on the tree that lacks the behaviour, or on HEAD) (escalated: {STRONG})", (self.ctx_.log_dir / "run.log").read_text())
                self.assertIn("asked after a refusal after a run", self.report())
                self.assertEqual(len([e for e in self.events() if e["kind"] == "reask_escalated"]), 1)
                self.tearDown()

    def test_without_an_escalation_the_second_ask_runs_on_the_same_model(self):
        state = self.build(self.again_after(row()))
        self.assertEqual(self.models, [CHEAP, CHEAP])
        self.assertNotIn("escalated_reasks", state)
        self.assertEqual([e for e in self.events() if e["kind"] == "reask_escalated"], [])
        self.assertNotIn("Escalated arbiter second asks", self.report())
        self.assertNotIn("(escalated:", (self.ctx_.log_dir / "run.log").read_text())

    def test_a_second_refusal_after_an_escalated_ask_is_final_and_there_is_no_third_ask(self):
        weak = row(scenario=self.WEAK)
        state = self.build(self.after_run(weak, row(scenario={**self.CONTROL, "cmd": "echo hello && echo hello >&2"})), escalation=self.LADDER)
        self.assertEqual(self.models, [CHEAP, STRONG])
        self.assertEqual(len(state["escalated_reasks"]), 1)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": False}])
        self.assertIn("US-2.3", [x["id"] for x in state["holdout"]["failing"]])            # a check whose correction stays refused keeps failing
        self.assertEqual(state["outcome"], "partial")

    def test_a_budget_that_cannot_pay_the_dearer_session_runs_the_plain_one(self):
        real, seen = nodes.budget_short, []

        def short(ctx, st, est):   # after the first ask: the plain estimate passes, the dearer one does not
            if not self.models or est == nodes.session_estimate(ctx, st, "holdout_support"):   # the reading of the PRD is paid
                return real(ctx, st, est)
            seen.append(est)
            return None if est <= seen[0] + 1e-9 else (0.0, est)
        with mock.patch.object(nodes, "budget_short", side_effect=short):
            state = self.build(self.again_after(row()), escalation=self.LADDER)
        self.assertEqual(self.models, [CHEAP, CHEAP])
        self.assertNotIn("escalated_reasks", state)
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])   # still asked, on the plain model
        self.assertIn(f"the budget cannot pay the arbiter's second ask on {STRONG}; it runs on {CHEAP}", (self.ctx_.log_dir / "run.log").read_text())
        self.assertEqual([e for e in self.events() if e["kind"] == "reask_escalated"], [])

    def test_the_decision_alone(self):
        cfg = {"models": {"default": TOP, "holdout_arbiter": CHEAP}, "escalation": {"implement": [CHEAP, STRONG, TOP]}}
        self.assertEqual(nodes.reask_choice(cfg), (STRONG, True))                           # the next model up, not the top of the list
        self.assertEqual(nodes.reask_choice({**cfg, "escalation": {}}), (CHEAP, False))
        self.assertEqual(nodes.reask_choice({"models": cfg["models"]}), (CHEAP, False))
        self.assertEqual(nodes.reask_choice({**cfg, "models": {"default": TOP}}), (TOP, False))   # already the dearest: nothing is dearer
        self.assertEqual(nodes.reask_choice({**cfg, "escalation": {"implement": [CHEAP]}}), (CHEAP, False))

    def test_an_ask_already_made_is_not_made_again_and_nothing_is_recorded(self):
        found = {"US-2.3": {"verdict": "scenario", "reason": "r", "step": "expect.stdout_contains", "prd_words": "not a quote", "scenario": dict(FIXED)}}
        stored = {"US-2.3": hs.validate({"scenarios": [WRONG]}, 1)["scenarios"][0]}
        state: dict = {}
        with mock.patch.object(nodes, "head_prd_text", lambda ctx: PRD_HELLO), mock.patch.object(nodes, "arbiter_asked") as asked:
            ctx = mock.Mock(cfg={"models": {"default": CHEAP}, "escalation": self.LADDER, "total_budget_usd": 100.0})
            got, again = nodes.reask_refused(ctx, state, Path("/nonexistent"), "", found, stored, [{"id": "US-2.3", "reasked": True}])
        self.assertEqual((got, again), (found, set()))
        asked.assert_not_called()
        self.assertNotIn("escalated_reasks", state)

    def test_a_record_is_written_after_the_session_and_a_repeat_replaces_it(self):
        ctx = mock.Mock(cfg={"models": {"default": CHEAP}, "escalation": self.LADDER, "total_budget_usd": 1000.0, "node_budget_usd": {"default": 100.0}})
        state: dict = {"sessions": [{"node": "holdout_arbiter", "model": CHEAP, "cost_usd": 0.2}]}   # the first ask, paid
        with mock.patch.object(nodes, "arbiter_asked", side_effect=nodes.BudgetExceeded("x")), self.assertRaises(nodes.BudgetExceeded):
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "refused", ["US-1.1"])
        self.assertNotIn("escalated_reasks", state)                                   # no session ran: nothing is recorded
        with mock.patch.object(nodes, "arbiter_asked", side_effect=nodes.AgentFailed("outage", ran=False, transient=True)), self.assertRaises(nodes.AgentFailed):
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "refused", ["US-1.1"])
        self.assertNotIn("escalated_reasks", state)                                   # an outage that never began
        with mock.patch.object(nodes, "arbiter_asked", side_effect=nodes.AgentFailed("failed", ran=True)), self.assertRaises(nodes.AgentFailed):
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "refused", ["US-1.1"])
        self.assertEqual(len(state["escalated_reasks"]), 1)                           # a session that ran and failed was paid
        with mock.patch.object(nodes, "arbiter_asked", return_value={}):
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "refused", ["US-1.1"])
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "run_refused", ["US-1.1"])
        self.assertEqual([r["kind"] for r in state["escalated_reasks"]], ["refused", "run_refused"])   # the repeat replaced, another kind is its own

    def test_a_dearer_session_estimated_over_the_node_cap_runs_on_the_node_model(self):
        ctx = mock.Mock(cfg={"models": {"default": CHEAP}, "escalation": self.LADDER, "total_budget_usd": 1000.0, "node_budget_usd": {"default": 0.5}})
        ctx.log = mock.Mock()
        state = {"sessions": [{"node": "holdout_arbiter", "model": CHEAP, "cost_usd": 0.2}]}
        self.assertEqual(nodes.reask_model(ctx, state), (CHEAP, False))               # 0.3 x 3 = 0.9 over the cap of 0.5
        self.assertIn("over the node's cap", ctx.log.call_args[0][0])
        ctx.cfg["node_budget_usd"] = {"default": 5.0}
        self.assertEqual(nodes.reask_model(ctx, state), (STRONG, True))

    def test_an_escalated_ask_does_not_make_the_next_arbiter_estimate_dearer(self):
        ctx = mock.Mock(cfg={"models": {"default": CHEAP}, "escalation": self.LADDER, "total_budget_usd": 1.5, "node_budget_usd": {"default": 5.0}})
        base = {"sessions": [{"node": "holdout_arbiter", "model": CHEAP, "cost_usd": 0.2}]}
        later = {"sessions": base["sessions"] + [{"node": "holdout_arbiter", "model": STRONG, "cost_usd": 0.6}]}
        self.assertAlmostEqual(nodes.work_estimate(ctx, later, arbitrations=1), nodes.work_estimate(ctx, base, arbitrations=1))
        self.assertAlmostEqual(nodes.work_estimate(ctx, base, arbitrations=1) - nodes.work_estimate(ctx, base), 0.3 + nodes.session_estimate(ctx, base, "holdout_support"))

    def test_the_record_is_bounded_and_ids_are_all_it_names(self):
        ctx = mock.Mock(cfg={"models": {"default": CHEAP}, "escalation": self.LADDER, "total_budget_usd": 1000.0, "node_budget_usd": {"default": 100.0}})
        state: dict = {"escalated_reasks": [{}] * nodes.MAX_ESCALATED_RECORDS, "sessions": [{"node": "holdout_arbiter", "model": CHEAP, "cost_usd": 0.2}]}
        with mock.patch.object(nodes, "arbiter_asked", return_value={}):
            nodes.second_ask(ctx, state, Path("/nonexistent"), "", "text", "refused", ["US-1.1"])
        self.assertEqual(len(state["escalated_reasks"]), nodes.MAX_ESCALATED_RECORDS)


class SharedCodeIsKept(unittest.TestCase):
    """2026-12-19: the ids a shared-cause pass found right reach the state, so a held triage no longer makes them doubted."""

    def test_the_state_gets_the_ids_the_shared_pass_found_right(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            store = Path(d)
            dp.write_shared(store, {"passes": [], "code": ["US-3.1"]})
            state = {"holdout": {"arbitrated": [], "shared_code": ["US-9.9"]}}
            nodes.sync_arbitrations(mock.Mock(holdout_store=store, event=None), state)
            self.assertEqual(state["holdout"]["shared_code"], ["US-3.1"])
            dp.write_shared(store, {"passes": [], "code": []})
            nodes.sync_arbitrations(mock.Mock(holdout_store=store, event=None), state)
            self.assertNotIn("shared_code", state["holdout"])
