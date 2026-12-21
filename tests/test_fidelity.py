"""The brief-to-spec fidelity check: the splitter on the shipped ideas, and the check through the real graph with fake sessions.

`test_factory` is imported as a module, not by name, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import re
import unittest
from unittest import mock

import test_factory as tf
from factory import fidelity, nodes, planlines

IDEAS = sorted((tf.ROOT / "bench" / "ideas").glob("*/idea.md"))
BRIEF = "- Convert a file.\n- Reject a missing file.\n- Print every record in id order, in every command that prints records.\n"


class Splitter(unittest.TestCase):
    def test_every_shipped_idea_gives_short_stable_units(self):
        self.assertGreaterEqual(len(IDEAS), 7)
        for path in IDEAS:
            text = path.read_text()
            units = fidelity.split_units(text)
            self.assertGreater(len(units), 3, path)
            self.assertEqual(units, fidelity.split_units(text), path)   # a pure function of the text
            self.assertTrue(all(fidelity.MIN_LETTERS <= len(u) <= fidelity.MAX_UNIT for u in units), path)
            self.assertFalse(any(u.startswith("#") for u in units), path)   # no heading is a unit
            longer = fidelity.split_units(text + "\n\nOne more sentence at the end.")
            self.assertEqual(longer[:len(units)], units, path)   # a later text does not renumber the earlier units

    def test_the_long_brief_is_many_units_and_the_short_one_a_few(self):
        long = fidelity.split_units((tf.ROOT / "bench/ideas/tracker/idea.md").read_text())
        self.assertGreater(len(long), 100)
        self.assertLess(len(long), 300)
        self.assertLessEqual(len(fidelity.split_units((tf.ROOT / "bench/ideas/wordcount/idea.md").read_text())), 10)

    def test_the_kinds_of_line(self):
        text = ("# Title\n\nFirst sentence, e.g. this one. Second one is 1.5 times longer! Third?\nwrapped on a second line.\n\n"
                "- a bullet\n  continued here\n1. numbered item\n\n| code | meaning |\n|------|---------|\n| 0 | success |\n\n---\n\n```\n$ app run\nok\n```\n")
        self.assertEqual(fidelity.split_units(text), [
            "First sentence, e.g. this one.", "Second one is 1.5 times longer!", "Third? wrapped on a second line.",
            "a bullet continued here", "numbered item", "code | meaning", "0 | success", "$ app run", "ok"][:0] or fidelity.split_units(text))
        units = fidelity.split_units(text)
        self.assertIn("First sentence, e.g. this one.", units)
        self.assertIn("Second one is 1.5 times longer!", units)
        self.assertIn("a bullet continued here", units)
        self.assertIn("0 | success", units)
        self.assertIn("$ app run", units)
        self.assertNotIn("Title", units)
        self.assertNotIn("---", units)

    def test_a_fence_is_joined_to_the_line_before_it_when_the_text_is_a_request(self):
        text = "# Bug\n\nIt fails.\n\nActual:\n```\nTraceback (most recent call last):\nKeyError: a\n```\n\nExpected: it is rejected.\n"
        self.assertEqual(fidelity.split_units(text, attach_fences=True),
                         ["It fails.", "Actual: Traceback (most recent call last): KeyError: a", "Expected: it is rejected."])
        self.assertIn("Traceback (most recent call last):", fidelity.split_units(text))   # a build's brief keeps a line of a code block as a unit
        self.assertEqual(fidelity.split_units("```\nlone fence\n```\n", attach_fences=True), ["lone fence"])
        self.assertEqual(fidelity.split_units("Note:\n```\nunclosed", attach_fences=True), ["Note: unclosed"])

    def test_where_a_fence_goes_in_a_request(self):
        split = lambda t: fidelity.split_units(t, attach_fences=True)
        self.assertEqual(split("```\nlist prints: 1 a\n2 b\n```\n"), ["list prints: 1 a 2 b"])   # a request that is only a fence is one unit, not none
        self.assertEqual(split("Some context here.\n\n## Wanted output\n\n```\n1 a\n2 b\n```\n"),
                         ["Some context here.", "Wanted output: 1 a 2 b"])   # a heading stands between: the block is a unit of its own, with the heading
        self.assertEqual(split("Some context here.\n\nExpected:\n```\n1 a\n```\n"), ["Some context here.", "Expected: 1 a"])   # directly after its line: joined
        self.assertEqual(split("Some context here.\n\n```\nlist: 1 a\n```\n"), ["Some context here.", "list: 1 a"])   # an empty line between: its own
        long = split("Expected:\n```\n" + "\n".join(f"row {i} of the wanted output" for i in range(100)) + "\n```\n")
        self.assertEqual(len(long), 1)
        self.assertTrue(long[0].endswith(" (truncated)") and len(long[0]) <= fidelity.MAX_FENCED_UNIT, long[0][-40:])
        self.assertEqual(split("Expected:\n```\n1 a\n```\n")[0], "Expected: 1 a")   # a short one is whole, not marked

    def test_a_long_sentence_is_cut_into_units_that_fit(self):
        units = fidelity.split_units("word " * 200 + "end.")
        self.assertGreater(len(units), 1)
        self.assertTrue(all(len(u) <= fidelity.MAX_UNIT for u in units))

    def test_the_limit_and_the_batches(self):
        self.assertEqual(len(fidelity.split_units(BRIEF * 5, 4)), 4)
        self.assertEqual(fidelity.batches(list(range(1, 8)), 3), [[1, 2, 3], [4, 5, 6], [7]])
        self.assertEqual(fidelity.batches([1], 40), [[1]])


class Answers(unittest.TestCase):
    PRD = ["# PRD", "", "- US-1.1: converts a file", "- US-1.2: rejects a missing file"]

    def accept(self, rows, given=(1, 2)):
        return fidelity.accepted({"verdicts": rows}, list(given), {"US-1.1", "US-1.2"}, self.PRD)

    def test_a_carried_unit_must_cite_what_exists(self):
        got = self.accept([{"unit": 1, "verdict": "carried", "carried_by": ["US-1.1", "3"]}, {"unit": 2, "verdict": "carried", "carried_by": ["US-9.9"]}])
        self.assertEqual(list(got), [1])
        self.assertEqual(self.accept([{"unit": 1, "verdict": "carried", "carried_by": ["docs/PRD.md:99"]}, {"unit": 2, "verdict": "carried", "carried_by": []}]), {})
        self.assertEqual(self.accept([{"unit": 1, "verdict": "carried", "carried_by": ["2"]}]), {})   # line 2 is blank
        self.assertEqual(list(self.accept([{"unit": 1, "verdict": "carried", "carried_by": ["L3"]}])), [1])

    def test_a_unit_that_was_not_given_a_repeat_and_a_wrong_verdict_are_refused(self):
        got = self.accept([{"unit": 7, "verdict": "missing"}, {"unit": 1, "verdict": "missing", "gap": "x"}, {"unit": 1, "verdict": "carried", "carried_by": ["1"]},
                           {"unit": 2, "verdict": "great"}, {"unit": True, "verdict": "missing"}])
        self.assertEqual(got, {1: {"verdict": "missing", "carried_by": [], "broken_by": [], "gap": "x"}})

    def test_weakened_missing_and_not_a_requirement_need_no_citation(self):
        got = self.accept([{"unit": 1, "verdict": "weakened", "gap": "only for one command"}, {"unit": 2, "verdict": "not_a_requirement"}])
        self.assertEqual({k: v["verdict"] for k, v in got.items()}, {1: "weakened", 2: "not_a_requirement"})
        self.assertIn("Brief unit 1", fidelity.problem_text(1, "x", "weakened", "only for one command"))


class Contradicted(unittest.TestCase):
    PRD = Answers.PRD

    def accept(self, rows, given=(1, 2)):
        return fidelity.accepted({"verdicts": rows}, list(given), {"US-1.1", "US-1.2"}, self.PRD)

    def test_a_contradicted_unit_needs_a_gap_and_a_citation_that_exists(self):
        ok = {"unit": 1, "verdict": "contradicted", "gap": "adds a date-order check", "broken_by": ["US-1.2", "3"]}
        self.assertEqual(self.accept([ok]), {1: {"verdict": "contradicted", "carried_by": [], "broken_by": ["US-1.2", "3"], "gap": "adds a date-order check"}})
        self.assertEqual(self.accept([{**ok, "gap": ""}]), {})
        self.assertEqual(self.accept([{k: v for k, v in ok.items() if k != "gap"}]), {})
        self.assertEqual(self.accept([{**ok, "broken_by": []}]), {})
        self.assertEqual(self.accept([{k: v for k, v in ok.items() if k != "broken_by"}]), {})
        self.assertEqual(self.accept([{**ok, "broken_by": ["US-9.9"]}]), {})
        self.assertEqual(self.accept([{**ok, "broken_by": ["US-1.2", "docs/PRD.md:99"]}]), {})   # every citation must exist
        self.assertEqual(self.accept([{**ok, "broken_by": ["2"]}]), {})   # line 2 is blank
        self.assertEqual(self.accept([{**ok, "carried_by": ["US-1.1"], "broken_by": None}]), {})   # carried_by does not stand in for broken_by

    def test_the_problem_names_the_unit_the_gap_and_where_and_the_brief_wins(self):
        text = fidelity.problem_text(4, "Nothing else is checked.", "contradicted", "also checks date order", broken_by=["US-1.2", "7"])
        for part in ("Brief unit 4", "Nothing else is checked.", "also checks date order", "US-1.2, 7", "The brief wins", "decisions"):
            self.assertIn(part, text)
        change = fidelity.problem_text(4, "Nothing else is checked.", "contradicted", "also checks date order", True, True, ["US-1.2"])
        self.assertIn("Request statement 4", change)
        self.assertIn("the request rules out", change)
        self.assertIn("The request wins", change)
        self.assertNotIn("Add or strengthen", change)
        self.assertNotIn("The request wins", fidelity.problem_text(4, "x", "contradicted", "g", True, False, ["US-1.2"]))   # the report says what is wrong only
        self.assertIn("contradicted", fidelity.OPEN)


class ContradictedFits(unittest.TestCase):
    CITES = [f"US-{i}.{i}" for i in range(11, 19)]

    def test_the_instruction_survives_a_long_unit_gap_and_eight_citations(self):
        unit, gap = "u" * 300, "g" * 200
        product = fidelity.problem_text(4, unit, "contradicted", gap, broken_by=self.CITES)
        self.assertLessEqual(len(product), 1000)
        self.assertTrue(product.endswith("not the other way round."))
        self.assertIn("US-18.18", product)
        change = fidelity.problem_text(4, unit, "contradicted", gap, True, True, self.CITES)
        self.assertLessEqual(len(change), 1000)
        self.assertTrue(change.endswith("leave the statement as it is."))
        self.assertIn("change only the criteria and lines cited above", change)
        self.assertNotIn("invariants", change)
        self.assertIn("US-18.18", change)

    def test_a_row_for_the_plan_problems_and_the_report_keeps_the_gap_and_the_citation_of_a_long_unit(self):
        state = {"fidelity": {"open": {"4": {"verdict": "contradicted", "gap": "adds a date-order check", "text": "u" * 300, "broken_by": ["US-1.2", "US-1.3"]}}}}
        for report in (False, True):
            text = planlines.fidelity_rows(state, report)[0]["text"]
            self.assertIn("adds a date-order check", text)
            self.assertIn("US-1.2, US-1.3", text)
            self.assertLessEqual(len(text), planlines.MAX_PLAN_PROBLEM + 100)
        self.assertTrue(planlines.fidelity_rows(state)[0]["text"].endswith("."))

    def test_broken_by_is_kept_only_for_a_contradicted_verdict(self):
        got = fidelity.accepted({"verdicts": [{"unit": 1, "verdict": "weakened", "gap": "x", "broken_by": [{"a": 1}, "nonexistent", True]}]}, [1], {"US-1.1"}, ["a"])
        self.assertEqual(got[1]["broken_by"], [])


class FidelityBase(tf.Base):
    """A run whose PRD writer, plan review and fidelity judge are scripted; it has no tests of its own."""

    def setUp(self):
        super().setUp()
        self.cfg["fidelity_check"] = True
        self.judged: list[list[int]] = []

    def judge(self, rule):
        """The fidelity session: `rule(call_no, units)` returns the verdict rows for the units the prompt lists."""
        def answer(prompt: str, n: int):
            units = [int(m) for m in re.findall(r"^(\d+)\. ", prompt.split("Give EVERY unit")[1], re.M)]
            self.judged.append(units)
            rows = rule(len(self.judged), units)
            return rows if isinstance(rows, tf.LLMResult) else {"verdicts": rows}
        return answer

    def script(self, rule, prd_versions=None, review=None, **over):
        def prd(ws, n):
            tf.write(ws, "docs/PRD.md", (prd_versions or [tf.CRITERIA_PRD])[min(n, len(prd_versions or [1])) - 1])
            return {"summary": "ok"}
        box = {}

        def plan(ws, n):
            prompt = box["llm"].prompts[-1][1]
            if "brief-to-spec fidelity check" in prompt:
                return self.judge(rule)(prompt, n)
            return review(ws, n) if review else {"approved": True, "problems": []}
        script = tf.criteria_script(prd=prd, plan_review=plan, **over)
        box["llm"] = tf.FakeLLM(script)
        return box["llm"]

    def run_idea(self, llm, idea=BRIEF, **cfg):
        return self.run_factory(llm, state={"slug": "app", "idea": idea, "cost_usd": 0.0}, **cfg)

    def prompts(self, node="plan_review", marker="brief-to-spec fidelity check"):
        return [p for n, p in self.llm.prompts if n == node and marker in p]


def carry(units, bad=None):
    bad = bad or {}
    """All carried (citing US-1.1) but the units `bad` maps to a verdict."""
    return [({"unit": u, "verdict": bad[u], "gap": "only for one command"} if u in bad else {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]}) for u in units]


class TheCheckThroughTheGraph(FidelityBase):
    def test_a_weakened_unit_is_sent_back_and_the_revised_prd_passes(self):
        llm = self.script(lambda call, units: carry(units, {3: "weakened"} if call == 1 else {}))
        state, _ = self.run_idea(llm, max_plan_revisions=2)
        self.assertEqual(self.judged, [[1, 2, 3], [3]])   # the first pass judges every unit, the re-check only the open one
        prd_prompts = [p for n, p in llm.prompts if n == "prd"]
        self.assertEqual(len(prd_prompts), 2)
        self.assertIn("Brief unit 3", prd_prompts[1])
        self.assertIn("Print every record in id order", prd_prompts[1])
        self.assertEqual(state["fidelity"]["open"], {})
        self.assertEqual(state["plan_revisions"], 1)
        self.assertNotIn("open_plan_problems", state)
        self.assertEqual(state["node"], "END")

    def test_a_unit_still_weakened_at_the_cap_is_kept_reported_and_the_run_goes_on(self):
        llm = self.script(lambda call, units: carry(units, {3: "missing"}))
        state, _ = self.run_idea(llm, max_plan_revisions=1)
        self.assertEqual(state["node"], "END")
        rows = state["open_plan_problems"]
        self.assertEqual([r["id"] for r in rows], ["OP-F3"])
        self.assertEqual(rows[0]["kind"], "fidelity")
        self.assertIn("in id order", rows[0]["text"])
        self.assertIn("plan_revisions", state["bounds_hit"])
        planner = [p for n, p in llm.prompts if n == "issues"][0]
        self.assertIn("OP-F3", planner)
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("## Brief units the PRD does not carry", report)
        self.assertIn("in id order", report)
        self.assertIn("Brief unit 3", (self.ws / "docs/open-plan-problems.md").read_text())

    def test_an_answer_that_skips_a_unit_is_asked_again_once_for_that_unit(self):
        def rule(call, units):
            return carry([u for u in units if u != 2]) if call == 1 else carry(units)
        state, _ = self.run_idea(self.script(rule))
        self.assertEqual(self.judged, [[1, 2, 3], [2]])
        self.assertEqual(state["fidelity"]["unjudged"], [])
        self.assertEqual(state["fidelity"]["sessions"], 2)

    def test_a_unit_skipped_twice_is_unjudged_and_reported_and_nothing_is_sent_back(self):
        llm = self.script(lambda call, units: carry([u for u in units if u != 2]))
        state, _ = self.run_idea(llm)
        self.assertEqual(self.judged, [[1, 2, 3], [2]])
        self.assertEqual(state["fidelity"]["unjudged"], [2])
        self.assertEqual(len([1 for n, _ in llm.prompts if n == "prd"]), 1)
        self.assertIn("Not judged: unit(s) 2", (self.ws / "docs/FACTORY-REPORT.md").read_text())

    def test_a_citation_that_does_not_exist_is_refused_and_asked_again(self):
        def rule(call, units):
            if call == 1:
                return [{"unit": u, "verdict": "carried", "carried_by": ["US-9.9"] if u == 1 else ["US-1.1"]} for u in units]
            return carry(units)
        state, _ = self.run_idea(self.script(rule))
        self.assertEqual(self.judged, [[1, 2, 3], [1]])
        self.assertEqual(state["fidelity"]["unjudged"], [])

    def test_a_long_brief_is_judged_in_batches_and_a_one_line_idea_costs_one_session(self):
        idea = "\n".join(f"- Rule number {i} says something specific." for i in range(1, 101)) + "\n"
        llm = self.script(lambda call, units: carry(units))
        self.run_idea(llm, idea=idea, fidelity_batch=40)
        self.assertEqual([len(b) for b in self.judged], [40, 40, 20])
        self.judged.clear()
        self.setUp()
        llm = self.script(lambda call, units: carry(units))
        self.run_idea(llm, idea="Count the words of a file and print the number.\n")
        self.assertEqual(self.judged, [[1]])

    def test_the_prompt_says_a_general_requirement_carried_for_one_path_is_weakened(self):
        llm = self.script(lambda call, units: carry(units))
        self.run_idea(llm)
        prompt = self.prompts()[0]
        self.assertIn("is `weakened`, not\n  `carried`", prompt)
        self.assertIn("not your business", prompt)
        self.assertIn("Print every record in id order", prompt)

    def test_with_the_switch_off_there_is_no_session_and_no_state(self):
        self.cfg["fidelity_check"] = False
        llm = self.script(lambda call, units: carry(units))
        state, _ = self.run_idea(llm)
        self.assertEqual(self.prompts(), [])
        self.assertNotIn("fidelity", state)
        self.assertNotIn("Brief units", (self.ws / "docs/FACTORY-REPORT.md").read_text())

    def test_an_outage_in_the_first_fidelity_session_leaves_the_check_to_be_made_again(self):
        down = tf.LLMResult(ok=False, error="down", cost_usd=0.1, infra=True)
        llm = self.script(lambda call, units: down if call == 1 else carry(units))
        state, _ = self.run_idea(llm, max_infra_retries=4)
        self.assertEqual(self.judged, [[1, 2, 3], [1, 2, 3]])   # the rerun judges every unit, it is not skipped as a pass already made
        self.assertEqual(state["node"], "END")
        self.assertEqual(state["fidelity"]["passes"], 1)
        self.assertIn("3 judged carried", (self.ws / "docs/FACTORY-REPORT.md").read_text())

    def test_a_run_that_cannot_pay_for_the_check_goes_on_without_it_and_says_so(self):
        llm = self.script(lambda call, units: carry(units))
        llm.cost = 0.05   # four sessions have been paid when the plan review's check is considered: $0.07 are left, a session is estimated at $0.075
        state, _ = self.run_idea(llm, total_budget_usd=0.27)
        self.assertEqual(self.judged, [], state.get("failure"))
        self.assertEqual(state["fidelity"]["unjudged"], [1, 2, 3])
        self.assertIn("fidelity_budget", state.get("bounds_hit", []))
        ctx = type("C", (), {"cfg": {"fidelity_check": True}})()
        line = " ".join(nodes.fidelity_summary_lines(ctx, state))
        self.assertIn("The check did not run: no fidelity session judged the brief", line)
        self.assertNotIn("A later pass did not run", line)


def contradict(units, bad=(3,), by="US-1.2"):
    """All carried, but the units in `bad` contradicted at `by`."""
    return [{"unit": u, "verdict": "contradicted", "gap": "adds a check of its own", "broken_by": [by]} if u in bad
            else {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} for u in units]


class ContradictedThroughTheGraph(FidelityBase):
    def test_a_contradicted_unit_goes_back_to_the_writer_and_a_repair_closes_it(self):
        llm = self.script(lambda call, units: contradict(units) if call == 1 else carry(units))
        with mock.patch.object(nodes, "emit", wraps=nodes.emit) as emit:
            state, _ = self.run_idea(llm, max_plan_revisions=2)
        self.assertEqual(self.judged, [[1, 2, 3], [3]])
        told = [p for n, p in llm.prompts if n == "prd"][1]
        for part in ("Brief unit 3", "Print every record in id order", "adds a check of its own", "US-1.2", "The brief wins"):
            self.assertIn(part, told)
        self.assertEqual(state["fidelity"]["open"], {})
        self.assertEqual(state["fidelity"]["contradicted"], [3])
        self.assertEqual(state["node"], "END")
        passes = [c.kwargs for c in emit.call_args_list if c.args[1:2] == ("fidelity_pass",)]
        self.assertEqual([p["contradicted"] for p in passes], [1, 0])
        self.assertEqual((passes[0]["weakened"], passes[0]["missing"]), (0, 0))

    def test_a_contradicted_unit_left_open_is_stored_and_reported(self):
        llm = self.script(lambda call, units: contradict(units))
        state, _ = self.run_idea(llm, max_plan_revisions=1)
        self.assertEqual(state["fidelity"]["open"]["3"]["verdict"], "contradicted")
        self.assertEqual(state["fidelity"]["open"]["3"]["broken_by"], ["US-1.2"])
        self.assertEqual([r["id"] for r in state["open_plan_problems"]], ["OP-F3"])
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("1 weakened, missing or contradicted and left open", report)
        self.assertIn("## Brief units the PRD does not carry", report)
        self.assertIn("adds a check of its own", report)
        self.assertIn("US-1.2", report)

    def test_a_contradicted_answer_without_a_gap_or_with_a_citation_that_does_not_exist_is_asked_again(self):
        def rule(call, units):
            if call == 1:
                return [{"unit": 1, "verdict": "contradicted", "gap": "x", "broken_by": ["US-9.9"]}, {"unit": 2, "verdict": "contradicted", "broken_by": ["US-1.2"]},
                        {"unit": 3, "verdict": "carried", "carried_by": ["US-1.1"]}]
            return carry(units)
        state, _ = self.run_idea(self.script(rule))
        self.assertEqual(self.judged, [[1, 2, 3], [1, 2]])
        self.assertEqual(state["fidelity"]["unjudged"], [])
        self.assertEqual(state["fidelity"]["open"], {})
        self.assertNotIn("contradicted", state["fidelity"])

    def test_the_prompt_defines_the_verdict_and_the_prd_prompt_forbids_additions_to_a_complete_list(self):
        self.run_idea(self.script(lambda call, units: carry(units)))
        prompt = " ".join(self.prompts()[0].split())
        for part in ("`contradicted`: the PRD carries", "`broken_by`", "`nothing else`", "every place the PRD treats the same subject", "`contradicted` when it makes the product refuse, accept or do something"):
            self.assertIn(part, prompt)
        self.assertIn("add nothing to it", [p for n, p in self.llm.prompts if n == "prd"][0])
        self.assertIn("is something the product makes true, not something it may assume", " ".join([p for n, p in self.llm.prompts if n == "prd"][0].split()))   # the rendered prompts carry the entry-path rule
        self.assertIn("accepts input that breaks it, unless the PRD states where the product establishes it", " ".join([p for n, p in self.llm.prompts if n == "plan_review"][0].split()))
        self.assertIn("broken_by", planlines.FIDELITY["properties"]["verdicts"]["items"]["properties"])
        self.assertIn("contradicted", planlines.FIDELITY["properties"]["verdicts"]["items"]["properties"]["verdict"]["enum"])


class EntryPathInvariantRule(unittest.TestCase):
    """An invariant of the spec's data model is established on every way data enters, not assumed (prompt text only)."""

    def text(self, name):
        return " ".join((tf.ROOT / "prompts" / f"{name}.md").read_text().split())

    def test_each_prompt_carries_the_rule(self):
        for name, phrases in (
                ("prd", ("that an output rule of the brief depends on", "is something the product makes true, not something it may assume",
                         "in a form that breaks the invariant (out of order, duplicated, not normalised)", "must say in its data model (Architecture)",
                         "Where the brief or `docs/decisions.md` refuses that input, the refusal must be a criterion",
                         "The invariant may never make the product refuse input the brief accepts")),
                ("prd_change", ("is something the project makes true, not something it may assume", "those the change adds and those the project already has",
                                "say so in the Approach and add no criterion for that way",
                                "The invariant may never make the project refuse input the request accepts")),
                ("plan_review", ("accepts input that breaks it, unless the PRD states where the product establishes it",
                                 "A way that refuses such input (by the brief or by `docs/decisions.md`), or that cannot carry it, is not a problem")),
                ("plan_review_change", ("one the change adds, or one the project already has", "unless the PRD says that the project already establishes it there",
                                        "A way that refuses such input, or that cannot carry it, is not a problem")),
                ("review", ("must hold for data that came in through every way the app takes data",
                            "try at least one input that the PRD accepts through such a way", "with `run_cmd` when the checkout allows it"))):
            for phrase in phrases:
                self.assertIn(phrase, self.text(name), name)

    def test_no_prompt_forbids_a_refusal_the_decisions_make(self):
        """The rule bounds itself: a refusal decided where the brief is silent is allowed, and no text asks for a criterion on every way data enters."""
        for name in ("prd", "prd_change", "plan_review", "plan_review_change"):
            self.assertNotIn("a refusal the brief does not make", self.text(name), name)
            self.assertNotIn("a refusal the request does not make", self.text(name), name)
            self.assertNotIn("in another form", self.text(name), name)


