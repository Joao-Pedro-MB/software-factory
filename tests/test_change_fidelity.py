"""The brief fidelity check in a change run: the request (the whole ticket of a queue) is the brief, the change's PRD the spec. Through the real graph with
the fake sessions of `test_change`, `test_change_ship` and `test_change_queue` (imported as modules, so that their classes are not collected a second time)."""
from __future__ import annotations

import hashlib
import re
from unittest import mock

import test_change as tc
import test_change_queue as tq
import test_change_ship as ts
import test_factory as tf
from factory import change, nodes

REQUEST = "Add a farewell function.\n\nIt prints every record in id order, in every command that prints records.\n\nIt exits with code 2 on a missing file.\n"
FULL = tc.change_prd()


MARKER = "request-to-spec fidelity check"
TICKET = ("# Repeated ids are accepted\n\nWe noticed last week that the list command shows the same id twice.\n\nSteps to reproduce:\n\n1. run `app add a` twice\n\n"
          "Actual:\n```\nTraceback (most recent call last):\n  File \"app.py\", line 3, in add\n    raise KeyError(name)\nKeyError: a\n```\n\n"
          "Expected: adding an id that exists is rejected with exit code 3.\n")


def verdicts(prompt: str, bad: dict | None = None) -> dict:
    units = [int(m) for m in re.findall(r"^(\d+)\. ", prompt.split("Give EVERY unit")[1], re.M)]
    bad = bad or {}
    return {"verdicts": [{"unit": u, "verdict": bad[u], "gap": "only for one command"} if u in bad else
                         {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} for u in units]}


class Base(ts.ShipBase):
    extras = ()

    def setUp(self):
        super().setUp()
        self.cfg["fidelity_check"] = True
        self.judged: list[str] = []
        self.versions: list[str] = []

    def plan(self, rule=lambda call, prompt: verdicts(prompt), review=lambda k: {"approved": True, "problems": []}):
        """The plan review and the fidelity judge in one script entry: `review(k)` is the k-th review's answer, `rule(call, prompt)` the judge's."""
        reviews = []

        def plan_review(ws, n):
            prompt = self.llm.prompts[-1][1]
            if MARKER in prompt or "brief-to-spec fidelity check" in prompt:
                self.judged.append(prompt)
                return rule(len(self.judged), prompt)
            reviews.append(prompt)
            return review(len(reviews))
        return plan_review

    def prd(self, texts):
        def prd(ws, n):
            self.versions.append(self.llm.prompts[-1][1])
            tf.write(ws, "docs/PRD.md", texts[min(n, len(texts)) - 1])
            return {"summary": "ok"}
        return prd

    def run_request(self, request=REQUEST, rule=lambda call, prompt: verdicts(prompt), texts=(FULL,), review=lambda k: {"approved": True, "problems": []}, **over):
        self.cfg["use_holdouts"] = True
        self.held: list[str] = []

        def holdout(ws, n):   # what the hidden checks are written from
            self.held.append((ws / "docs/PRD.md").read_text())
            return tc.writer(tc.NEW_BYE, tc.BYE_B)(ws, n)
        script = self.script(**{"implement": self.implement, "holdout": holdout, "review": ts.REVIEW_OK,
                                "plan_review": self.plan(rule, review), "prd": self.prd(list(texts)), **over})
        return self.change(request, script=script)

    def report(self) -> str:
        return (self.cws() / "docs/FACTORY-REPORT.md").read_text()

    def writeup(self) -> str:
        return (self.cws() / ".factory/CHANGE-REVIEW.md").read_text()


