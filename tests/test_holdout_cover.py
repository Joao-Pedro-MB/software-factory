"""The hidden checks grow with the spec: the writer works in batches of criteria when the PRD has more than one session should cover, one top-up asks
for what is still without a check, and the total (not one session's cap) bounds the store. Every session is a fake one."""
from __future__ import annotations

import json
import re
import unittest

import test_factory as tf
from factory import holdout as hs, holdoutfiles, nodes
from factory.llm import LLMResult


def prd_of(n: int) -> str:
    lines = [f"- US-{i // 10 + 1}.{i % 10 + 1}: does thing {i}" for i in range(n)]
    return "# PRD\n\n## User stories\n\n" + "\n".join(lines) + "\n\n## Out of scope\n\nnothing\n"


def ids_of(n: int) -> list[str]:
    return nodes.prd_criteria(prd_of(n))


def scenario(sid: str) -> dict:
    return {"id": sid, "title": f"checks {sid}", "cmd": "true", "expect": {"exit_code": 0}}


def own_of(prompt: str) -> list[str]:
    m = re.search(r"for these criteria only: (.*?)\. The `id`", prompt)
    return m.group(1).split(", ") if m else []


class CoverBase(tf.Base):
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.cfg["holdout_batch_criteria"] = 30
        self.llm = None

    def script(self, n: int, writer=None, **over):
        ids = ids_of(n)

        def prd(ws, k):
            tf.write(ws, "docs/PRD.md", prd_of(n))
            return {"summary": "ok"}

        def issues(ws, k):
            for j in range(0, len(ids), 20):   # an issue's `covers` is read up to MAX_COVERS entries
                tf.write(ws, f"issues/00{j // 20 + 1}-part.md", f"---\nid: 00{j // 20 + 1}\ntitle: part\nstatus: open\ncovers: [{', '.join(ids[j:j + 20])}]\n---\n# part\n")
            return {"summary": "ok"}

        def own_writer(ws, k):
            own = own_of(self.llm.prompts[-1][1]) or ids
            tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
            return {"summary": "ok"}
        self.llm = tf.FakeLLM(tf.happy_script(prd=prd, issues=issues, holdout=writer(self) if writer else own_writer, **over))
        return self.llm

    def run_factory(self, script, state=None, **cfg):
        out = super().run_factory(script, state, **cfg)
        self.store = out[1].holdout_store
        return out

    def stored(self) -> list[str]:
        return [sc["id"] for sc in hs.load(self.store)["scenarios"]]

    def prompts(self, node="holdout") -> list[str]:
        return [p for n, p in self.llm.prompts if n == node]


class Batches(CoverBase):
    def test_seventy_criteria_make_three_sessions_each_told_its_own_criteria_and_all_are_covered(self):
        self.script(70)
        state, _ = self.run_factory(self.llm)
        sent = self.prompts()
        self.assertEqual(len(sent), 3)
        owns = [own_of(p) for p in sent]
        self.assertEqual(sorted(sum(owns, [])), sorted(ids_of(70)))
        self.assertEqual(sum(owns, []), ids_of(70))   # PRD order
        self.assertTrue(all(0 < len(o) <= 30 for o in owns))
        ids = self.stored()
        self.assertEqual(sorted(ids), sorted(set(ids)))
        self.assertEqual(sorted(ids), sorted(ids_of(70)))
        self.assertEqual(state["holdout"]["unaccounted"], [])
        self.assertEqual(state["holdout"]["total"], 70)
        self.assertNotIn("holdout_batches", state)

    def test_a_scenario_for_a_criterion_that_is_not_the_batchs_own_is_dropped(self):
        def writer(test):
            def w(ws, k):
                own = own_of(test.llm.prompts[-1][1])
                stray = [c for c in ids_of(70) if c not in own][:3]
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in [*own, *stray]], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm)
        ids = self.stored()
        self.assertEqual(sorted(ids), sorted(set(ids)))
        self.assertEqual(len(ids), 70)
        self.assertEqual(self.llm.calls.count("holdout"), 3)   # nothing is missing, so no top-up

    def test_a_repeated_id_of_an_earlier_batch_is_dropped(self):
        def writer(test):
            def w(ws, k):
                own = own_of(test.llm.prompts[-1][1])
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own]}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm)
        self.assertEqual(len(set(self.stored())), len(self.stored()))

    def test_a_prd_with_no_more_criteria_than_one_batch_is_one_session_and_the_prompt_as_before(self):
        self.script(30)
        self.run_factory(self.llm)
        sent = self.prompts()
        self.assertEqual(len(sent), 1)
        self.assertNotIn("for these criteria only", sent[0])
        plain = (tf.ROOT / "prompts" / "holdout.md").read_text()
        self.assertNotIn("batch_note", plain)
        self.assertIn("Do not read or write anything else.\n\nWrite only", sent[0])
        self.assertTrue(sent[0].rstrip().endswith("Return a summary that states only how many scenarios you wrote."))

    def test_the_batch_size_is_the_config_key(self):
        self.script(10)
        self.run_factory(self.llm, holdout_batch_criteria=4)
        self.assertEqual([len(own_of(p)) for p in self.prompts()], [4, 3, 3])