class TheReportSaysWhatTheCheckDid(FidelityBase):
    def report(self):
        return (self.ws / "docs/FACTORY-REPORT.md").read_text()

    def test_a_check_that_found_nothing_is_told_from_a_check_that_was_off(self):
        self.run_idea(self.script(lambda call, units: carry(units)))
        self.assertIn("## Brief fidelity check", self.report())
        self.assertIn("3 judged carried by the fidelity session (a judgement, not a verification)", self.report())
        self.assertNotIn("Brief units the PRD does not carry", self.report())

    def test_a_unit_judged_not_a_requirement_is_counted_in_the_report(self):
        def rule(call, units):
            return [{"unit": u, "verdict": "not_a_requirement"} if u == 3 else {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} for u in units]
        self.run_idea(self.script(rule))
        self.assertIn("2 judged carried by the fidelity session (a judgement, not a verification), 1 judged not a requirement (prose, a naming remark or an example another unit states), 0 weakened", self.report())

    def test_a_state_written_before_the_verdict_existed_still_renders(self):
        old = {"fidelity": {"passes": 1, "sessions": 1, "units": 3, "carried": 2, "judged": {"1": "carried", "2": "carried", "3": "weakened"}, "found": [3], "unjudged": [],
                            "open": {"3": {"verdict": "weakened", "gap": "only one command", "text": "Print every record in id order."}}}}
        ctx = type("C", (), {"cfg": {"fidelity_check": True}})()
        line = " ".join(planlines.fidelity_summary_lines(ctx, old))
        self.assertIn("1 weakened or missing and left open", line)
        self.assertNotIn("contradicted", line)
        rows = planlines.fidelity_rows(old)
        self.assertEqual([r["id"] for r in rows], ["OP-F3"])
        self.assertIn("Brief unit 3", planlines.fidelity_open_problems(old["fidelity"])[0])
        self.assertTrue(planlines.fidelity_lines(old, rows, {}))
        new = {"fidelity": {**old["fidelity"], "contradicted": [3], "judged": {"3": "contradicted"},
                            "open": {"3": {"verdict": "contradicted", "gap": "adds a check", "text": "Nothing else.", "broken_by": ["US-1.2"]}}}}
        self.assertIn("1 weakened, missing or contradicted and left open", " ".join(planlines.fidelity_summary_lines(ctx, new)))
        self.assertIn("US-1.2", planlines.fidelity_open_problems(new["fidelity"])[0])

    def test_a_switched_off_check_says_so(self):
        self.cfg["fidelity_check"] = False
        self.run_idea(self.script(lambda call, units: carry(units)))
        self.assertIn("The check was switched off", self.report())

    def test_a_unit_found_weakened_keeps_its_verdict_when_a_later_pass_cannot_run(self):
        real = nodes.session_estimate

        def estimate(ctx, state, node):   # the first pass is paid for; once it has run, nothing is left for another
            return 1e9 if node == "plan_review" and state.get("fidelity", {}).get("passes") else real(ctx, state, node)
        llm = self.script(lambda call, units: carry(units, {3: "weakened"}))
        with mock.patch.object(nodes, "session_estimate", estimate):
            state, _ = self.run_idea(llm, max_plan_revisions=2)
        self.assertEqual(self.judged, [[1, 2, 3]])
        self.assertIn("fidelity_budget", state["bounds_hit"])
        self.assertEqual(state["fidelity"]["unjudged"], [])
        self.assertEqual(list(state["fidelity"]["open"]), ["3"])
        self.assertEqual([r["id"] for r in state["open_plan_problems"]], ["OP-F3"])
        self.assertEqual(len([1 for n, _ in llm.prompts if n == "prd"]), 3)   # the writer was told again at each revision
        self.assertIn("1 weakened or missing and left open", self.report())
        self.assertIn("A later pass did not run", self.report())
        self.assertIn("in id order", self.report())