class Repair(Base):
    def test_a_spec_that_drops_a_statement_is_sent_back_and_repaired(self):
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "weakened"} if call == 1 else {}), texts=(FULL, FULL))
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(len(self.judged), 2)
        self.assertIn("2. It prints every record in id order", self.judged[0])
        self.assertNotIn("1. ", self.judged[1].split("Give EVERY unit")[1])   # the re-check judges only the open unit
        self.assertIn("2. It prints", self.judged[1])
        self.assertEqual(len(self.versions), 2)
        self.assertIn("Request statement 2", self.versions[1])
        self.assertIn("in id order", self.versions[1])
        self.assertEqual(state["fidelity"]["open"], {})
        self.assertEqual((state["plan_revisions"], state["fidelity_rounds"]), (0, 1))   # the repair used the round of its own
        self.assertNotIn("open_plan_problems", state)
        self.assertEqual(state["node"], "END")
        self.assertEqual(self.llm.calls[:5], ["survey", "prd", "plan_review", "plan_review", "prd"])
        self.assertLess(self.llm.calls.index("plan_review"), self.llm.calls.index("holdout"))
        self.assertIn("1 of them were found weakened or missing first and repaired in the spec", self.writeup())
        self.assertIn("The request was split into 3 units", self.report())
        self.assertNotIn("open-plan-problems", " ".join(self.tracked()))

    def test_a_contradicted_statement_is_sent_back_with_the_request_wins_text_and_repaired(self):
        def rule(call, p):
            units = [int(m) for m in re.findall(r"^(\d+)\. ", p.split("Give EVERY unit")[1], re.M)]
            return {"verdicts": [{"unit": u, "verdict": "contradicted", "gap": "adds a check of its own", "broken_by": ["US-1.1"]} if (u == 2 and call == 1) else
                                 {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} for u in units]}
        code = self.run_request(rule=rule, texts=(FULL, FULL))
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(len(self.judged), 2)
        self.assertIn("Request statement 2", self.versions[1])
        self.assertIn("The request wins", self.versions[1])
        self.assertIn("adds a check of its own", self.versions[1])
        self.assertEqual(state["fidelity"]["open"], {})
        self.assertEqual(state["fidelity"]["contradicted"], [2])
        self.assertEqual(state["fidelity_rounds"], 1)
        self.assertIn("1 of them were found weakened, missing or contradicted first and repaired in the spec", self.writeup())

    def test_a_contradicted_statement_with_no_gap_is_not_accepted_and_asked_again(self):
        def rule(call, p):
            if call == 1:
                return {"verdicts": [{"unit": 2, "verdict": "contradicted", "broken_by": ["US-1.1"]}]}
            return verdicts(p)
        code = self.run_request(rule=rule)
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state()["fidelity"]["open"], {})
        self.assertGreaterEqual(len(self.judged), 2)
        self.assertIn("2. It prints", self.judged[1])

    def test_a_contradicted_statement_still_open_is_in_the_report_and_the_writeup(self):
        def rule(call, p):
            units = [int(m) for m in re.findall(r"^(\d+)\. ", p.split("Give EVERY unit")[1], re.M)]
            return {"verdicts": [{"unit": u, "verdict": "contradicted", "gap": "adds a check of its own", "broken_by": ["US-1.1"]} if u == 3 else
                                 {"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} for u in units]}
        code = self.run_request(rule=rule, texts=(FULL, FULL))
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state()["fidelity"]["open"]["3"]["verdict"], "contradicted")
        self.assertIn("1 weakened, missing or contradicted and left open", self.writeup())
        self.assertIn("adds a check of its own", self.report())
        self.assertIn("US-1.1", self.report())

    def test_a_statement_still_open_after_the_round_is_reported_and_the_run_goes_on_as_a_build_does(self):
        code = self.run_request(rule=lambda call, p: verdicts(p, {3: "missing"}), texts=(FULL, tc.change_prd(kind="feature", criteria=2)))
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["node"], "END")
        self.assertEqual(list(state["fidelity"]["open"]), ["3"])
        self.assertIn("fidelity_rounds", state["bounds_hit"])
        self.assertNotIn("plan_revisions", state["bounds_hit"])
        self.assertIn("## Brief units the PRD does not carry", self.report())
        self.assertIn("exits with code 2", self.report())
        self.assertIn("1 weakened or missing and left open", self.writeup())
        self.assertIn("unit 3", self.writeup())
        self.assertNotIn("docs/open-plan-problems.md", self.tracked())

    def test_a_review_that_rejects_the_spec_at_the_bound_still_stops_the_run(self):
        self.cfg["change_max_plan_revisions"] = 1
        self.run_request(review=lambda k: {"approved": False, "problems": ["the criteria contradict each other"]})
        self.assertNotEqual(self.state()["node"], "END")
        self.assertEqual(self.held, [])   # no PRD was ever approved: nothing was written from it


class RestoresTheContradictedList(Base):
    def test_the_approved_state_decides_which_units_were_found_contradicted(self):
        for saved, want in (({"open": {}}, []), ({"open": {}, "contradicted": [2]}, [2])):
            state = {"change": {"approved_fid": saved}, "fidelity": {"open": {"3": {}}, "contradicted": [3]}}
            with mock.patch.object(change, "note_header"), mock.patch.object(nodes, "bound_hit"):
                nodes.restore_approved_prd(None, state)
            self.assertEqual(state["fidelity"]["contradicted"], want)
            self.assertEqual(state["fidelity"]["open"], {})
        self.assertIn("contradicted", nodes.FIDELITY_KEPT)


class Bounded(Base):
    def test_a_unit_that_stays_open_costs_one_repair_round_not_a_chain_of_them(self):
        code = self.run_request(rule=lambda call, p: verdicts(p, {3: "weakened"}), texts=(FULL, FULL))
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(self.llm.calls.count("prd"), 2)
        self.assertEqual(self.llm.calls.count("plan_review"), 4)   # two reviews, two judges: the check off costs one review and one PRD
        self.assertEqual(state["node"], "END")
        self.assertEqual(list(state["fidelity"]["open"]), ["3"])
        self.assertEqual(state["plan_revisions"], 0)   # the review's own rounds were not used up
        self.assertIn("exits with code 2", self.report())

    def test_the_rounds_are_a_setting_and_zero_judges_and_reports_only(self):
        self.cfg["change_fidelity_rounds"] = 0
        self.run_request(rule=lambda call, p: verdicts(p, {3: "weakened"}))
        self.assertEqual(self.llm.calls.count("prd"), 1)
        self.assertEqual(len(self.judged), 1)
        self.assertEqual(list(self.state()["fidelity"]["open"]), ["3"])
        self.assertIn("exits with code 2", self.report())

    def test_open_units_of_a_change_are_not_handed_to_the_planner_or_the_review(self):
        self.run_request(rule=lambda call, p: verdicts(p, {3: "weakened"}))
        state = self.state()
        self.assertNotIn("open_plan_problems", state)
        for node, prompt in self.llm.prompts:
            if node in ("issues", "implement", "review"):
                self.assertNotIn("OP-F", prompt, node)
                self.assertNotIn("Request statement", prompt, node)
        self.assertIn("were not told", self.report())

    def test_the_review_approving_the_first_prd_and_rejecting_the_repair_keeps_the_approved_one(self):
        approved, rewrite = tc.change_prd(), tc.change_prd(criteria=3)
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "weakened"}), texts=(approved, rewrite),
                                review=lambda k: {"approved": True, "problems": []} if k == 1 else {"approved": False, "problems": ["US-1.3 contradicts US-1.1"]})
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["node"], "END")
        self.assertEqual(self.held, [approved])   # the hidden checks are written from the approved PRD
        self.assertEqual((self.cws() / "docs/PRD.md").read_text(), approved)
        self.assertEqual(list(state["fidelity"]["open"]), ["2"])
        self.assertIn("fidelity_rounds", state["bounds_hit"])
        self.assertEqual(self.llm.calls.count("prd"), 2)
        self.assertIn("the PRD the plan review approved", " ".join(sh_log(self.cws())))
        self.assertIn("1 weakened or missing and left open", self.writeup())
        self.assertIn("3 statement(s) of the request: 2 judged carried", self.writeup())   # the verdicts of the PRD that stays, not of the repair that went
        self.assertIn("1 weakened or missing and left open", self.writeup())
        self.assertIn("2 judged carried by the fidelity session", self.report())
        self.assertIn("ended. The issue planner and the review were not told", self.report())

    def test_the_request_statements_reach_the_prd_writer_only_after_a_plan_was_approved(self):
        for rounds in (0, 1):
            self.setUp()
            self.cfg["change_fidelity_rounds"] = rounds
            code = self.run_request(rule=lambda call, p: verdicts(p, {3: "weakened"}), texts=(FULL, FULL, FULL),
                                    review=lambda k: {"approved": False, "problems": ["US-1.2 is not checkable"]} if k == 1 else {"approved": True, "problems": []})
            self.assertEqual(code, 0, self.out + self.err)
            self.assertIn("US-1.2 is not checkable", self.versions[1])
            self.assertNotIn("Request statement", self.versions[1], rounds)   # the review's rejection of a PRD nobody approved carries only the review's problems
            self.assertEqual(any("Request statement 3" in v for v in self.versions), rounds == 1, rounds)
            self.assertEqual(self.state()["fidelity_rounds"] if rounds else self.state().get("fidelity_rounds", 0), rounds)

    def test_a_repair_that_also_writes_another_file_is_put_away_for_the_approved_prd(self):
        approved = tc.change_prd()

        def prd(ws, n):
            tf.write(ws, "docs/PRD.md", approved if n == 1 else tc.change_prd(criteria=2) + "\n- US-1.2 is stricter\n")
            if n == 2:
                tf.write(ws, "notes.txt", "stray\n")
            return {"summary": "ok"}
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "weakened"}), prd=prd)
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state()["node"], "END")
        self.assertEqual(self.llm.calls.count("prd"), 2)
        self.assertEqual((self.cws() / "docs/PRD.md").read_text(), approved)
        self.assertNotIn("notes.txt", self.tracked())
        self.assertEqual(list(self.state()["fidelity"]["open"]), ["2"])

    def test_a_repair_session_that_fails_for_another_reason_keeps_the_approved_prd_with_no_retries_left(self):
        self.cfg["max_node_retries"] = 0
        approved = tc.change_prd()

        def prd(ws, n):
            if n == 2:
                return tf.LLMResult(ok=False, error="the session broke", cost_usd=0.01)
            tf.write(ws, "docs/PRD.md", approved)
            return {"summary": "ok"}
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "weakened"}), prd=prd)
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.state()["node"], "END")
        self.assertEqual((self.cws() / "docs/PRD.md").read_text(), approved)
        self.assertEqual(list(self.state()["fidelity"]["open"]), ["2"])

    def test_a_repair_the_prd_step_refuses_for_the_criteria_cap_keeps_the_approved_prd(self):
        approved = tc.change_prd()
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "missing"}), texts=(approved, tc.change_prd(criteria=16)))
        self.assertEqual(code, 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["node"], "END")
        self.assertEqual(self.llm.calls.count("prd"), 2)   # refused once, not retried
        self.assertEqual(self.held, [approved])
        self.assertEqual(list(state["fidelity"]["open"]), ["2"])
        self.assertEqual(self.llm.calls.count("plan_review"), 2)   # the approved PRD was not reviewed a second time

    def test_a_repair_that_changes_the_header_is_put_away_for_the_approved_prd(self):
        approved = tc.change_prd(kind="feature", changes="none")
        code = self.run_request(rule=lambda call, p: verdicts(p, {2: "missing"}), texts=(approved, tc.change_prd(kind="fix", changes="the greeting", criteria=3)))
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual((self.cws() / "docs/PRD.md").read_text(), approved)
        ch = self.state()["change"]
        self.assertEqual((ch["kind_of_change"], ch["changes"]), ("feature", []))
        self.assertEqual(list(self.state()["fidelity"]["open"]), ["2"])

    def test_the_repair_is_told_to_touch_only_the_criterion_of_the_statement(self):
        self.run_request(rule=lambda call, p: verdicts(p, {2: "weakened"} if call == 1 else {}), texts=(FULL, FULL))
        told = self.versions[1]
        self.assertIn("Add or strengthen only the criterion for this statement", told)
        self.assertIn("Do not touch the `Changes:` header", told)