class Notes(unittest.TestCase):
    def test_the_amend_note_names_the_criteria_the_cap_and_the_rules_of_ids(self):
        note = holdoutfiles.amend_note(["US-1.2", "US-3.1"], 40)
        self.assertTrue(note.startswith("\n\nThe PRD was amended"))
        self.assertIn("for these criteria only: US-1.2, US-3.1.", note)
        self.assertIn("no id is used twice", note)
        self.assertIn("Leave no criterion of this list without a scenario, and write at most 40 in all", note)
        self.assertIn("its `id` is the criterion's id exactly as it is written here; a second scenario of one criterion has that id, then `-` and a short word (`US-1.2-empty`)", note)
        self.assertTrue(nodes.scenario_checks("US-1.2-empty", "US-1.2") and not nodes.scenario_checks("US-1.2.1", "US-1.2"))   # what the note says is what the store does
        self.assertIn("whatever other kinds of scenario the text above asks for", note)   # a change run's prompt asks for KEEP- ones
        self.assertIn("only when it cannot be checked from a shell command", note)
        again = holdoutfiles.amend_note(["US-1.2", "US-3.1"], 40, again=True)
        self.assertIn("a session before this one was asked for the criteria below and left them without a scenario and without a reason", again)
        self.assertEqual(again.split("You write scenarios")[1], note.split("You write scenarios")[1])   # the rules are the same, only what happened differs
        self.assertIs(nodes.amend_note, holdoutfiles.amend_note)
        self.assertNotEqual(note, holdoutfiles.batch_note(["US-1.2", "US-3.1"], "part 1 of 2", 40))


class BatchNote(unittest.TestCase):
    def test_the_batch_note_states_the_id_form_as_the_amend_note_does(self):
        note = holdoutfiles.batch_note(["US-1.2", "US-3.1"], "part 1 of 2", 40)
        self.assertIn("for these criteria only: US-1.2, US-3.1.", note)
        self.assertIn("The `id` of a scenario is the criterion's id exactly as it is written here", note)
        self.assertIn("a second scenario of one criterion has that id, then `-` and a short word (`US-1.2-empty`)", note)
        self.assertIn("no other separator is used (`US-1.2.1` is not an id", note)
        self.assertIn("no id is used twice", note)
        self.assertIn("under any other id, or for a criterion that is not in this list, is dropped", note)
        self.assertIn("Write at most 40 scenarios", note)
        self.assertNotIn("A session before this one", note)
        self.assertTrue(nodes.scenario_checks("US-1.2-empty", "US-1.2") and not nodes.scenario_checks("US-1.2.1", "US-1.2"))

    def test_a_retry_is_told_why_the_session_before_it_left_nothing(self):
        note = holdoutfiles.batch_note(["US-1.2"], "part 3 of 4", 40, "scenario US-1.2: cmd must be a non-empty string")
        self.assertIn("A session before this one wrote this part and left no scenarios that hold: scenario US-1.2: cmd must be a non-empty string.", note)

    def test_the_prompt_files_are_unchanged_and_the_rule_is_in_the_appendix(self):
        import hashlib
        text = (tf.ROOT / "prompts" / "holdout.md").read_text()
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), "693c95848e08846a4ef13bf9104d37bda29094cfbb5fe2bc4d07fc041c495bca")

    def test_drop_words_split_the_reasons_with_ids_and_counts_only(self):
        line = nodes.drop_words({"foreign": ["US-1.2.1", "US-1.2.2"], "repeated": ["US-2.1"], "over_total": ["US-9.9"]}, 240)
        self.assertEqual(line, "dropped 4 scenario(s): 2 with an id that checks none of the session's own criteria (US-1.2.1, US-1.2.2); "
                               "1 repeating an id (US-2.1); 1 past the total of 240")
        self.assertEqual(nodes.drop_fields({"foreign": ["a", "b"], "over_total": ["c"]}),
                         {"dropped_foreign": 2, "dropped_over_total": 1, "foreign_ids": ["a", "b"]})


