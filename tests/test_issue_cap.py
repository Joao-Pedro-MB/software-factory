"""The planning session wrote more issue files than `max_issues` allows: a planning error it can correct (a retry that names the count, the cap and
the files over it), and a file over the cap that names no criterion and plans nothing is removed, not deferred (`issue_stub_drop`, on by default; the count is retried by `issue_cap_retry`). Every session is a fake one."""
from __future__ import annotations

import json
import unittest

import test_change as tc
import test_factory as tf
from factory import gitops, nodes
from factory.graph import END, FAILED, RunStopped

REAL_BODY = "\nAdd the thing to the screen, write its tests and show a message when it is empty.\n"


def nine(ninth: str, covers_ninth: str | None = None, first_covers="US-1.1, US-1.2, US-2.3", attempts=None, mark="", extra=None):
    """An `issues` agent that writes eight issues (the first claims every criterion) and a ninth with `ninth` as its body; `attempts` says what the
    n-th attempt writes instead (a callable of n returning the number of files)."""
    def issues(ws, n):
        count = attempts(n) if attempts else 9
        for i in range(1, count + 1):
            covers = first_covers if i == 1 else (covers_ninth if i == 9 and covers_ninth else None)
            front = (f"covers: [{covers}]\n" if covers else "") + (extra or {}).get(i, "")
            body = ninth if i == 9 else f"\nWork on part {i}.{mark}\n"
            name = "009-placeholder" if i == 9 else f"00{i}-thing-{i}"
            tf.write(ws, f"issues/{name}.md", f"---\nid: 00{i}\ntitle: thing {i}\nstatus: open\n{front}---\n# thing {i}\n{body}")
        return {"summary": "ok"}
    return issues


def script(**over):
    return tf.criteria_script(**{"issues": nine("placeholder\n"), **over})


class Plans(unittest.TestCase):
    required = ["US-1.1", "US-1.2"]

    def test_the_rule(self):
        stub = lambda text: nodes.plans_nothing(text, self.required)
        fm = "---\nid: 009\nstatus: open\n---\n# thing\n"
        self.assertTrue(stub(fm + "placeholder\n"))
        self.assertTrue(stub(fm))
        self.assertTrue(stub("placeholder"))
        self.assertTrue(stub(fm + "TODO\n\n  tbd  \n"))
        self.assertTrue(stub(fm + "n/a\n"))
        self.assertTrue(stub(fm + "None. None. none none none none none\n"))   # longer than the length bound, but only stub words
        self.assertFalse(stub(fm + "None. but wire the settings page to the store\n"))
        self.assertFalse(stub(fm + "Rename the module and update the README so that it matches.\n"))   # a chore: a real body
        self.assertFalse(stub(fm + "see US-1.2\n"))   # names a criterion the spec has (anywhere in the text)
        self.assertTrue(stub(fm + "see US-7.7\n"))    # an id the spec does not have names nothing
        self.assertFalse(stub("---\nid: 009\ncovers: [US-1.1]\nstatus: open\n---\n"))
        self.assertTrue(nodes.plans_nothing(fm + "x", []))   # a spec with no criterion ids: the body decides alone

    def test_the_body_leaves_out_frontmatter_headings_and_spacing(self):
        self.assertEqual(nodes.issue_body("---\nid: 1\ntitle: a long title here\n---\n# Heading\n\n  one   two \n## Sub\nthree\n"), "one two three")
        self.assertEqual(nodes.issue_body("no frontmatter\n---\nrest"), "no frontmatter --- rest")