def sh_log(ws) -> list[str]:
    return tc.sh(ws, "log", "--format=%s").splitlines()


class Context(Base):
    def test_a_bug_ticket_judged_by_the_change_prompt_with_its_fence_joined_to_the_line_that_introduces_it(self):
        def rule(call, prompt):
            return {"verdicts": [{"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} if u == 5 else {"unit": u, "verdict": "not_a_requirement"}
                                 for u in [int(m) for m in re.findall(r"^(\d+)\. ", prompt.split("Give EVERY unit")[1], re.M)]]}
        self.assertEqual(self.run_request(request=TICKET, rule=rule), 0, self.out + self.err)
        prompt = self.judged[0]
        self.assertIn(MARKER, prompt)
        self.assertNotIn("brief-to-spec fidelity check", prompt)
        listed = prompt.split("Give EVERY unit")[1].split("A request is mostly")[0]
        lines = re.findall(r"^\d+\. .*$", listed, re.M)
        self.assertEqual(len(lines), 5, lines)
        self.assertTrue(lines[3].startswith("4. Actual:") and "Traceback" in lines[3], lines)   # the fence is part of the unit that introduces it
        self.assertFalse([l for l in lines if re.match(r'\d+\. (File|Traceback|KeyError)', l)], lines)
        self.assertEqual(self.llm.calls.count("prd"), 1)   # context is not a requirement: nothing is sent back
        self.assertEqual(self.state()["fidelity"]["open"], {})
        self.assertEqual(self.state()["node"], "END")

    def test_the_write_up_and_the_report_account_for_every_unit_of_a_ticket_with_context(self):
        def rule(call, prompt):
            return {"verdicts": [{"unit": u, "verdict": "carried", "carried_by": ["US-1.1"]} if u == 5 else {"unit": u, "verdict": "not_a_requirement"}
                                 for u in [int(m) for m in re.findall(r"^(\d+)\. ", prompt.split("Give EVERY unit")[1], re.M)]]}
        self.run_request(request=TICKET, rule=rule)
        line = [l for l in self.writeup().splitlines() if "Request fidelity check" in l][0]
        self.assertIn("5 statement(s) of the request: 1 judged carried by the spec", line)
        self.assertIn("4 judged not a requirement (context, steps, logs)", line)
        nums = [int(n) for n in re.findall(r"(\d+) (?:judged|weakened|not judged)", line)]
        self.assertEqual(sum(nums), 5, line)
        report = self.report()
        self.assertIn("split into 5 units", report)
        self.assertIn("1 judged carried by the fidelity session (a judgement, not a verification), 4 judged not a requirement (context, steps, logs and the like), 0 weakened or missing and left open", report)

    def test_the_change_prompt_says_what_a_request_that_only_describes_is(self):
        text = (tf.ROOT / "prompts/fidelity_change.md").read_text()
        self.assertIn("A unit that only describes the present or the past is `not_a_requirement`", " ".join(text.split()))
        self.assertIn("$units", text)
        # pinned: changed on purpose only (2026-12-19: the fifth verdict `contradicted` added; before it, the first version, for the check of a change run's request; fidelity.md is the build's and is not read by a change run)
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), "7276089a87cc819355a4048caa005f506c4982b0a19cd90f6693ba943cbc16be")

    def test_a_build_still_uses_the_briefs_prompt(self):
        self.assertIn("brief-to-spec fidelity check", (tf.ROOT / "prompts/fidelity.md").read_text())