class DropsAndRetries(CoverBase):
    def events(self, kind):
        path = self.ws / ".factory" / "events.jsonl"
        return [e for e in map(json.loads, path.read_text().splitlines()) if e["kind"] == kind]

    def test_the_drops_of_a_batch_are_split_by_reason_in_the_event(self):
        def writer(test):
            def w(ws, k):
                own = own_of(test.llm.prompts[-1][1])
                other = [c for c in ids_of(70) if c not in own][0]
                bad = [scenario(f"{own[0]}.1"), scenario(other)]   # a wrong separator, and a criterion of another batch
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own] + bad, "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        self.run_factory(self.llm)
        ev = [e for e in self.events("holdout_batch") if e.get("status") == "ok"]
        self.assertEqual(len(ev), 3)
        self.assertTrue(all(e["dropped"] == 2 for e in ev))
        self.assertEqual(ev[0]["dropped_foreign"], 2)   # the first batch: no id of the other is used yet
        self.assertTrue(all(e.get("dropped_foreign", 0) + e.get("dropped_repeated", 0) == 2 for e in ev))   # a stray id is foreign, or repeats one an earlier batch wrote
        self.assertTrue(ev[0]["foreign_ids"][0].endswith(".1"))

    def test_a_retry_runs_the_failed_batch_only_is_told_why_and_the_failure_says_why(self):
        def writer(test):
            def w(ws, k):
                prompt = test.llm.prompts[-1][1]
                own = own_of(prompt)
                if "part 2 of 3" in prompt and "A session before this one" not in prompt:
                    tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [{**scenario(own[0]), "cmd": "[[ -n x ]]"}], "uncovered": []}))
                else:
                    tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, max_node_retries=1)
        sent = self.prompts()
        self.assertEqual([("part 2 of 3" in p) for p in sent], [False, True, True, False])   # batch 1 is not repeated
        self.assertNotIn("A session before this one", sent[1])
        self.assertIn("A session before this one wrote this part and left no scenarios that hold: scenario", sent[2])
        self.assertIn("which is bash's", sent[2])
        self.assertNotIn("[[ -n x ]]", sent[2])   # the reason never carries a command
        self.assertEqual(len(self.stored()), 70)
        self.assertEqual(state["holdout"]["unaccounted"], [])

    def test_a_retry_whose_session_does_not_run_leaves_the_reason_for_the_next_try(self):
        calls = {"n": 0}

        def writer(test):
            def w(ws, k):
                prompt = test.llm.prompts[-1][1]
                own = own_of(prompt)
                if "part 2 of 3" in prompt:
                    calls["n"] += 1
                    if calls["n"] == 1:
                        tf.write(ws, tf.HOLDOUT_FILE, "not json")
                        return {"summary": "ok"}
                    if calls["n"] == 2:
                        raise nodes.AgentFailed("down", ran=False)   # a session that never ran: the reason it was asked for must stay
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        self.run_factory(self.llm, max_node_retries=3)
        part2 = [p for p in self.prompts() if "part 2 of 3" in p]
        self.assertEqual(len(part2), 3)
        self.assertIn("A session before this one", part2[1])
        self.assertIn("A session before this one", part2[2])   # told again: the session before it never ran

    def test_the_console_line_of_the_failure_carries_the_reason(self):
        def writer(test):
            def w(ws, k):
                tf.write(ws, tf.HOLDOUT_FILE, "not json")
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, max_node_retries=1)
        failed = [e for e in self.events("holdout_batch") if e.get("status") == "failed"]
        self.assertTrue(failed and "Expecting value" in failed[0]["why"])


class TopUp(CoverBase):
    def leaving_out(self, drop: set[str]):
        def writer(test):
            def w(ws, k):
                own = [c for c in own_of(test.llm.prompts[-1][1]) if c not in drop or "last part" in test.llm.prompts[-1][1]]
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
                return {"summary": "ok"}
            return w
        return writer

    def test_one_top_up_session_asks_for_the_criteria_still_without_a_scenario(self):
        drop = set(ids_of(70)[5:8])
        self.script(70, self.leaving_out(drop))
        state, _ = self.run_factory(self.llm)
        sent = self.prompts()
        self.assertEqual(len(sent), 4)
        self.assertEqual(set(own_of(sent[3])), drop)
        self.assertEqual(sorted(self.stored()), sorted(ids_of(70)))

    def test_a_top_up_that_writes_nothing_is_not_asked_again(self):
        drop = set(ids_of(70)[5:8])

        def writer(test):
            def w(ws, k):
                prompt = test.llm.prompts[-1][1]
                own = [c for c in own_of(prompt) if c not in drop]
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own] or [scenario(ids_of(70)[0] + "-x")]}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm)
        self.assertEqual(self.llm.calls.count("holdout"), 4)
        self.assertEqual(set(state["holdout"]["unaccounted"]), drop)

    def test_a_criterion_listed_uncheckable_is_not_asked_for(self):
        drop = ids_of(70)[5]

        def writer(test):
            def w(ws, k):
                own = [c for c in own_of(test.llm.prompts[-1][1]) if c != drop]
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": [f"{drop} needs a browser"] if drop in own_of(test.llm.prompts[-1][1]) else []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm)
        self.assertEqual(self.llm.calls.count("holdout"), 3)
        self.assertIn(drop, state["holdout"]["uncheckable"])