class OverCap(tf.Base):
    def events(self, ctx):
        return [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]

    def issues_prompts(self):
        return [tf.before_retry_text(p) for n, p in self.llm.prompts if n == "issues"]

    def test_nine_files_with_a_placeholder_are_retried_with_the_count_the_cap_and_the_file_and_eight_end_complete(self):
        state, ctx = self.run_factory(script(issues=nine("placeholder\n", attempts=lambda n: 9 if n == 1 else 8)), max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        first, second = self.issues_prompts()
        self.assertNotIn("the cap is 8", first)
        self.assertIn("You wrote 9 issue files; the cap is 8: the files over it are issues/009-placeholder.md. "
                      "Plan the same acceptance criteria in at most 8 issues, and write no placeholder or empty file.", second)
        self.assertEqual((state["node"], state["outcome"]), (END, "complete"))
        self.assertEqual(len(self.statuses()), 8)
        self.assertNotIn("dropped_issues", state)
        self.assertEqual(len(state["planned_issues"]), 8)

    def test_retries_spent_and_the_ninth_is_a_stub_it_is_dropped_logged_reported_and_the_run_is_complete(self):
        state, ctx = self.run_factory(script(), max_issues=8, max_node_retries=0, issue_stub_drop=True)
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertEqual((state["node"], state["outcome"]), (END, "complete"), state.get("partial_reasons"))
        self.assertEqual(state["partial_reasons"] if "partial_reasons" in state else [], [])
        self.assertNotIn("009-placeholder.md", self.statuses())
        self.assertNotIn("009-placeholder.md", gitops.git(self.ws, "ls-files", "issues"))
        self.assertNotIn("009-placeholder.md", gitops.git(self.ws, "log", "--all", "--name-only", "--format="))   # never committed
        self.assertEqual(state["dropped_issues"], ["009-placeholder.md"])
        self.assertNotIn("009-placeholder.md", state["planned_issues"])
        self.assertEqual(len(state["planned_issues"]), 8)
        ev = [e for e in self.events(ctx) if e["kind"] == "issue_dropped"]
        self.assertEqual([e["issue"] for e in ev], ["009-placeholder.md"])
        self.assertNotIn("deferred", [e.get("status") for e in self.events(ctx) if e["kind"] == "issue_status"])
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("## Issue files dropped", report)
        self.assertIn("- issues/009-placeholder.md", report)
        self.assertIn("deferred: 0", report)
        self.assertEqual(gitops.git(self.ws, "status", "--porcelain"), "")

    def test_by_default_a_stub_ninth_file_twice_is_retried_once_then_dropped_and_the_build_is_complete(self):
        state, ctx = self.run_factory(script(), max_issues=8)   # defaults: retry on, drop on
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))
        self.assertIn("## Issue files dropped", (self.ws / "docs/FACTORY-REPORT.md").read_text())

    def test_with_the_drop_off_a_stub_ninth_file_twice_is_retried_once_then_deferred_and_the_build_is_partial(self):
        state, ctx = self.run_factory(script(), max_issues=8, issue_stub_drop=False)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertNotIn("dropped_issues", state)
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("partial", ["1 issue(s) deferred"]))
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("deferred: 1", report)
        self.assertNotIn("Issue files dropped", report)

    def test_a_planner_that_writes_nine_real_issues_every_time_costs_two_sessions_not_three(self):
        state, _ = self.run_factory(script(issues=nine(REAL_BODY)), max_issues=8, max_node_retries=2)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertEqual(state["outcome"], "partial")

    def test_the_drop_alone_without_the_retry_drops_at_once(self):
        state, _ = self.run_factory(script(), max_issues=8, issue_cap_retry=False, issue_stub_drop=True)
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))

    def test_the_retry_and_the_drop_are_on_by_default(self):
        import tomllib
        cfg = tomllib.loads((tf.ROOT / "config.toml").read_text())
        self.assertEqual((cfg["issue_cap_retry"], cfg["issue_stub_drop"]), (True, True))

    def test_the_drop_is_logged(self):
        _, ctx = self.run_factory(script(), max_issues=8, max_node_retries=0, issue_stub_drop=True)
        self.assertIn("  issues: dropped 009-placeholder.md: it claims no acceptance criterion and plans nothing", (ctx.log_dir / "run.log").read_text())

    def test_retries_spent_and_the_ninth_claims_a_criterion_it_is_deferred_and_the_build_is_partial_as_ever(self):
        state, ctx = self.run_factory(tf.criteria_script(issues=nine(REAL_BODY, covers_ninth="US-2.3", first_covers="US-1.1, US-1.2")), max_issues=8, max_node_retries=0)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertNotIn("dropped_issues", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 issue(s) deferred", state["partial_reasons"])
        self.assertIn("009-placeholder.md", state["planned_issues"])

    def test_a_stub_file_that_names_a_criterion_is_work_and_is_deferred(self):
        state, _ = self.run_factory(tf.criteria_script(issues=nine("placeholder\n", covers_ninth="US-2.3", first_covers="US-1.1, US-1.2")), max_issues=8, max_node_retries=0)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertEqual(state["outcome"], "partial")

    def test_retries_spent_and_the_ninth_has_a_real_body_but_no_criterion_it_is_deferred_not_dropped(self):
        state, _ = self.run_factory(script(issues=nine(REAL_BODY)), max_issues=8, max_node_retries=0)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertNotIn("dropped_issues", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 issue(s) deferred", state["partial_reasons"])

    def test_a_stub_within_the_cap_is_left_as_it_always_was(self):
        state, _ = self.run_factory(script(issues=nine("placeholder\n")), max_issues=9)
        self.assertIn("009-placeholder.md", self.statuses())
        self.assertNotIn("dropped_issues", state)
        self.assertEqual(self.llm.calls.count("issues"), 1)

    def test_a_retry_that_still_writes_nine_stub_ends_with_the_drop(self):
        state, _ = self.run_factory(script(), max_issues=8, max_node_retries=1, issue_stub_drop=True)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))

    def test_the_budget_of_retries_is_shared_with_the_other_reasons(self):
        def issues(ws, n):
            out = nine("placeholder\n")(ws, n)
            if n == 1:   # the first attempt also leaves a criterion unclaimed
                tf.write(ws, "issues/001-thing-1.md", "---\nid: 001\ntitle: t\nstatus: open\ncovers: [US-1.1]\n---\n# t\nWork on part 1.\n")
            return out
        state, _ = self.run_factory(script(issues=issues), max_issues=8, max_node_retries=1)
        first, second = self.issues_prompts()
        self.assertIn("the cap is 8", second)
        self.assertIn("claimed by no issue: US-1.2, US-2.3", second)
        self.assertEqual(self.llm.calls.count("issues"), 2)

    def test_the_switch_off_is_as_it_was_nothing_retried_dropped_or_reported(self):
        state, ctx = self.run_factory(script(), max_issues=8, issue_cap_retry=False, issue_stub_drop=False)
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertNotIn("dropped_issues", state)
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(state["partial_reasons"], ["1 issue(s) deferred"])
        self.assertNotIn("issue_dropped", [e["kind"] for e in self.events(ctx)])
        self.assertNotIn("Issue files dropped", (self.ws / "docs/FACTORY-REPORT.md").read_text())
        self.assertIn("009-placeholder.md", state["planned_issues"])

    def test_a_resumed_run_does_not_bring_the_file_back(self):
        state, ctx = self.run_factory(script(), max_issues=8, max_node_retries=0, issue_stub_drop=True)
        saved = json.loads(ctx.state_path.read_text())
        self.assertEqual(saved["dropped_issues"], ["009-placeholder.md"])
        saved["node"] = "implement"   # what a resume of a run stopped after the backlog does
        saved.pop("tag", None)
        state, _ = self.run_factory(tf.criteria_script(issues=tf.NO_ANSWER), state=saved, max_issues=8, max_node_retries=0, issue_stub_drop=True)
        self.assertEqual(self.llm.calls.count("issues"), 0)
        self.assertNotIn("009-placeholder.md", self.statuses())
        self.assertNotIn("009-placeholder.md", state["planned_issues"])
        self.assertEqual(state["dropped_issues"], ["009-placeholder.md"])