class Outage(Base):
    def test_an_outage_in_the_first_fidelity_session_leaves_the_check_to_be_made_again(self):
        down = tf.LLMResult(ok=False, error="down", cost_usd=0.1, infra=True)
        self.cfg["max_infra_retries"] = 4
        self.assertEqual(self.run_request(rule=lambda call, p: down if call == 1 else verdicts(p)), 0, self.out + self.err)
        self.assertEqual(len(self.judged), 2)   # the rerun judges every unit
        self.assertIn("3 judged carried", self.writeup())
        self.assertIn("3 judged carried by the fidelity session", self.report())

    def test_a_check_no_session_judged_says_so_in_both_places(self):
        real = nodes.session_estimate
        with mock.patch.object(nodes, "session_estimate", lambda ctx, state, node: 1e9 if node == "plan_review" and state.get("fidelity") is not None else real(ctx, state, node)):
            self.run_request()
        self.assertEqual(self.judged, [])
        self.assertIn("did not run: no session judged the request", self.writeup())
        self.assertIn("The check did not run: no fidelity session judged the request", self.report())
        self.assertNotIn("A later pass did not run", self.report())


class Fences(Base):
    def test_a_request_that_is_only_a_fence_is_judged_when_the_minimum_allows_one_unit(self):
        self.cfg["change_fidelity_min_units"] = 1
        self.assertEqual(self.run_request(request="```\nlist prints: 1 a\n2 b\n```\n"), 0, self.out + self.err)
        self.assertEqual(len(self.judged), 1)
        self.assertIn("1. list prints: 1 a 2 b", self.judged[0])

    def test_a_request_that_is_only_a_fence_is_one_unit_below_the_default_minimum_and_says_so(self):
        self.run_request(request="```\nlist prints: 1 a\n2 b\n```\n")
        self.assertEqual(self.judged, [])
        self.assertIn("The request has 1 statement(s)", self.writeup())