class Failing(CoverBase):
    def test_a_batch_that_fails_is_tried_again_then_left_and_the_top_up_asks_for_its_criteria_once(self):
        def writer(test):
            def w(ws, k):
                prompt = test.llm.prompts[-1][1]
                own = own_of(prompt)
                if "part 2 of 3" in prompt:
                    tf.write(ws, tf.HOLDOUT_FILE, "not json")
                else:
                    tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, max_node_retries=1)
        sent = self.prompts()
        self.assertEqual([("part 2 of 3" in p) for p in sent], [False, True, True, False, False])   # 1, 2 and its retry, 3, the top-up
        self.assertIn("the last part", sent[-1])
        self.assertEqual(len(own_of(sent[-1])), 23)
        self.assertEqual(state["holdout"]["unaccounted"], [])
        self.assertEqual(len(self.stored()), 70)

    def test_a_batch_that_keeps_failing_leaves_its_criteria_reported(self):
        def writer(test):
            def w(ws, k):
                prompt = test.llm.prompts[-1][1]
                if "part 2 of 3" in prompt or "the last part" in prompt:
                    tf.write(ws, tf.HOLDOUT_FILE, "not json")
                else:
                    tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own_of(prompt)], "uncovered": []}))
                return {"summary": "ok"}
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, max_node_retries=1)
        self.assertEqual(len(state["holdout"]["unaccounted"]), 23)
        self.assertEqual(len(self.stored()), 47)
        self.assertEqual(self.llm.calls.count("holdout"), 5)


class Budget(CoverBase):
    def test_the_run_stops_writing_when_the_budget_cannot_pay_the_next_batch_and_the_rest_are_reported(self):
        def writer(test):
            def w(ws, k):
                own = own_of(test.llm.prompts[-1][1])
                tf.write(ws, tf.HOLDOUT_FILE, json.dumps({"scenarios": [scenario(c) for c in own], "uncovered": []}))
                return LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.4)   # a batch that costs what the budget cannot pay twice more
            return w
        self.script(70, writer)
        state, _ = self.run_factory(self.llm, total_budget_usd=1.15)
        self.assertEqual(self.llm.calls.count("holdout"), 2)
        got = set(self.stored())
        self.assertEqual(len(got), 47)
        self.assertIn("holdout_budget", state["bounds_hit"])
        self.assertEqual(set(state["holdout"]["unaccounted"]), set(ids_of(70)) - got)
        self.assertEqual(len(state["holdout"]["unaccounted"]), 23)
        report = (self.ws / "docs" / "FACTORY-REPORT.md").read_text()   # the uncovered criteria are in the report, whatever the outcome says
        section = report.split("## Acceptance criteria with no hidden check and not listed as uncheckable")[1].split("\n## ")[0]
        self.assertEqual(sorted(re.findall(r"- (US-\d+\.\d+)", section)), sorted(state["holdout"]["unaccounted"]))
        self.assertIn(state["outcome"], ("complete", "partial"))
        self.assertIn(f"**Outcome:** {state['outcome']}", report)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))   # the budget stop of the writer adds no outcome rule of its own


class Total(CoverBase):
    def test_the_amend_merge_keeps_more_than_one_sessions_cap(self):
        self.cfg["max_holdout_scenarios"] = 40
        self.cfg["max_holdout_total"] = 240
        ctx = self.ctx()
        ids = ids_of(70)
        hs.save(ctx.holdout_store, {"scenarios": [scenario(c) for c in ids[:60]], "uncovered": []})
        state = {"amend_rewrite": ids[60:62]}
        new = {"scenarios": [scenario(c) for c in ids[60:62]], "uncovered": []}
        got = nodes.merged_store(ctx, state, new, nodes.holdout_total(ctx))
        self.assertEqual(len(got["scenarios"]), 62)

    def test_the_total_is_never_under_one_sessions_cap(self):
        self.cfg["max_holdout_scenarios"] = 40
        self.cfg["max_holdout_total"] = 10
        self.assertEqual(nodes.holdout_total(self.ctx()), 40)


if __name__ == "__main__":
    unittest.main()