def judging(*, drop=(), keep=(), reason="a duplicate of 003-thing-3.md"):
    """An `issue_prune` session that answers `not_needed` for the files in `drop` and `needed` for those in `keep` (names as the node shows them)."""
    def session(ws, n):
        return {"files": [{"file": f, "verdict": "not_needed", "reason": reason} for f in drop]
                         + [{"file": f, "verdict": "needed", "criterion": "US-1.2", "reason": "work no kept issue covers"} for f in keep]}
    return session


DUPLICATE = "\nImplement thing 3 again: the same screen and the same tests, written out a second time.\n"


class Judged(tf.Base):
    """A file over the cap that the rule does not settle goes to one cheap session; the code's guardrails stand whatever it says."""

    def prune_calls(self):
        return self.llm.calls.count("issue_prune")

    def events(self, ctx):
        return [json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()]

    def run9(self, session, ninth=DUPLICATE, covers_ninth=None, first_covers="US-1.1, US-1.2, US-2.3", **cfg):
        return self.run_factory(tf.criteria_script(issues=nine(ninth, covers_ninth=covers_ninth, first_covers=first_covers), issue_prune=session),
                                max_issues=8, **{"max_node_retries": 0, **cfg})

    def test_a_duplicate_judged_not_needed_is_dropped_the_run_is_complete_and_the_reason_is_reported(self):
        state, ctx = self.run9(judging(drop=["009-placeholder.md"]))
        self.assertEqual(self.prune_calls(), 1)
        self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))
        self.assertIn("a duplicate of 003-thing-3.md", state["dropped_reasons"]["009-placeholder.md"])
        self.assertNotIn("009-placeholder.md", self.statuses())
        self.assertNotIn("009-placeholder.md", state["planned_issues"])
        report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
        self.assertIn("- issues/009-placeholder.md: judged by a session: a duplicate of 003-thing-3.md", report)
        self.assertIn("a session's judgement, not a verification", report)
        ev = self.events(ctx)
        self.assertEqual([(e["issue"], e["why"]) for e in ev if e["kind"] == "issue_dropped"], [("009-placeholder.md", "session")])
        self.assertEqual([e["dropped"] for e in ev if e["kind"] == "issue_judged"], [1])
        self.assertEqual(state["cost_by_node"]["issue_prune"], 0.01)
        self.assertEqual([r["node"] for r in state["sessions"]].count("issue_prune"), 1)

    def test_the_session_is_given_the_cheapest_model_no_tools_and_the_data(self):
        self.run9(judging(drop=["009-placeholder.md"]))
        self.assertEqual(self.llm.models["issue_prune"], "claude-haiku-5-5")
        self.assertEqual(self.llm.tools["issue_prune"], [])
        prompt = dict(self.llm.prompts)["issue_prune"]
        self.assertIn("009-placeholder.md", prompt)
        self.assertIn("US-2.3: ", prompt)
        self.assertIn("claimed by: 001-thing-1.md", prompt)
        self.assertNotIn("002-thing-2.md:\n", prompt)   # a kept issue is listed, not shown as a file over the cap

    def test_a_file_that_claims_a_criterion_nobody_else_claims_is_never_dropped_whatever_the_session_says(self):
        state, _ = self.run9(judging(drop=["009-placeholder.md"]), covers_ninth="US-2.3", first_covers="US-1.1, US-1.2")
        self.assertEqual(self.prune_calls(), 0)   # it is not even shown
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertEqual(state["outcome"], "partial")
        self.assertNotIn("dropped_issues", state)

    def test_a_kept_file_is_never_dropped_and_a_name_that_is_not_over_the_cap_is_ignored(self):
        state, _ = self.run9(judging(drop=["003-thing-3.md", "nowhere.md"]))
        self.assertIn("003-thing-3.md", self.statuses())
        self.assertEqual((state["outcome"], self.statuses()["009-placeholder.md"]), ("partial", "deferred"))

    def test_needed_a_missing_answer_garbage_or_a_failed_session_defer_as_before(self):
        cases = {"needed": judging(keep=["009-placeholder.md"]), "empty": lambda ws, n: {"files": []},
                 "garbage": lambda ws, n: {"files": "x"}, "no reason": lambda ws, n: {"files": [{"file": "009-placeholder.md", "verdict": "not_needed"}]},
                 "bad verdict": lambda ws, n: {"files": [{"file": "009-placeholder.md", "verdict": "maybe", "reason": "r"}]},
                 "failed": lambda ws, n: tf.LLMResult(ok=False, error="the session broke")}
        for label, session in cases.items():
            with self.subTest(label):
                self.tearDown(); self.setUp()
                state, _ = self.run9(session)
                self.assertEqual(self.prune_calls(), 1)
                self.assertEqual((state["node"], self.statuses()["009-placeholder.md"], state["outcome"]), (END, "deferred", "partial"))
                self.assertNotIn("dropped_issues", state)

    def test_the_budget_guard_refusing_the_session_defers_the_file(self):
        state, _ = self.run9(judging(drop=["009-placeholder.md"]), total_budget_usd=0.4)
        self.assertEqual(self.prune_calls(), 0)
        self.assertEqual(self.statuses().get("009-placeholder.md"), "deferred")

    def test_a_mechanical_stub_is_dropped_without_a_session(self):
        state, _ = self.run9(judging(drop=["009-placeholder.md"]), ninth="placeholder\n")
        self.assertEqual(self.prune_calls(), 0)
        self.assertEqual((state["outcome"], state["dropped_reasons"]["009-placeholder.md"]), ("complete", "rule: it claims no acceptance criterion and plans nothing"))

    def test_the_switch_off_asks_nobody(self):
        state, _ = self.run9(judging(drop=["009-placeholder.md"]), issue_stub_drop=False)
        self.assertEqual(self.prune_calls(), 0)
        self.assertEqual((state["outcome"], self.statuses()["009-placeholder.md"]), ("partial", "deferred"))

    def test_there_is_one_session_in_a_run(self):
        state, _ = self.run9(judging(keep=["009-placeholder.md"]))
        self.assertEqual(state["issue_prune"], {"files": 1, "answered": True})
        calls = self.prune_calls()
        from factory import nodes as n
        self.assertEqual(n.judge_over_cap.__name__, "judge_over_cap")
        self.assertEqual(calls, 1)

    def test_a_retry_that_ends_the_node_sends_nothing_to_the_session_and_a_second_plan_that_fits_neither(self):
        state, _ = self.run_factory(tf.criteria_script(issues=nine(DUPLICATE, attempts=lambda n: 9 if n == 1 else 8), issue_prune=judging(drop=["009-placeholder.md"])), max_issues=8)
        self.assertEqual(self.prune_calls(), 0)   # plan 2 fits the cap: nothing is over it
        self.assertEqual(state["outcome"], "complete")

    def test_a_stop_in_the_session_keeps_the_committed_plan_and_a_resume_asks_only_the_judge(self):
        def stop(ws, n):
            raise RunStopped("the test stops the run here")
        state, ctx = self.run9(stop)
        self.assertEqual(state["node"], FAILED)
        self.assertEqual(self.llm.calls.count("issues"), 1)
        saved = json.loads(ctx.state_path.read_text())
        self.assertNotIn("issue_prune", saved)
        self.assertEqual(saved["issue_judge"], {"over": ["009-placeholder.md"]})
        self.assertIn("issues/009-placeholder.md", gitops.git(self.ws, "ls-tree", "-r", "--name-only", "HEAD").split())   # committed, deferred
        saved["node"] = saved.pop("failed_at")
        state, _ = self.run_factory(tf.criteria_script(issues=nine(DUPLICATE), issue_prune=judging(drop=["009-placeholder.md"])), state=saved, max_issues=8, max_node_retries=0)
        self.assertEqual(self.llm.calls.count("issues"), 0)   # the planner did not run again
        self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))
        self.assertNotIn("issue_judge", state)
        self.assertNotIn("009-placeholder.md", gitops.git(self.ws, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertEqual(gitops.git(self.ws, "status", "--porcelain"), "")

    def test_the_switch_turned_off_between_a_stop_and_a_resume_asks_nobody(self):
        def stop(ws, n):
            raise RunStopped("the test stops the run here")
        state, ctx = self.run9(stop)
        saved = json.loads(ctx.state_path.read_text())
        saved["node"] = saved.pop("failed_at")
        state, _ = self.run_factory(tf.criteria_script(issues=nine(DUPLICATE), issue_prune=judging(drop=["009-placeholder.md"])), state=saved, max_issues=8, max_node_retries=0, issue_stub_drop=False)
        self.assertEqual((self.prune_calls(), self.llm.calls.count("issues")), (0, 0))
        self.assertEqual((state["outcome"], self.statuses()["009-placeholder.md"]), ("partial", "deferred"))
        self.assertNotIn("issue_judge", state)

    def test_a_kill_after_the_files_were_removed_and_committed_still_records_the_drop(self):
        state, ctx = self.run9(judging(drop=["009-placeholder.md"]))
        self.assertEqual(state["outcome"], "complete")
        saved = json.loads(ctx.state_path.read_text())   # what the checkpoint before the removal held, with the drop committed since
        for k in ("dropped_issues", "dropped_reasons", "tag", "outcome", "partial_reasons"):
            saved.pop(k, None)
        saved["planned_issues"] = sorted(saved["planned_issues"] + ["009-placeholder.md"])
        saved["issue_judge"] = {"over": ["009-placeholder.md"], "judged": {"009-placeholder.md": "a duplicate of 003-thing-3.md"}}
        saved["node"], saved["issue_prune"] = "issues", {"files": 1, "answered": True}
        for k in ("bounds_hit",):
            saved.pop(k, None)
        state2, ctx2 = self.run_factory(tf.criteria_script(issues=nine(DUPLICATE), issue_prune=judging(drop=["009-placeholder.md"])), state=saved, max_issues=8, max_node_retries=0)
        self.assertEqual(self.llm.calls.count("issue_prune"), 0)
        self.assertEqual(self.llm.calls.count("issues"), 0)
        self.assertEqual(state2["dropped_issues"], ["009-placeholder.md"])
        self.assertIn("a duplicate of 003-thing-3.md", state2["dropped_reasons"]["009-placeholder.md"])
        self.assertIn("issue_dropped", [json.loads(l)["kind"] for l in (ctx2.run_dir / "events.jsonl").read_text().splitlines()])
        self.assertIn("- issues/009-placeholder.md: judged by a session", (self.ws / "docs/FACTORY-REPORT.md").read_text())
        self.assertNotIn("issue_judge", state2)

    def test_an_interrupt_in_the_session_after_plan_2_was_rejected_resumes_on_plan_1_without_planning(self):
        self.cfg["issue_stub_drop"] = True
        def interrupt(ws, n):
            raise KeyboardInterrupt
        first, second = nine(DUPLICATE, mark=" plan1"), nine(DUPLICATE, mark=" plan2")
        script = tf.criteria_script(issues=lambda ws, n: first(ws, n) if n == 1 else second(ws, n), issue_prune=interrupt)
        state = {"slug": "app", "idea": "a test app", "cost_usd": 0.0}
        with self.assertRaises(KeyboardInterrupt):
            self.run_factory(script, state=state, max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual(state["issue_judge"], {"over": ["009-placeholder.md"]})
        resumed = json.loads(json.dumps(state))
        def never(ws, n):
            raise AssertionError("the planner must not run again")
        state2, _ = self.run_factory(tf.criteria_script(issues=never, issue_prune=judging(drop=["009-placeholder.md"])), state=resumed, max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 0)
        self.assertEqual((state2["outcome"], state2["dropped_issues"]), ("complete", ["009-placeholder.md"]))
        self.assertTrue(all(" plan1" in (self.ws / "issues" / n).read_text() for n in self.statuses() if not n.startswith("009")))
        self.assertEqual(len(self.statuses()), 8)

    def test_an_outage_in_the_session_is_no_judgement_one_planning_session_and_the_file_is_deferred(self):
        outage = lambda ws, n: tf.LLMResult(ok=False, error="the API is down", infra=True, fault="outage")
        state, _ = self.run9(outage)
        self.assertEqual(self.llm.calls.count("issues"), 1)
        self.assertEqual((state["node"], state["outcome"], self.statuses()["009-placeholder.md"]), (END, "partial", "deferred"))
        self.assertNotIn("dropped_issues", state)

    def test_a_file_a_kept_issue_names_in_blocked_by_is_never_shown_or_dropped(self):
        schema = "\nSet up the database schema: the tables that issue 8 builds on, with their migrations.\n"
        state, _ = self.run_factory(tf.criteria_script(issues=nine(schema, extra={8: "blocked_by: [009]\n"}), issue_prune=judging(drop=["009-placeholder.md"])), max_issues=8, max_node_retries=0)
        self.assertEqual(self.prune_calls(), 0)
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertEqual(self.statuses()["008-thing-8.md"], "blocked")
        self.assertEqual(state["outcome"], "partial")

    def test_a_file_that_names_a_criterion_a_kept_issue_claims_is_not_shown_either(self):
        half = "\nThe rest of the work of US-1.2: the error message for a missing file and its exit code.\n"
        state, _ = self.run9(judging(drop=["009-placeholder.md"]), ninth=half)
        self.assertEqual(self.prune_calls(), 0)
        self.assertEqual((state["outcome"], self.statuses()["009-placeholder.md"]), ("partial", "deferred"))

    def test_the_session_is_shown_what_each_kept_issue_plans(self):
        self.run9(judging(drop=["009-placeholder.md"]))
        self.assertIn("plans: Work on part 3.", dict(self.llm.prompts)["issue_prune"])

    def test_a_configuration_without_the_nodes_keys_gets_the_cheap_model_and_a_small_budget(self):
        for table, key in (("models", "issue_prune"), ("node_budget_usd", "issue_prune"), ("timeouts_s", "issue_prune"), ("effort", "issue_prune")):
            self.cfg[table] = {k: v for k, v in self.cfg[table].items() if k != key}
        self.run9(judging(drop=["009-placeholder.md"]))
        self.assertEqual(self.llm.models["issue_prune"], self.cfg["models"]["ship"])
        self.assertEqual((self.cfg["node_budget_usd"]["issue_prune"], self.cfg["timeouts_s"]["issue_prune"], self.cfg["effort"]["issue_prune"]), (0.5, 300, "low"))


class KeepsPlan1(tf.Base):
    """The count is tried again once, and only a plan whose one fault is its count is kept for that: the second plan replaces it only when it is
    better (no more files than the cap, no problem of its own); otherwise plan 1 stands as it did before the attempt existed."""

    def setUp(self):
        super().setUp()
        self.cfg["issue_stub_drop"] = False   # these test the kept plan; its stub ninth file is deferred, so the plan can be told from the second one

    def plan1_texts(self):
        return {n: (self.ws / "issues" / n).read_text() for n in self.statuses()}

    def then(self, plan2):
        """An `issues` agent: plan 1 (nine files, marked `plan1`) the first time, `plan2(ws, n)` after."""
        first = nine("placeholder\n", mark=" plan1")
        return lambda ws, n: first(ws, n) if n == 1 else plan2(ws, n)

    def assertPlan1(self, state, ctx):
        self.assertEqual(len(self.statuses()), 9)
        self.assertTrue(all(" plan1" in t for n, t in self.plan1_texts().items() if not n.startswith("009")))
        self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
        self.assertEqual(state["claims"]["001-thing-1.md"], ["US-1.1", "US-1.2", "US-2.3"])
        self.assertEqual((state["outcome"], state["partial_reasons"]), ("partial", ["1 issue(s) deferred"]))
        self.assertNotIn("criteria_uncovered", state.get("bounds_hit", []))
        self.assertNotIn("issue_plan1", state)
        self.assertFalse((ctx.run_dir / "logs/issues-plan1").exists())

    def test_a_second_plan_that_drops_a_claim_does_not_replace_plan_1(self):
        worse = nine("x", attempts=lambda n: 8, first_covers="US-1.1", mark=" plan2")
        state, ctx = self.run_factory(script(issues=self.then(worse)), max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual(state["retries"].get("issues", 0), 0)   # the node's retries are not used
        self.assertPlan1(state, ctx)

    def test_a_second_plan_still_over_the_cap_does_not_replace_plan_1(self):
        state, ctx = self.run_factory(script(issues=self.then(nine("placeholder\n", mark=" plan2"))), max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertPlan1(state, ctx)

    def test_a_second_session_that_fails_leaves_plan_1_with_any_number_of_node_retries(self):
        for retries in (0, 1, 2):
            with self.subTest(retries=retries):
                self.tearDown(); self.setUp()
                bad = lambda ws, n: tf.LLMResult(ok=False, error="the session broke")
                state, ctx = self.run_factory(script(issues=self.then(bad)), max_issues=8, max_node_retries=retries)
                self.assertEqual(state["node"], END)
                self.assertEqual(self.llm.calls.count("issues"), 1 if retries == 0 else 2)
                self.assertPlan1(state, ctx)

    def test_a_second_session_that_writes_no_file_or_a_stray_one_leaves_plan_1(self):
        def stray(ws, n):
            tf.write(ws, "src/stray.py", "x = 1\n")
            return {"summary": "ok"}
        for plan2 in (lambda ws, n: {"summary": "ok"}, stray):
            with self.subTest():
                self.tearDown(); self.setUp()
                state, ctx = self.run_factory(script(issues=self.then(plan2)), max_issues=8)
                self.assertEqual(state["node"], END)
                self.assertPlan1(state, ctx)

    def test_a_clean_second_plan_replaces_plan_1(self):
        state, ctx = self.run_factory(script(issues=self.then(nine("x", attempts=lambda n: 8, mark=" plan2"))), max_issues=8)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertEqual((state["outcome"], len(self.statuses())), ("complete", 8))
        self.assertTrue(all(" plan2" in t for t in self.plan1_texts().values()))
        self.assertNotIn("issue_plan1", state)
        self.assertEqual(state["retries"].get("issues", 0), 0)

    def test_a_resume_between_the_discard_and_the_second_attempt_finds_plan_1(self):
        def stop(ws, n):
            raise RunStopped("the test stops the run here")
        state, ctx = self.run_factory(script(issues=self.then(stop)), max_issues=8)
        self.assertEqual(state["node"], FAILED)
        saved = json.loads(ctx.state_path.read_text())
        self.assertEqual(saved["issue_plan1"]["names"][0], "001-thing-1.md")
        self.assertTrue((ctx.run_dir / "logs/issues-plan1/001-thing-1.md").exists())
        saved["node"] = saved.pop("failed_at")
        state, ctx = self.run_factory(script(issues=nine("placeholder\n", mark=" plan2")), state=saved, max_issues=8)   # the resumed session writes nine again
        self.assertEqual(self.llm.calls.count("issues"), 1)   # the first plan was not written again
        self.assertPlan1(state, ctx)

    def test_a_resume_whose_second_plan_is_clean_uses_it(self):
        def stop(ws, n):
            raise RunStopped("the test stops the run here")
        state, ctx = self.run_factory(script(issues=self.then(stop)), max_issues=8)
        saved = json.loads(ctx.state_path.read_text())
        saved["node"] = saved.pop("failed_at")
        state, _ = self.run_factory(script(issues=nine("x", attempts=lambda n: 8, mark=" plan2")), state=saved, max_issues=8)
        self.assertEqual((state["outcome"], len(self.statuses())), ("complete", 8))

    def test_a_plan_with_an_uncovered_criterion_and_nine_files_takes_the_ordinary_retry(self):
        first = nine("placeholder\n", first_covers="US-1.1")
        state, _ = self.run_factory(script(issues=lambda ws, n: first(ws, n) if n == 1 else nine("placeholder\n")(ws, n)), max_issues=8, max_node_retries=2)
        self.assertEqual(self.llm.calls.count("issues"), 2)
        self.assertNotIn("issue_plan1", state)
        first_prompt, second = self.issues_prompts()
        self.assertIn("the cap is 8", second)
        self.assertIn("claimed by no issue", second)

    issues_prompts = OverCap.issues_prompts


    def test_a_resume_with_the_copy_gone_and_plan_1_uncommitted_plans_from_a_clean_tree(self):
        def stop(ws, n):
            raise RunStopped("the test stops the run here")
        _, ctx = self.run_factory(script(issues=self.then(stop)), max_issues=8)
        saved = json.loads(ctx.state_path.read_text())
        saved["node"] = saved.pop("failed_at")
        import shutil
        shutil.rmtree(ctx.run_dir / "logs/issues-plan1")
        nine("placeholder\n", mark=" plan1")(self.ws, 1)   # what a kill left: plan 1's files, uncommitted
        state, _ = self.run_factory(script(issues=nine("x", attempts=lambda n: 8, mark=" plan2")), state=saved, max_issues=8)
        self.assertEqual((state["outcome"], len(self.statuses())), ("complete", 8))
        self.assertTrue(all(" plan2" in t for t in self.plan1_texts().values()))
        self.assertNotIn("issue_plan1", state)

    def test_when_plan_1_cannot_be_kept_the_node_goes_on_as_without_a_second_attempt(self):
        from unittest import mock
        for drop in (True, False):
            with self.subTest(drop=drop):
                self.tearDown(); self.setUp()
                with mock.patch.object(nodes, "keep_plan1", return_value=False):
                    state, ctx = self.run_factory(script(), max_issues=8, issue_stub_drop=drop)
                self.assertEqual(self.llm.calls.count("issues"), 1)
                kinds = [(e["kind"], e.get("issue")) for e in (json.loads(l) for l in (ctx.run_dir / "events.jsonl").read_text().splitlines()) if e["kind"] in ("issue_dropped", "issue_status") and e.get("issue") == "009-placeholder.md"]
                report = (self.ws / "docs/FACTORY-REPORT.md").read_text()
                if drop:
                    self.assertEqual(state["dropped_issues"], ["009-placeholder.md"])
                    self.assertEqual(kinds, [("issue_dropped", "009-placeholder.md")])
                    self.assertIn("## Issue files dropped", report)
                    self.assertEqual(state["outcome"], "complete")
                else:
                    self.assertEqual(self.statuses()["009-placeholder.md"], "deferred")
                    self.assertEqual(kinds, [("issue_status", "009-placeholder.md")])
                    self.assertEqual((state["outcome"], state["partial_reasons"]), ("partial", ["1 issue(s) deferred"]))
                    self.assertNotIn("dropped_issues", state)


class DropsNamedInBlockedBy(tf.Base):
    def test_a_blocker_that_names_the_dropped_stub_is_absent_not_a_bad_entry(self):
        for retry in (False, True):
            with self.subTest(retry=retry):
                self.tearDown(); self.setUp()
                state, ctx = self.run_factory(script(issues=nine("placeholder\n", extra={8: "blocked_by: [009]\n"})), max_issues=8, issue_cap_retry=retry, issue_stub_drop=True)
                self.assertEqual(self.llm.calls.count("issues"), 2 if retry else 1)
                self.assertNotIn("blockers_invalid", state.get("bounds_hit", []))
                self.assertNotIn("invalid_blockers", state)
                self.assertEqual((state["outcome"], state["dropped_issues"]), ("complete", ["009-placeholder.md"]))
                self.assertEqual(self.statuses()["008-thing-8.md"], "done")
                self.assertIn("names the dropped 009-placeholder.md in blocked_by", (ctx.log_dir / "run.log").read_text())


class InAChangeRun(tc.ChangeBase):
    def test_a_change_run_that_plans_five_files_with_a_stub_over_its_cap_of_four_drops_it(self):
        def issues(ws, n):
            for i in range(1, 6):
                covers = "covers: [US-1.1, US-1.2, US-1.3, US-1.4, US-1.5, US-1.6]\n" if i == 1 else ""
                body = "placeholder\n" if i == 5 else f"Work on part {i} of the change.\n"
                tf.write(ws, f"issues/00{i}-part-{i}.md", f"---\nid: 00{i}\ntitle: part {i}\nstatus: open\n{covers}---\n# part {i}\n{body}")
            return {"summary": "ok"}
        self.cfg.update(max_node_retries=0, issue_stub_drop=True)
        self.change("add a farewell", script=self.script(prd=tc.prd_writer(tc.change_prd(criteria=6)), issues=issues))
        self.assertEqual(self.llm.calls.count("issues"), 1)
        state = self.state()
        self.assertEqual(state["dropped_issues"], ["005-part-5.md"])
        self.assertNotIn("005-part-5.md", state["planned_issues"])
        self.assertNotIn("issues/005-part-5.md", self.tracked())
        self.assertIn("issues/004-part-4.md", self.tracked())
        self.assertIn("issue_dropped", [e["kind"] for e in self.events()])


if __name__ == "__main__":
    unittest.main()