class Config(tc.ChangeBase):
    def test_a_minimum_or_a_round_count_that_is_no_whole_number_is_refused_before_anything_is_spent(self):
        for key, bad in (("change_fidelity_min_units", 0), ("change_fidelity_min_units", "two"), ("change_fidelity_min_units", True),
                         ("change_fidelity_rounds", -1), ("change_fidelity_rounds", 1.5)):
            self.assertIn(key, change.check_config({**self.cfg, key: bad}) or "", (key, bad))
        self.assertIsNone(change.check_config({**self.cfg, "change_fidelity_min_units": 1, "change_fidelity_rounds": 0}))
        self.cfg["change_fidelity_rounds"] = -1
        self.assertNotEqual(self.change("add a farewell"), 0)
        self.assertEqual(self.llm.calls, [])


class Cost(Base):
    def test_a_spec_that_carries_everything_costs_one_judging_session_and_no_repair(self):
        self.assertEqual(self.run_request(), 0, self.out + self.err)
        self.assertEqual(len(self.judged), 1)
        self.assertEqual(self.llm.calls.count("prd"), 1)
        self.assertEqual(self.llm.calls[:4], ["survey", "prd", "plan_review", "plan_review"])
        self.assertIn("3 statement(s) of the request: 3 judged carried", self.writeup())
        self.assertIn(MARKER, self.judged[0])
        self.assertIn("3 judged carried by the fidelity session (a judgement, not a verification)", self.report())
        self.assertNotIn("Brief units the PRD does not carry", self.report())

    def test_a_one_line_request_skips_the_session_and_says_why(self):
        self.assertEqual(self.run_request(request="fix the repeated id bug"), 0, self.out + self.err)
        self.assertEqual(self.judged, [])
        self.assertEqual(self.llm.calls.count("plan_review"), 1)
        self.assertIn("did not run: The request has 1 statement(s), fewer than the 2", self.writeup())
        self.assertIn("## Brief fidelity check", self.report())
        self.assertIn("fewer than the 2 that are judged (`change_fidelity_min_units`)", self.report())

    def test_the_minimum_is_a_setting(self):
        self.cfg["change_fidelity_min_units"] = 1
        self.run_request(request="fix the repeated id bug")
        self.assertEqual(len(self.judged), 1)

    def test_a_request_below_a_raised_minimum_is_not_judged(self):
        self.cfg["change_fidelity_min_units"] = 4
        self.run_request()
        self.assertEqual(self.judged, [])
        self.assertEqual(self.state()["fidelity"]["units"], 3)


class Switch(Base):
    def test_with_the_switch_off_the_session_calls_are_those_of_a_run_without_the_check(self):
        self.cfg["fidelity_check"] = False
        self.assertEqual(self.run_request(), 0, self.out + self.err)
        off = list(self.llm.calls)
        self.assertEqual(off, ["survey", "prd", "plan_review", "holdout", "implement", "review"])
        self.assertEqual(self.judged, [])
        self.assertNotIn("fidelity", self.state())
        self.assertIn("did not run (`fidelity_check = false`)", self.writeup())
        self.assertIn("The check was switched off", self.report())

    def test_a_one_statement_request_has_the_same_calls_with_the_check_on_and_off(self):
        self.run_request(request="fix the repeated id bug")
        on = list(self.llm.calls)
        self.setUp()
        self.cfg["fidelity_check"] = False
        self.run_request(request="fix the repeated id bug", )
        self.assertEqual(on, self.llm.calls)


class Ticket(tq.QueueBase):
    def test_a_ticket_with_a_body_is_the_brief_as_a_whole(self):
        self.cfg["fidelity_check"] = True
        seen = []

        def plan(ws, n):
            prompt = self.llm.prompts[-1][1]
            if MARKER in prompt:
                seen.append(prompt)
                return verdicts(prompt)
            return {"approved": True, "problems": []}
        self.ticket("01-ids.md", "# Fix ids\n\nRepeated ids are rejected with exit code 3.\n\n- the list prints in id order\n- the export prints in id order too\n")
        self.assertEqual(self.queue(plan_review=plan), 0, self.out + self.err)
        self.assertEqual(len(seen), 1)
        listed = seen[0].split("Give EVERY unit")[1]
        self.assertIn("1. Repeated ids are rejected with exit code 3.", listed)
        self.assertIn("2. the list prints in id order", listed)
        self.assertIn("3. the export prints in id order too", listed)
        self.assertNotIn("Fix ids", listed)   # a heading is no statement
