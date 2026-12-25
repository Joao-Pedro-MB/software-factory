"""A new build's PRD that disagrees with the idea has a road to a repair, and a run that did not repair it is not complete. The real run: the idea printed
UNMATCHED_TRANSFER_OUT before UNMATCHED_TRANSFER_IN, a PRD criterion reversed them, code, frozen tests and hidden checks followed the PRD, the review filed the
disagreement as `minor`, and the run ended complete. A finding now says it with `idea_quote` and `prd_lines`; the amendment decides; the orchestrator files the
issue that brings code and tests after the PRD; what is left unsettled makes the run partial. Change runs are as they were.

`test_prd_amend` and `test_factory` are imported as modules, not by name, so that their test classes are not collected a second time here.
"""
from __future__ import annotations

import copy
import json
import unittest
from unittest import mock

import test_change as tc
import test_factory as tf
import test_fidelity as tfid
import test_prd_amend as pa
from factory import amendment, bench, fidelity, gitops, nodes
from factory.graph import END

NAME = "prd-contradiction-r1-1"
LINE = "docs/PRD.md:11"   # the criterion US-1.2 of `pa.PRD`: it says exit 1, the brief says 2
QUOTE = pa.BRIEF


def claim(quote=QUOTE, lines=(LINE,), **over):
    return {"severity": "minor", "title": "US-1.2 and IDEA.md disagree", "detail": "the PRD says exit 1, the idea says 2", "evidence": "",
            "idea_quote": quote, "prd_lines": list(lines), **over}


def claiming(rounds=(1,), *findings):
    def review(ws, n):
        return {"verdict": "ship", "summary": "s", "findings": copy.deepcopy(list(findings) or [claim()]) if n in rounds else []}
    return review


def settles(name=NAME, **over):
    return pa.fix(changes=[pa.change(issues=(name,), **over)])


def keeps(why="the PRD says what the idea says", name=NAME):
    def amend(ws, n):
        return {"summary": "the PRD is right", "changes": [], "unchanged": [{"issue": name, "why": why}]}
    return amend


def quiet(ws, n):
    """Delivers the two planned issues; the issue filed after an amendment finds the code right and changes nothing."""
    if n <= 2:
        tf.add_test(ws, f"work{n}")
    return {"done": True, "summary": f"did {n}"}


def record(**over):
    return {"verdict": "confirmed", "cause": "prd", "review_found": True, "prd_key": "idea|k", "prd_lines": [LINE], "round": 1, "criterion": "",
            "idea_quote": QUOTE, "prd_texts": ["- US-1.2: exits 1"], "criteria": ["US-1.2"], "spans": [11], "explanation": "e", "evidence": "", **over}


def unit(text=QUOTE, broken=("US-1.2",), verdict="contradicted"):
    return {"units": 1, "sessions": 1, "passes": 1, "unjudged": [], "open": {"2": {"verdict": verdict, "gap": "exit 1", "text": text, "broken_by": list(broken)}}}


class Claims(pa.AmendBase):
    def run_it(self, review=None, amend=None, implement=quiet, judge=None, state=None, **cfg):
        script = self.script(review=review or claiming(), implement=implement, amend=amend or settles(), amend_judge=judge or pa.judging())
        return self.build(script, state=state, **cfg)

    def reasons(self, state) -> str:
        return "\n".join(state["partial_reasons"])

    def assertUnsettled(self, state, quote=QUOTE, line=LINE):
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("1 claim(s) that the PRD disagrees with the idea", self.reasons(state))
        self.assertIn(line, self.reasons(state))
        self.assertIn(quote.rstrip("."), self.reasons(state))
        self.assertIn("idea_claim_unsettled", bench.partial_codes(state))

    def test_a_minor_finding_with_a_quote_of_the_idea_reaches_amend_and_one_issue_brings_the_code_after_the_prd(self):
        state, _ = self.run_it()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(self.llm.calls.count("amend_judge"), 1)
        self.assertEqual(self.head_prd().count("exits 1"), 0)
        (name,) = self.new_issues()
        text = self.issue(name)
        for word in ("status: done", "source: review round 1", "covers: [US-1.2]", "US-1.2", "done: true", QUOTE, "Done when"):
            self.assertIn(word, text)
        self.assertNotIn("US-1.2 and IDEA.md disagree", text)          # no words of the reviewer's title
        self.assertEqual(state["claims"][name], ["US-1.2"])
        self.assertEqual(self.llm.calls.count("implement"), 3)
        self.assertEqual(state["conflicts"][NAME]["amended"], "changed")
        self.assertEqual(state["prd_amendments"][0]["idea_issue"], name)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn("disagrees with the brief", self.prompts("amend")[0])
        self.assertIn("disagrees with the brief", self.prompts("amend_judge")[0])
        section = self.report().split("## PRD contradictions found by the review")[1].split("\n## ")[0]
        for word in (LINE, QUOTE.rstrip("."), "amended"):
            self.assertIn(word, section)

    def test_the_review_is_asked_to_compare_the_prd_with_the_idea_and_a_later_round_is_told_what_was_decided(self):
        self.run_it(amend=keeps())
        first, second = self.prompts("review")
        self.assertIn("idea_quote", first)
        self.assertIn("never `minor`", first)
        self.assertNotIn("Claims already decided", first)
        self.assertIn("Claims already decided", second)
        self.assertIn("the PRD says what the idea says", second)
        self.assertIn(QUOTE.rstrip("."), second)
        self.assertIn("idea_quote", json.dumps(self.llm.schemas["review"]))

    def test_an_invented_quote_does_not_reach_amend_and_the_review_document_says_it_was_not_found(self):
        state, _ = self.run_it(review=claiming((1,), claim("A missing file ends with exit code 7.")))
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertEqual([c for c in (state.get("conflicts") or {}).values()], [])
        self.assertIn("was not found in the idea", (self.ws / "docs/review-1.md").read_text())

    def test_a_quote_without_a_real_prd_line_is_an_ordinary_finding(self):
        state, _ = self.run_it(review=claiming((1,), claim(lines=["docs/PRD.md:999"])))
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertIn("no `prd_lines` entry", (self.ws / "docs/review-1.md").read_text())

    def test_an_amendment_given_up_leaves_the_run_partial(self):
        state, _ = self.run_it(judge=pa.judging(accept=False, reason="no"))
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertEqual(self.new_issues(), [])
        self.assertUnsettled(state)

    def test_an_answer_that_says_nothing_of_the_claim_is_not_accepted(self):
        state, _ = self.run_it(amend=lambda ws, n: {"summary": "nothing to do", "changes": [], "unchanged": []})
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertIn("needs an entry", state["prd_amendments"][0]["why"])
        self.assertUnsettled(state)

    def test_a_reason_that_is_empty_is_no_answer(self):
        state, _ = self.run_it(amend=keeps(why="  "))
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertUnsettled(state)

    def test_with_the_amendment_switched_off_the_claim_leaves_the_run_partial(self):
        state, _ = self.run_it(max_prd_amendments=0)
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertEqual(self.new_issues(), [])
        self.assertUnsettled(state)

    def test_with_no_amendment_left_the_claim_leaves_the_run_partial(self):
        state = {"slug": "app", "idea": pa.IDEA, "cost_usd": 0.0, "prd_amendments": [{"outcome": "failed"}, {"outcome": "failed"}]}
        state, _ = self.run_it(state=state)
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertUnsettled(state)

    def test_with_no_budget_for_the_repair_the_claim_leaves_the_run_partial(self):
        with mock.patch.object(nodes, "amend_stop", return_value="prd_amendment_budget"):
            state, _ = self.run_it()
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertUnsettled(state)

    def test_an_amendment_skipped_by_the_amend_node_leaves_the_run_partial(self):
        real = nodes.amend_stop
        with mock.patch.object(nodes, "amend_stop", side_effect=lambda ctx, state, judged=None: real(ctx, state, judged) if judged else "prd_amendment_budget"):
            state, _ = self.run_it()
        self.assertEqual(state["conflicts"][NAME]["amended"], "skipped")
        self.assertUnsettled(state)

    def test_a_round_that_ends_at_the_cap_keeps_the_claim(self):
        major = {"severity": "major", "title": "crashes on an empty file", "detail": "d", "evidence": "tests/test_work1.py:1"}
        state, _ = self.run_it(review=claiming((1,), claim(), major), max_prd_amendments=0, max_review_rounds=1)
        self.assertIn("review_rounds", state["bounds_hit"])
        self.assertUnsettled(state)

    def test_a_claim_of_a_later_scoped_round_takes_the_road_too(self):
        major = {"severity": "major", "title": "crashes on an empty file", "detail": "d", "evidence": "tests/test_work1.py:1"}

        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [major] if n == 1 else [claim(severity="major")] if n == 2 else []}

        def implement(ws, n):
            if n <= 3:
                tf.add_test(ws, f"work{n}")
            return {"done": True, "summary": f"did {n}"}
        state, _ = self.run_it(review=review, implement=implement, amend=settles("prd-contradiction-r2-1"))
        self.assertEqual(state["conflicts"]["prd-contradiction-r2-1"]["prd_lines"], [LINE])
        self.assertEqual(self.llm.calls.count("amend"), 1)

    def test_a_review_that_stops_for_budget_keeps_the_claim(self):
        major = {"severity": "major", "title": "crashes on an empty file", "detail": "d", "evidence": "tests/test_work1.py:1"}

        def stop(ctx, state, rnd, *a):
            state["review_budget"] = {"round": rnd, "left": 0.1, "estimated": 1.0}
            return True
        with mock.patch.object(nodes, "review_budget_stop", side_effect=stop):
            state, _ = self.run_it(review=claiming((1,), claim(), major))
        self.assertIn("review_budget", state["bounds_hit"])
        self.assertEqual(self.llm.calls.count("amend"), 0)
        self.assertUnsettled(state)

    def test_a_false_claim_leaves_the_prd_and_the_run_complete_and_the_report_has_the_reason_and_a_repeat_is_not_sent_again(self):
        state, _ = self.run_it(review=claiming((1, 2, 3)), amend=keeps("line 5 already says 2"))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.head_prd(), pa.PRD)
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(self.llm.calls.count("review"), 2)
        self.assertEqual(self.new_issues(), [])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(state["conflicts"][NAME]["amend_why"], "line 5 already says 2")
        section = self.report().split("## PRD contradictions found by the review")[1].split("\n## ")[0]
        for word in (LINE, QUOTE.rstrip("."), "left the PRD as it was", "line 5 already says 2"):
            self.assertIn(word, section)

    def test_after_unchanged_the_same_quote_with_only_lines_already_judged_is_the_same_claim(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [claim(lines=[LINE, "docs/PRD.md:5"])] if n == 1 else [claim()]}
        state, _ = self.run_it(review=review, amend=keeps())
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(len(state["conflicts"]), 1)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_a_claim_repeated_after_the_prd_was_changed_for_it_is_a_new_one(self):
        def amend(ws, n):
            return (pa.fix(old="exits 1", new="exits 3", changes=[pa.change(issues=(NAME,))]) if n == 1
                    else keeps(name="prd-contradiction-r2-1"))(ws, n)
        state, _ = self.run_it(review=claiming((1, 2)), amend=amend)
        self.assertEqual(self.llm.calls.count("amend"), 2)
        self.assertEqual(sorted(state["conflicts"]), [NAME, "prd-contradiction-r2-1"])
        self.assertIn("claim again if it still disagrees", self.prompts("review")[1])

    def test_an_old_style_contradiction_that_was_not_repaired_leaves_the_run_partial(self):
        both = {"severity": "major", "title": "The PRD contradicts itself", "detail": "5 and 11", "evidence": "docs/PRD.md:5", "prd_lines": ["docs/PRD.md:5", LINE]}
        state, _ = self.run_it(review=claiming((1,), both), judge=pa.judging(accept=False, reason="no"))
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("contradiction(s) inside the PRD", self.reasons(state))
        self.assertIn("docs/PRD.md:5 and docs/PRD.md:11", self.reasons(state))
        self.assertIn("prd_contradiction_unsettled", bench.partial_codes(state))

    def test_a_hostile_quote_and_title_are_inert_where_they_are_shown(self):
        quote = "Print `x` then closes #12, ping @admin and see [here](http://evil.example) <script> now."
        state = {"slug": "app", "idea": pa.IDEA + "\n\n" + quote, "cost_usd": 0.0}
        state, _ = self.run_it(review=claiming((1,), claim(quote, title="closes #3 @root\n## Heading ``` <b>")), max_prd_amendments=0, state=state)
        reason = self.reasons(state)
        section = self.report().split("## PRD contradictions found by the review")[1].split("\n## ")[0]
        for text in (reason, section):
            for bad in ("#12", "@admin", "](", "<script", "://", "`x`", "@root", "## Heading"):
                self.assertNotIn(bad, text)
        self.assertEqual(state["outcome"], "partial")

    def test_a_quote_may_be_a_long_line_or_a_table_row_of_the_idea(self):
        long = "The report lists " + "every account and its balance, " * 20 + "in order."
        row = "| UNMATCHED_TRANSFER_OUT | printed first |"
        idea = f"{pa.IDEA}\n\n{long}\n\n| code | order |\n|---|---|\n{row}\n"
        self.assertGreater(len(long), 400)
        for quote in (long, row):
            with self.subTest(quote=quote[:20]):
                self.setUp()
                state, _ = self.run_it(amend=settles(brief=quote), review=claiming((1,), claim(quote)), state={"slug": "app", "idea": idea, "cost_usd": 0.0})
                self.assertEqual(state["conflicts"][NAME]["amended"], "changed", state["prd_amendments"])
                self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_an_issue_filed_after_the_amendment_is_counted_for_the_budget(self):
        state = {"conflicts": {NAME: record()}}
        with mock.patch.object(nodes, "amendable_conflicts", return_value=[("001-load.md", {}), (NAME, record())]), \
                mock.patch.object(nodes, "head_issue_text", side_effect=lambda ctx, n: "x" if n.startswith("0") else ""), \
                mock.patch.object(nodes, "dependents_reopened", return_value=[]):
            self.assertEqual(nodes.amend_refiles(self.ctx(), state), 2)


class AnInexactQuote(pa.AmendBase):
    """A reviewer copies the idea without its backticks, or only the clause that matters, or adds a word to the reference: the claim is not lost (it ended the run
    `complete` with nothing said). What the claim then quotes is the idea's own whole sentence, never the part: a part can be made to say anything."""
    run_it = Claims.run_it

    # the line of the real run, shortened after its first sentence
    LINE_ = ("2. `UNMATCHED_TRANSFER_OUT <transfer_ref> <sku>` and `UNMATCHED_TRANSFER_IN <transfer_ref> <sku>` (two kinds, in this order): a transfer movement with no "
             "counterpart. Transfer movements are grouped by `transfer_ref`, `sku` and `quantity`.")
    IDEA_ = f"# Inventory\n\nAnomalies are printed in this order:\n\n1. `NEGATIVE_STOCK <sku>`: a stock below zero.\n{LINE_}\n"
    SENTENCE = LINE_[3:LINE_.index("counterpart.") + len("counterpart.")]

    def test_the_whole_sentence_is_found_from_a_part_or_without_its_marks(self):
        for q in (self.SENTENCE.replace("`", ""), self.SENTENCE.split(":")[0], self.SENTENCE.split(":")[0].replace("`", "") + ".",
                  "UNMATCHED_TRANSFER_IN <transfer_ref> <sku> (two kinds, in this order)...", "\u201c`UNMATCHED_TRANSFER_OUT <transfer_ref> <sku>` ... (two kinds, in this order)\u201d",
                  "**(Two kinds, in this order)**: a transfer movement", "2. " + self.SENTENCE):
            with self.subTest(q=q):
                self.assertEqual(amendment.idea_quote(self.IDEA_, q), self.SENTENCE)

    def test_an_exact_quote_is_as_it_was(self):
        for q in (self.LINE_, self.LINE_[3:], self.SENTENCE):
            with self.subTest(q=q):
                self.assertEqual(amendment.idea_quote(self.IDEA_, q), q)

    def test_the_part_of_a_sentence_the_idea_wraps_gives_the_whole_sentence(self):
        idea = "A tool that converts a file, and a missing file ends with exit\ncode 2 and prints nothing. It never writes."
        for q in ("a missing file ends with exit code 2", "A tool that converts a file, and a missing file ends with exit"):
            with self.subTest(q=q):
                self.assertEqual(amendment.idea_quote(idea, q), "A tool that converts a file, and a missing file ends with exit code 2 and prints nothing.")

    def test_a_part_of_a_table_row_gives_the_row(self):
        row = "| `UNMATCHED_TRANSFER_OUT` | is printed first of the two |"
        self.assertEqual(amendment.idea_quote(f"Kinds:\n\n| kind | order |\n|---|---|\n{row}\n", "UNMATCHED_TRANSFER_OUT | is printed first"), row)

    def test_a_reference_with_words_around_it_is_read(self):
        for ref in ("docs/PRD.md:11 (US-1.2)", "docs/PRD.md:11: exits 1", "/work/docs/PRD.md:11", "docs/PRD.md#L11", "`docs/PRD.md:11`", "US-1.2 (docs/PRD.md:11)", "criterion US-1.2"):
            with self.subTest(ref=ref):
                self.assertIn(11, amendment.cited_lines([ref], pa.PRD))

    def test_the_run_repairs_the_prd_and_the_amendment_is_shown_the_whole_sentence(self):
        state, _ = self.run_it(review=claiming((1,), claim("ends with exit code 2 and prints nothing", ["docs/PRD.md:11 (US-1.2)"])))
        self.assertEqual(state["conflicts"][NAME]["idea_quote"], QUOTE)
        self.assertEqual(state["conflicts"][NAME]["amended"], "changed", state.get("prd_amendments"))
        self.assertIn(QUOTE, self.prompts("amend")[0].split("disagrees with the brief (the lines")[1])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_other_forms_a_model_gives_are_found(self):
        idea = ("# Exit codes of the tool\n\nIt reads a file and\nprints __every row__ once. A bad row is\nskipped.\n\n> The owner wants no colour at all.\n\n"
                "- No `--force` flag.\n- See [the format](https://x.test/f) for the row.\n- A\\_B is printed &mdash; last of all.\n")
        for q, want in (("prints every row once", "It reads a file and prints __every row__ once."), ("No --force flag.", "No `--force` flag."),
                        ("> The owner wants no colour at all.", "The owner wants no colour at all."), ("Exit codes of the tool", "# Exit codes of the tool"),
                        ("See the format for the row", "See [the format](https://x.test/f) for the row."), ("A_B is printed \u2014 last of all", "A\\_B is printed &mdash; last of all."),
                        ("It reads a file and prints __every row__ once. A bad row is skipped.", "It reads a file and prints __every row__ once.")):
            with self.subTest(q=q):
                self.assertEqual(amendment.idea_quote(idea, q), want)
        self.assertEqual(amendment.idea_quote(idea, "It reads a file and prints __every row__ once. A bad row is an error."), "")

    def test_a_line_of_a_wrapped_sentence_never_stands_for_it(self):
        idea = "The tool must not\ndelete the files of the user. It then exits\nwith code 0."
        self.assertEqual(amendment.idea_quote(idea, "delete the files of the user. It then exits"), "The tool must not delete the files of the user.")

    def test_the_line_forms_the_fidelity_check_shows_are_read(self):
        for ref, want in (("L11", [11]), ("line 11", [11]), ("PRD:11", [11]), ("docs/PRD.md line 11", [11]), ("docs/PRD.md:L11", [11]), ("docs/PRD.md: 11", [11]),
                          ("docs/PRD.md:10,11", [10, 11]), ("docs/PRD.md:10\u201311", [10, 11]), ("docs/PRD.md:11, 2 cases", [11]), ("app.py line 11", []), ("docs/PRD.md:10, 11", [10, 11]), ("docs/PRD.md:10, 11 (US-1.2)", [10, 11]),
                          ("US-1.1\u2013US-1.2", [10, 11]), ("US-1.2\u2013exits 1", [11]), ("docs/PRD.md: 3 criteria disagree (US-1.2)", [11]), ("docs/PRD.md: 1.2 exit codes", []),
                          ("docs/PRD.md#3 Interface", [])):
            with self.subTest(ref=ref):
                self.assertEqual(amendment.cited_lines([ref], pa.PRD), want)

    def test_two_claims_about_one_sentence_and_one_line_are_both_decided(self):
        one = claim(title="US-1.2 prints a usage line", detail="the PRD lets it print")
        two = claim(title="US-1.2 exit code", detail="exit 1 against 2")
        names = [NAME, "prd-contradiction-r1-2"]

        def amend(ws, n):
            return {"summary": "right", "changes": [], "unchanged": [{"issue": i, "why": "the PRD is right"} for i in names]}
        for pair in ((one, two), (serious(**one), serious(**two)), (one, serious(**two))):
            with self.subTest(severities=[f["severity"] for f in pair]):
                self.setUp()
                state, _ = self.run_it(review=claiming((1,), *pair), amend=amend)
                self.assertEqual(sorted(state["conflicts"]), names)
                for session in ("amend", "amend_judge"):
                    self.assertIn("the PRD lets it print", self.prompts(session)[0])
                    self.assertIn("exit 1 against 2", self.prompts(session)[0])

    def test_an_answer_for_only_one_of_two_claims_is_not_accepted(self):
        state, _ = self.run_it(review=claiming((1,), claim(detail="the PRD lets it print"), claim(detail="exit 1 against 2")), amend=keeps())
        self.assertEqual(state["outcome"], "partial")

    def test_a_repair_on_another_line_of_the_cited_criterion_is_accepted(self):
        claimed = {"idea_quote": QUOTE, "prd_lines": ["docs/PRD.md:2"], "prd_texts": ["- US-1.2: a missing file"], "criteria": ["US-1.2"]}
        before = "# PRD\n- US-1.2: a missing file\n  - Then it exits 1\n- US-1.3: other\n"
        self.assertTrue(amendment.cited_changed(claimed, before, before.replace("exits 1", "exits 2")))
        self.assertFalse(amendment.cited_changed(claimed, before, before.replace("other", "another")))
        self.assertFalse(amendment.cited_changed(claimed, before, before.replace("a missing file", "a missing file ").replace("  - Then", "    - Then")))   # white space only

    def test_a_whole_line_is_not_refused_for_the_paragraph_it_is_in(self):
        long = "\n".join(f"Command number {i} prints its result and ends with exit code {i}" for i in range(40))
        line = "Command number 7 prints its result and ends with exit code 7"
        self.assertEqual(amendment.idea_quote(long, line), line)   # the joined paragraph is longer than a quote may be
        self.assertEqual(amendment.idea_quote("Reads a file\nOutput is JSON\nNo colour", "Output is JSON"), "Reads a file Output is JSON No colour")
        self.assertEqual(amendment.idea_quote("\u51fa\u529b\u306fJSON\u3067\u3059\u5fc5\u305a\n\u8272\u306f\u4f7f\u3044\u307e\u305b\u3093\u7d76\u5bfe", "\u51fa\u529b\u306fJSON\u3067\u3059\u5fc5\u305a"),
                         "\u51fa\u529b\u306fJSON\u3067\u3059\u5fc5\u305a \u8272\u306f\u4f7f\u3044\u307e\u305b\u3093\u7d76\u5bfe")
        state, _ = self.run_it(amend=settles(brief=line), review=claiming((1,), claim(line)), state={"slug": "app", "idea": f"{pa.IDEA}\n\n{long}\n", "cost_usd": 0.0})
        self.assertEqual(state["conflicts"][NAME]["amended"], "changed", state["prd_amendments"])   # and the amendment may rest on it

    def test_a_wrapped_quote_block_is_whole_sentences(self):
        idea = "Rules:\n\n> The tool must not\n> delete the files of the user when it ends. It prints\n> nothing at all.\n"
        for q in ("delete the files of the user when it ends", "The tool must not delete the files of the user when it ends."):
            with self.subTest(q=q):
                self.assertEqual(amendment.idea_quote(idea, q), "The tool must not delete the files of the user when it ends.")

    def test_claims_about_one_line_that_nothing_will_decide_get_one_issue_with_both_texts(self):
        pair = (serious(title="US-1.2 prints a usage line", detail="the PRD lets it print"), serious(title="US-1.2 exit code", detail="exit 1 against 2"))
        state, _ = self.run_it(review=claiming((1,), *pair), max_prd_amendments=0)
        issues = [t for p in (self.ws / "issues").glob("*.md") if "No amendment decided" in (t := p.read_text())]
        self.assertEqual(len(issues), 1)
        self.assertIn("the PRD lets it print", issues[0])
        self.assertIn("exit 1 against 2", issues[0])
        self.assertEqual([c.get("check_filed") for c in state["conflicts"].values()], [True, True])
        self.assertIn("2 claim(s)", "\n".join(state["partial_reasons"]))

    def test_the_run_is_partial_when_nothing_settles_it(self):
        state, _ = self.run_it(review=claiming((1,), claim("ends with exit code 2 and prints nothing")), max_prd_amendments=0)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("1 claim(s) that the PRD disagrees with the idea", "\n".join(state["partial_reasons"]))


class Reasons(pa.AmendBase):
    """`partial_reasons` over a state: what is unsettled, and what settles it."""

    def reasons(self, **over):
        return "\n".join(nodes.partial_reasons(self.ctx(), {"idea": pa.IDEA, **over}, None, {}, [[], [], []]))

    def test_a_contradicted_unit_of_the_idea_left_open_makes_the_run_partial(self):
        out = self.reasons(fidelity=unit())
        self.assertIn("1 statement(s) of the idea that the PRD contradicts", out)
        self.assertIn(QUOTE.rstrip("."), out)
        self.assertIn("US-1.2", out)
        self.assertEqual(bench.partial_codes({"partial_reasons": out.splitlines()}), ["idea_contradicted"])

    def test_a_weakened_unit_is_no_reason(self):
        self.assertEqual(self.reasons(fidelity=unit(verdict="weakened")), "")

    def test_a_settled_claim_about_the_same_words_and_the_same_place_settles_the_unit(self):
        for broken in (["US-1.2"], ["11"], ["docs/PRD.md:11"], ["L11"]):
            for amended in ("changed", "unchanged"):
                self.assertEqual(self.reasons(fidelity=unit(broken=broken), conflicts={NAME: record(amended=amended)}), "", (broken, amended))

    def test_the_unit_of_a_table_row_or_a_list_item_is_matched(self):
        for quote, text in (("| OUT | printed first |", "OUT | printed first"), ("- A missing file ends with exit code 2.", "A missing file ends with exit code 2."),
                            ("A missing file ends with exit code 2 and prints nothing.", "A missing file ends with exit code 2")):
            self.assertEqual(self.reasons(fidelity=unit(text), conflicts={NAME: record(idea_quote=quote, amended="changed")}), "", quote)

    def test_a_claim_about_other_words_or_another_place_or_one_not_settled_does_not(self):
        for rec in (record(amended="changed", idea_quote="A tool that converts a file."), record(amended="changed", criteria=["US-1.1"], spans=[10], prd_lines=["docs/PRD.md:10"]),
                    record(amended="failed"), record()):
            self.assertIn("statement(s) of the idea", self.reasons(fidelity=unit(), conflicts={NAME: rec}), rec)

    def test_a_change_run_gets_none_of_the_new_reasons_and_nothing_else_of_the_road(self):
        state = {"idea": pa.IDEA, "change": {"kind_of_change": "feature"}, "fidelity": unit(), "conflicts": {NAME: record(), "x": record(idea_quote="")}}
        plain = {k: v for k, v in state.items() if k not in ("fidelity", "conflicts")}
        ctx = self.ctx()
        self.assertEqual(nodes.partial_reasons(ctx, state, None, {}, [[], [], []]), nodes.partial_reasons(ctx, plain, None, {}, [[], [], []]))
        schema = nodes.review_schema(state)
        self.assertNotIn("idea_quote", json.dumps(schema))
        self.assertIn("idea_quote", json.dumps(nodes.REVIEW))
        rows = {"open_plan_problems": [{"id": "OP-F2", "kind": "fidelity", "unit": 2, "text": "t"}], "fidelity": unit()}
        self.assertIn("idea_quote", nodes.open_problems_appendix(rows, "review", 1))
        self.assertNotIn("idea_quote", nodes.open_problems_appendix({**rows, "change": {"a": 1}}, "review", 1))


class Killed(BaseException):
    """Stands for SIGKILL: nothing in the graph catches it."""


class TheInterrupt(pa.AmendBase):
    def test_a_kill_between_the_amendments_commit_and_the_checkpoint_keeps_the_filed_issue_and_its_claims(self):
        script = self.script(review=claiming(), implement=quiet, amend=settles(), amend_judge=pa.judging())
        real, fired = nodes.amend_settled, []

        def settled(*a, **kw):
            if not fired:
                fired.append(1)
                raise Killed
            return real(*a, **kw)
        with mock.patch.object(nodes, "amend_settled", settled), self.assertRaises(Killed):
            self.build(script)
        on_disk = json.loads((self.ws / ".factory/state.json").read_text())
        self.assertIn("idea_issue", on_disk["amend_pending"])
        on_disk["node"] = "amend"
        state, _ = self.run_factory(self.llm, state=on_disk)
        self.assertEqual(state["node"], END, state.get("failure"))
        (name,) = self.new_issues()
        self.assertEqual((state["claims"][name], self.statuses()[name], self.llm.calls.count("amend")), (["US-1.2"], "done", 1))
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


class AContradictedUnit(tfid.FidelityBase):
    """The fidelity check leaves unit 3 `contradicted`: a decided claim of the first review round settles it, and without one the run is partial."""

    def run_it(self, claims):
        llm = self.script(lambda call, units: tfid.contradict(units), amend=keeps(), amend_judge=pa.judging())
        quote = fidelity.split_units(tfid.BRIEF)[2]
        line = next(n for n, text in enumerate(tf.CRITERIA_PRD.splitlines(), 1) if "US-1.2" in text)
        llm.script["review"] = claiming((1,) if claims else (), claim(quote, [f"docs/PRD.md:{line}"]))
        state, _ = self.run_idea(llm, max_plan_revisions=1)
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(state["fidelity"]["open"]["3"]["verdict"], "contradicted")
        first = next(p for n, p in self.llm.prompts if n == "review")
        self.assertIn("for each of OP-F3 (the PRD contradicts the brief) write a finding whatever you conclude", first)
        return state

    def test_a_claim_the_amendment_decides_settles_the_unit_and_the_run_is_complete(self):
        state = self.run_it(True)
        self.assertEqual(state["conflicts"][NAME]["amended"], "unchanged")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_without_a_claim_the_run_is_partial(self):
        state = self.run_it(False)
        self.assertEqual(state["outcome"], "partial")
        self.assertIn("statement(s) of the idea that the PRD contradicts", "\n".join(state["partial_reasons"]))


class AChangeRun(tc.ChangeBase):
    """A change run is as it was: a finding with `idea_quote` is an ordinary finding and the review is told nothing new."""

    def test_a_finding_that_quotes_the_request_takes_no_new_road(self):
        def implement(ws, n):
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.cfg["use_holdouts"] = True
        found = claim("add a farewell", ["docs/PRD.md:1"])
        script = self.script(implement=implement, holdout=tc.writer(tc.NEW_BYE, tc.BYE_B), review=lambda ws, n: {"verdict": "ship", "summary": "s", "findings": [dict(found)]})
        self.assertEqual(self.change("add a farewell", script=script), 0, self.out + self.err)
        state = self.state()
        self.assertNotIn("amend", self.llm.calls)
        self.assertFalse(state.get("conflicts"))
        self.assertIn("## [minor] US-1.2 and IDEA.md disagree", (self.cws() / "docs/review-1.md").read_text())
        prompt = next(p for n, p in self.llm.prompts if n == "review")
        for word in ("idea_quote", "Does the PRD say what the brief says", "Claims already decided", "$idea_check"):
            self.assertNotIn(word, prompt)
        self.assertNotIn("idea_quote", json.dumps(self.llm.schemas["review"]))


def serious(quote=QUOTE, lines=(LINE,), **over):
    """A claim the reviewer gives as a serious finding with evidence."""
    return claim(quote, lines, **{"severity": "major", "evidence": "exit.txt:1 the program exits 1", **over})


def wrong_code(third=True):
    """The two planned issues leave the code wrong; the third issue (the one filed after the amendment's answer) repairs it, or is never finished."""
    def implement(ws, n):
        if n <= 2:
            tf.add_test(ws, f"work{n}")
            tf.write(ws, "exit.txt", "1\n")
            return {"done": True, "summary": f"did {n}"}
        if not third:
            return {"done": False, "summary": "cannot"}
        tf.add_test(ws, f"work{n}")
        tf.write(ws, "exit.txt", "2\n")
        return {"done": True, "summary": f"did {n}"}
    return implement


class SeriousClaimsLeftUnchanged(pa.AmendBase):
    """A blocker or major claim with evidence that the amendment answers with "unchanged" is still a defect somebody has to look at: the orchestrator files one
    issue that checks the code against the PRD as it stands."""
    run_it, reasons = Claims.run_it, Claims.reasons

    def test_a_major_claim_left_unchanged_files_an_issue_that_repairs_the_code(self):
        state, _ = self.run_it(review=claiming((1,), serious()), amend=keeps("line 5 already says 2"), implement=wrong_code())
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.head_prd(), pa.PRD)
        (name,) = self.new_issues()
        text = self.issue(name)
        for word in ("status: done", "source: review round 1 (major)", "covers: [US-1.2]", "PRD stands", "US-1.2", "done: true", "Done when", "```",
                     "exit.txt:1 the program exits 1", "US-1.2 and IDEA.md disagree"):
            self.assertIn(word, text)
        self.assertEqual((self.ws / "exit.txt").read_text(), "2\n")
        self.assertEqual(state["claims"][name], ["US-1.2"])
        self.assertEqual(state["review_issues"]["1"], [{"issue": name, "title": "US-1.2 and IDEA.md disagree", "done_when": mock.ANY, "severity": "major"}])
        self.assertEqual(state["conflicts"][NAME]["severity"], "major")
        self.assertEqual(state["prd_amendments"][0]["stood_issue"], name)
        self.assertEqual(self.llm.calls.count("amend_judge"), 1)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertIn(f"issues/{name}", self.report())

    def test_the_same_issue_left_blocked_makes_the_run_partial_and_names_the_finding(self):
        state, _ = self.run_it(review=claiming((1,), serious(severity="blocker")), amend=keeps(), implement=wrong_code(third=False))
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("serious finding(s) of the review left unfixed: [blocker] US-1.2 and IDEA.md disagree", self.reasons(state))

    def test_a_minor_claim_or_one_without_evidence_left_unchanged_files_nothing(self):
        for finding in (claim(evidence="exit.txt:1"), claim(severity="major")):
            with self.subTest(finding["severity"]):
                self.setUp()
                state, _ = self.run_it(review=claiming((1,), finding), amend=keeps())
                self.assertEqual(self.new_issues(), [])
                self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_a_mixed_amendment_files_one_issue_of_each_kind_in_one_commit(self):
        other = "A tool that converts a file."
        findings = (claim(), serious(other, ["docs/PRD.md:10"], title="US-1.1 loses the file"), serious(other, ["docs/PRD.md:14"], title="the total too"))
        a, b, c = NAME, "prd-contradiction-r1-2", "prd-contradiction-r1-3"

        def amend(ws, n):
            pa.edit(ws, "exits 1", "exits 2")
            return {"summary": "one", "changes": [pa.change(issues=(a,))], "unchanged": [{"issue": b, "why": "it says so"}, {"issue": c, "why": "it says so too"}]}
        state, _ = self.run_it(review=claiming((1,), *findings), amend=amend)
        self.assertEqual(state["node"], END, state.get("failure"))
        first, second = self.new_issues()
        self.assertEqual((first[:3], second[:3]), ("003", "004"))
        self.assertEqual(state["prd_amendments"][0]["idea_issue"], first)
        self.assertEqual(state["prd_amendments"][0]["stood_issue"], second)
        self.assertIn("covers: [US-1.1, US-2.3]", self.issue(second))
        self.assertEqual([e["title"] for e in state["review_issues"]["1"] if e["issue"] == second], ["US-1.1 loses the file", "the total too"])
        self.assertEqual([e["title"] for e in state["review_issues"]["1"] if e["issue"] == first], ["US-1.2 and IDEA.md disagree"])
        names = gitops.git(self.ws, "show", "--name-only", "--format=", state["prd_amendments"][0]["commit"]).split()
        self.assertTrue({"docs/PRD.md", f"issues/{first}", f"issues/{second}"} <= set(names), names)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_a_cited_line_in_no_criterion_is_quoted_and_the_right_code_ends_complete(self):
        state, _ = self.run_it(review=claiming((1,), serious(lines=["docs/PRD.md:5"])), amend=keeps())
        (name,) = self.new_issues()
        text = self.issue(name)
        self.assertNotIn("covers:", text)
        self.assertIn("A missing FILE exits 2 and prints nothing.", text)
        self.assertEqual(self.statuses()[name], "done")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_a_claim_left_unchanged_as_minor_and_raised_again_as_major_is_filed_as_an_ordinary_finding(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [claim()] if n == 1 else [serious()] if n == 2 else []}
        state, _ = self.run_it(review=review, amend=keeps())
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(len(state["conflicts"]), 1)
        (name,) = self.new_issues()
        for word in ("US-1.2 and IDEA.md disagree", "docs/PRD.md was checked against the idea and stands", LINE, "`done: true`"):
            self.assertIn(word, self.issue(name))
        self.assertIn("claimed before", (self.ws / "docs/review-2.md").read_text())
        self.assertTrue(state["conflicts"][NAME]["repeat_filed"])

    def test_a_repeat_the_cap_leaves_unfiled_is_named_and_not_counted_as_filed(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [claim()] if n == 1 else [serious()]}
        state, _ = self.run_it(review=review, amend=keeps(), max_review_rounds=1)
        self.assertEqual(self.new_issues(), [])
        self.assertNotIn("repeat_filed", state["conflicts"][NAME])
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("[major] US-1.2 and IDEA.md disagree", self.reasons(state))

    def test_the_follow_up_question_names_every_claim_of_the_one_issue(self):
        findings = (serious("A tool that converts a file.", ["docs/PRD.md:10"]), serious(lines=["docs/PRD.md:5"]))
        amend = lambda ws, n: {"summary": "right", "changes": [], "unchanged": [{"issue": i, "why": "it says so"} for i in (NAME, "prd-contradiction-r1-2")]}
        state, _ = self.run_it(review=claiming((1,), *findings), amend=amend)
        (name,) = self.new_issues()
        (row,) = [r for r in nodes.tracked_issues({**state, "review_answered": []}) if r["issue"] == name]
        self.assertIn("US-1.1", row["done_when"])
        self.assertIn("docs/PRD.md:5", row["done_when"])

    def test_the_stronger_of_two_claims_of_one_round_is_kept(self):
        state, _ = self.run_it(review=claiming((1,), claim(), serious()), amend=keeps())
        self.assertEqual(len(state["conflicts"]), 1)
        self.assertEqual(len(self.new_issues()), 1)

    def test_a_hidden_checks_title_does_not_reach_the_issue(self):
        state = {"slug": "app", "idea": pa.IDEA, "cost_usd": 0.0, "holdout": {"titles": ["Secret ledger balances"]}}
        state, _ = self.run_it(review=claiming((1,), serious(title="secret-ledger balances fails", detail="Secret Ledger Balances", evidence="secret ledger balances")),
                               amend=keeps(), state=state)
        (name,) = self.new_issues()
        self.assertNotRegex(self.issue(name).lower() + name, "secret.ledger")

    def test_the_budget_counts_both_issues(self):
        found = [(NAME, record(severity="major", evidenced=True)), ("prd-contradiction-r1-2", record())]
        for pending, want in ((found, 2), (found[1:], 1), ([found[1], found[1]], 1)):
            with mock.patch.object(nodes, "amendable_conflicts", return_value=pending), mock.patch.object(nodes, "head_issue_text", return_value=""), \
                    mock.patch.object(nodes, "dependents_reopened", return_value=[]):
                self.assertEqual(nodes.amend_refiles(self.ctx(), {}), want)

    def test_a_kill_between_the_commit_and_the_checkpoint_keeps_the_filed_issue(self):
        script = self.script(review=claiming((1,), serious()), implement=quiet, amend=keeps(), amend_judge=pa.judging())
        real, fired = nodes.amend_settled, []

        def settled(*a, **kw):
            if not fired:
                fired.append(1)
                raise Killed
            return real(*a, **kw)
        with mock.patch.object(nodes, "amend_settled", settled), self.assertRaises(Killed):
            self.build(script)
        on_disk = json.loads((self.ws / ".factory/state.json").read_text())
        self.assertIn("stood_issue", on_disk["amend_pending"])
        on_disk["node"] = "amend"
        state, _ = self.run_factory(self.llm, state=on_disk)
        self.assertEqual(state["node"], END, state.get("failure"))
        (name,) = self.new_issues()
        self.assertEqual((state["claims"][name], self.statuses()[name], self.llm.calls.count("amend"), self.llm.calls.count("amend_judge")), (["US-1.2"], "done", 1, 1))
        self.assertEqual([e["issue"] for e in state["review_issues"]["1"]], [name])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


class UnchangedIsJudged(pa.AmendBase):
    """Who is right about the idea is the amend session's and its judge's: an answer that changes nothing is judged too."""
    run_it, reasons, assertUnsettled = Claims.run_it, Claims.reasons, Claims.assertUnsettled

    def test_the_judge_is_shown_the_claim_the_reason_and_that_nothing_changed(self):
        state, _ = self.run_it(amend=keeps("line 5 already says 2"))
        (prompt,) = self.prompts("amend_judge")
        for word in (QUOTE, LINE, "line 5 already says 2", "Nothing was changed", "disagrees with the brief"):
            self.assertIn(word, prompt)
        self.assertEqual(state["conflicts"][NAME]["amended"], "unchanged")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.head_prd(), pa.PRD)

    def test_a_wrong_unchanged_answer_the_judge_rejects_until_given_up_leaves_the_run_partial(self):
        state, _ = self.run_it(amend=keeps(), judge=pa.judging(accept=False, reason="US-1.2 says exit 1 and the brief says 2"), review=claiming((1,), serious()))
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertGreater(self.llm.calls.count("amend_judge"), 1)
        self.assertIn("US-1.2 says exit 1 and the brief says 2", self.prompts("amend")[1])
        (name,) = self.new_issues()   # the code is checked all the same, the claim staying undecided
        self.assertIn("is undecided", self.issue(name))
        self.assertUnsettled(state)

    def test_a_rejected_unchanged_answer_followed_by_a_corrected_prd_ends_complete(self):
        def amend(ws, n):
            return (keeps() if n == 1 else settles())(ws, n)

        def judge(ws, n):
            return {"accept": n > 1, "reason": "the brief says 2"}
        state, _ = self.run_it(amend=amend, judge=judge)
        self.assertEqual(state["conflicts"][NAME]["amended"], "changed", state["prd_amendments"])
        self.assertEqual(self.head_prd().count("exits 1"), 0)
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    def test_an_old_style_contradiction_left_unchanged_is_not_judged(self):
        both = {"severity": "major", "title": "The PRD contradicts itself", "detail": "5 and 11", "evidence": "docs/PRD.md:5", "prd_lines": ["docs/PRD.md:5", LINE]}
        self.run_it(review=claiming((1,), both), amend=keeps())
        self.assertEqual(self.llm.calls.count("amend"), 1)
        self.assertEqual(self.llm.calls.count("amend_judge"), 0)
        self.assertEqual(self.new_issues(), [])


DONE_ISSUES = ("Bring the code and tests to", "Check the code and tests against")


class TheReviewsNine(pa.AmendBase):
    """What an independent review of the first version reproduced."""
    run_it, reasons = Claims.run_it, Claims.reasons

    def closed_without_a_change(self, amend, first, keeps_saying=False, beside=(), filed_work=None):
        """The issue filed for the claim is closed with no diff, and the next round raises a major finding about the code nothing has changed (`keeps_saying`: and
        every later round says it again; `beside`: findings of round 1 next to the claim; `filed_work`: what an issue filed from that finding does, else nothing)."""
        again = {"severity": "major", "title": "still exits 1", "detail": "the code exits 1, the PRD says 2", "evidence": "exit.txt:1 the program exits 1", "done_when": "exits 2"}

        def implement(ws, n):
            if n > 2:
                if filed_work and "still-exits-1" in self.prompts("implement")[-1].lower().replace(" ", "-"):
                    filed_work(ws, n)
                    return {"done": True, "summary": "x"}
                return {"done": True, "summary": "nothing to change"}
            tf.add_test(ws, f"work{n}")
            tf.write(ws, "exit.txt", "1\n")
            return {"done": True, "summary": "x"}

        def review(ws, n):
            return {"verdict": "changes", "summary": "s", "findings": copy.deepcopy([first, *beside] if n == 1 else [again] if n == 2 or (keeps_saying and n > 2) else [])}
        state, _ = self.run_it(review=review, amend=amend, implement=implement)
        filed = [x for x in self.statuses() if "still-exits-1" in x]
        self.assertTrue(filed, state.get("review_out_of_scope"))
        self.assertIn("counts wherever in the build it is", self.prompts("review")[1])
        self.assertEqual(sorted(x for x in state["claim_issues"] if "still-exits-1" in x), sorted(filed))   # it belongs to the claim
        if keeps_saying:
            self.assertEqual((self.ws / "exit.txt").read_text(), "1\n")
            self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
            self.assertIn("left unfixed: [major] still exits 1", state["partial_reasons"][0])
        else:
            self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        return state

    def test_1_the_issue_after_an_amendment_is_tracked_and_the_next_finding_about_unchanged_code_counts(self):
        state = self.closed_without_a_change(settles(), claim())
        (entry,) = state["review_issues"]["1"]
        self.assertEqual((entry["title"], entry["severity"]), ("US-1.2 and IDEA.md disagree", "major"))
        self.assertIn(entry["issue"], self.prompts("review")[1])
        self.assertIs(state["claim_issues"][entry["issue"]], True)

    def test_1_the_same_after_the_issue_of_a_claim_left_unchanged(self):
        self.closed_without_a_change(keeps(), serious())

    def test_1_a_finding_the_exemption_let_in_and_closed_with_no_change_counts_again_until_the_cap(self):
        self.closed_without_a_change(settles(), claim(), keeps_saying=True)

    def test_1_the_same_after_a_claim_left_unchanged_until_the_cap(self):
        self.closed_without_a_change(keeps(), serious(), keeps_saying=True)

    def test_1_an_issue_closed_by_adding_a_test_and_no_code_does_not_end_the_chain(self):
        self.closed_without_a_change(settles(), claim(), keeps_saying=True, filed_work=lambda ws, n: tf.add_test(ws, f"more{n}"))

    def test_1_a_build_that_repairs_the_code_when_the_finding_is_filed_is_complete(self):
        def repair(ws, n):
            tf.add_test(ws, f"more{n}")
            tf.write(ws, "exit.txt", "2\n")

        state = self.closed_without_a_change(settles(), claim(), filed_work=repair)
        self.assertEqual((self.ws / "exit.txt").read_text(), "2\n")
        self.assertFalse(state.get("unfixed_findings"))

    def test_1_an_issue_of_a_claim_filed_again_by_an_amendment_is_an_issue_of_the_claim(self):
        state = {"claim_issues": {"004-a.md": True}}
        done = {"plan": {"changes": [], "affected": [], "lines": 0, "left": [], "outside": [], "summary": ""}, "made": {"004-a.md": "006-a.md", "002-b.md": "007-b.md"},
                "round": 1, "names": [], "reopened": [], "revs": [], "revised": []}
        with mock.patch.object(nodes, "refiled_as"), mock.patch.object(nodes, "emit"), mock.patch.object(nodes.gitops, "head", return_value="abc"):
            nodes.amend_settled(mock.MagicMock(holdout_store=None), state, done)
        self.assertEqual(state["claim_issues"], {"004-a.md": True, "006-a.md": False})

    def test_1_an_issue_that_has_nothing_to_do_with_a_claim_is_not_one_of_its_issues(self):
        other = {"severity": "major", "title": "crashes on an empty file", "detail": "d", "evidence": "exit.txt:1", "done_when": "no crash"}
        state = self.closed_without_a_change(settles(), claim(), beside=(other,))
        self.assertEqual([x for x in state["claim_issues"] if "crashes" in x], [])

    def test_1_the_follow_up_on_the_finding_the_exemption_let_in_keeps_it_until_it_is_fixed(self):
        again = {"severity": "major", "title": "still exits 1", "detail": "the code exits 1, the PRD says 2", "evidence": "exit.txt:1 the program exits 1", "done_when": "exits 2"}

        def implement(ws, n):
            if any(t in self.prompts("implement")[-1] for t in DONE_ISSUES) or n > 3:
                return {"done": True, "summary": "nothing to change"}
            tf.add_test(ws, f"work{n}")
            tf.write(ws, "exit.txt", "1\n")
            return {"done": True, "summary": "x"}

        def review(ws, n):
            if n <= 2:
                return {"verdict": "changes", "summary": "s", "findings": [claim()] if n == 1 else [dict(again)]}
            names = [x for x in self.statuses() if "still-exits-1" in x]
            return {"verdict": "ship", "summary": "s", "findings": [], "followups": [{"issue": names[-1], "closed": False, "evidence": "exit.txt:1 still 1"}]}
        state, _ = self.run_it(review=review, amend=settles(), implement=implement)
        self.assertGreater(len([x for x in self.statuses() if "still-exits-1" in x]), 1, self.statuses())
        self.assertEqual(state["outcome"], "partial", state.get("partial_reasons"))
        self.assertIn("still exits 1", state["partial_reasons"][0])

    def test_1_the_exemption_is_used_once(self):
        state = {"claim_issues": {"003-x.md": True}}
        self.assertFalse(nodes.claim_issue_unbuilt(self.ctx(), state, {"003-x.md": "done"}))

    def test_3_a_serious_claim_nothing_will_decide_is_named_first_and_its_code_is_checked(self):
        for severity, given_up in (("blocker", False), ("major", False), ("blocker", True)):
            with self.subTest(severity=severity, given_up=given_up):
                self.setUp()
                over = {"judge": pa.judging(accept=False, reason="no")} if given_up else {"max_prd_amendments": 0}
                state, _ = self.run_it(review=claiming((1,), serious(severity=severity, title="a missing file deletes all data")), implement=wrong_code(), **over)
                self.assertEqual(state["outcome"], "partial")
                self.assertIn(f"left unfixed: [{severity}] a missing file deletes all data", state["partial_reasons"][0])
                self.assertIn("1 claim(s) that the PRD disagrees with the idea", state["partial_reasons"][1])
                self.assertIn("## Serious findings left unfixed", self.report())
                section = self.report().split("## PRD contradictions found by the review")[1].split("\n## ")[0]
                self.assertIn("an issue was filed to check the code against the PRD", section)
                self.assertNotIn("not filed as an issue", section)
                (name,) = self.new_issues()
                for word in ("is undecided", "as it stands decides the code", LINE, "`done: true`"):
                    self.assertIn(word, self.issue(name))
                self.assertEqual(self.statuses()[name], "done")
                self.assertEqual((self.ws / "exit.txt").read_text(), "2\n")

    def test_3_the_blocker_is_listed_before_a_major_at_the_cap(self):
        other = {"severity": "major", "title": "a typo in the help", "detail": "d", "evidence": "exit.txt:1"}
        state, _ = self.run_it(review=claiming((1,), serious(severity="blocker", title="a missing file deletes all data"), other),
                               implement=wrong_code(), max_prd_amendments=0, max_review_rounds=1)
        self.assertIn("left unfixed: [blocker] a missing file deletes all data; [major] a typo in the help", state["partial_reasons"][0])

    def test_3_a_minor_claim_raised_again_as_serious_with_no_amendment_is_checked_once(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [claim(), {"severity": "major", "title": "crashes", "detail": "d", "evidence": "exit.txt:1"}] if n == 1
                    else [serious()]}
        state, _ = self.run_it(review=review, implement=quiet, max_prd_amendments=0)
        self.assertEqual(len([n for n in self.new_issues() if "idea-md" in n]), 1, self.statuses())

    def test_4_a_change_that_leaves_every_cited_line_is_refused(self):
        state, _ = self.run_it(amend=pa.fix(old="prints the total", new="prints the sum", changes=[pa.change("US-2.3", issues=(NAME,))]))
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertIn("correct a cited line", state["prd_amendments"][0]["why"])
        self.assertEqual(state["outcome"], "partial")

    def test_5_a_cited_line_nobody_judged_is_a_new_claim(self):
        def review(ws, n):
            return {"verdict": "ship", "summary": "s", "findings": [claim(lines=["docs/PRD.md:10"])] if n == 1 else [claim(lines=["docs/PRD.md:10", LINE])]}

        def amend(ws, n):
            return keeps(name=NAME if n == 1 else "prd-contradiction-r2-1")(ws, n)
        state, _ = self.run_it(review=review, amend=amend)
        self.assertEqual(self.llm.calls.count("amend"), 2)
        self.assertEqual(state["conflicts"]["prd-contradiction-r2-1"]["prd_lines"], ["docs/PRD.md:10", LINE])

    def test_6_a_slip_of_form_does_not_lose_a_true_claim(self):
        forms = [claim(quote="\u201c" + QUOTE + "\u201d"), claim(quote='"' + QUOTE.rstrip(".") + '".'), claim(quote="'" + QUOTE + "'"),
                 claim(lines=["docs/PRD.md:11-12"]), claim(lines=["PRD.md:11"]), claim(lines=["US-1.2"])]
        for finding in forms:
            with self.subTest(finding=(finding["idea_quote"], finding["prd_lines"])):
                self.setUp()
                state, _ = self.run_it(review=claiming((1,), finding))
                self.assertIn(LINE, (state.get("conflicts") or {}).get(NAME, {}).get("prd_lines", []))

    def test_6_too_few_words_other_words_and_invented_references_stay_refused(self):
        state = {"idea": pa.IDEA}
        for quote, refs in (("exit code 2", [LINE]), ('"A missing file ends with exit code 7."', [LINE]), ("A missing file prints nothing and ends with exit code 2.", [LINE]),
                            ("prints nothing ... A missing file ends", [LINE]), ("... … ...", [LINE]), (QUOTE, ["US-9.9"]), (QUOTE, ["US-1.23"]),
                            (QUOTE, ["docs/PRD.md:11-900"]), (QUOTE, ["docs/PRD.md:12-11"]), (QUOTE, ["app.py:11"]), (QUOTE, ["docs/old/PRD.md:11"]), (QUOTE, ["docs/PRD.md:999 (US-1.2)"])):
            found = {}
            amendment.take_idea_claims(state, 1, [claim(quote, refs)], pa.PRD, found)
            self.assertEqual(found, {}, (quote, refs))

    def both(self):
        return {"severity": "major", "title": "The PRD contradicts itself", "detail": "5 and 11", "evidence": "docs/PRD.md:5", "prd_lines": ["docs/PRD.md:5", LINE]}

    def test_7_silence_about_a_contradiction_inside_the_prd_is_no_answer(self):
        state, _ = self.run_it(review=claiming((1,), self.both()), amend=lambda ws, n: {"summary": "", "changes": [], "unchanged": []})
        self.assertEqual(state["conflicts"][NAME]["amended"], "failed")
        self.assertEqual(state["outcome"], "partial")

    def test_7_the_same_contradiction_after_a_change_is_a_new_one(self):
        def amend(ws, n):
            if n == 1:
                return pa.fix(old="prints the total", new="prints the sum", changes=[pa.change("US-2.3", issues=(NAME,))])(ws, n)
            return keeps(name="prd-contradiction-r2-1")(ws, n)
        state, _ = self.run_it(review=claiming((1, 2), self.both()), amend=amend)
        self.assertEqual(self.llm.calls.count("amend"), 2)
        self.assertIn("prd-contradiction-r2-1", state["conflicts"])

    def test_the_first_review_is_told_how_to_name_more_places_than_one_finding_reads(self):
        rows = {"open_plan_problems": [{"id": "OP-F2", "kind": "fidelity", "unit": 2, "text": "t"}], "fidelity": unit()}
        text = nodes.open_problems_appendix(rows, "review", 1)
        for word in ("every criterion or line the problem names", "first four"):
            self.assertIn(word, text)

    def test_the_unit_needs_every_place_it_names_to_be_decided(self):
        one = record(amended="changed")
        other = record(amended="unchanged", criteria=["US-1.1"], spans=[10], prd_lines=["docs/PRD.md:10"])
        broken = unit(broken=["US-1.2", "US-1.1", "something else"])["open"]["2"]
        self.assertFalse(amendment.unit_settled([one], broken))
        self.assertTrue(amendment.unit_settled([one, other], broken))

    def test_a_hidden_checks_title_in_the_amend_sessions_reason_reaches_neither_the_issue_nor_the_report(self):
        state = {"slug": "app", "idea": pa.IDEA, "cost_usd": 0.0, "holdout": {"titles": ["Secret ledger balances"]}}
        state, _ = self.run_it(amend=settles(why="the check Secret ledger balances says so"), state=state)
        (name,) = self.new_issues()
        self.assertNotIn("Secret ledger", self.issue(name))
        self.assertNotIn("Secret ledger", self.report())


class NothingToChange(tf.StackedRunHelpers):
    """The issue filed after an amendment whose code is already right: `done` with no change, the red check on."""
    STACK_FILES = {**tf.StackedBase.STACK_FILES, "bin/ids.py": tf.FROZEN_IDS_PROGRAM}

    def test_an_issue_that_finds_the_code_right_does_not_spoil_the_build(self):
        def implement(ws, n):
            if n <= 2:
                tf.write(ws, f"app{n}.py", f"X = {n}\n")
                tf.write(ws, f"tests/test_app{n}.py", tf.frozen_test(f"app{n}", body=f"self.assertEqual(open('app{n}.py').read(), 'X = {n}\\n')"))
            return {"done": True, "summary": f"did {n}"}
        script = self.script(prd=pa.prd_writer(), issues=tf.covering(), implement=implement, amend=settles(), amend_judge=pa.judging(), review=claiming())
        state, _ = self.run_stack_build(script, state={"slug": "app", "idea": pa.IDEA, "cost_usd": 0.0}, stages=tf.frozen_stages(self.log),
                                        quality={"stacks": ["demo"], "red_check": True})
        self.assertEqual(state["node"], END, state.get("failure"))
        (name,) = [n for n in self.statuses() if n.startswith("003")]
        self.assertIn("kind: fix", (self.ws / "issues" / name).read_text())
        self.assertEqual(self.statuses()[name], "done")
        self.assertEqual(state["red_checks"][name], ["no_change"])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


ORDER_IDEA = "A tool that reports transfers. UNMATCHED_TRANSFER_OUT is printed before UNMATCHED_TRANSFER_IN."
ORDER_QUOTE = "UNMATCHED_TRANSFER_OUT is printed before UNMATCHED_TRANSFER_IN."
WRONG_PRD = """# PRD

## User stories

- US-1.1: reads the transfers
- US-1.2: prints UNMATCHED_TRANSFER_IN, then UNMATCHED_TRANSFER_OUT
- US-2.3: prints the total
"""
WRONG = "UNMATCHED_TRANSFER_IN\nUNMATCHED_TRANSFER_OUT\n"
RIGHT = "UNMATCHED_TRANSFER_OUT\nUNMATCHED_TRANSFER_IN\n"


def order_test(text):
    return tf.frozen_test("order", body=f"self.assertEqual(open('order.txt').read(), {text!r})")


class TheRealRun(tf.StackedRunHelpers):
    """The PRD, the code and a frozen test all have the wrong order: the run repairs all three before it ends complete."""
    STACK_FILES = {**tf.StackedBase.STACK_FILES, "bin/ids.py": tf.FROZEN_IDS_PROGRAM}

    def test_the_prd_the_code_and_the_frozen_test_are_all_repaired(self):
        self.repair(False)

    def test_the_prd_the_code_and_the_frozen_test_are_all_repaired_under_the_red_check(self):
        self.repair(True)

    def test_a_false_claim_does_not_open_a_correct_frozen_test(self):
        def implement(ws, n):
            if n == 1:
                tf.write(ws, "order.txt", RIGHT)
                tf.write(ws, "tests/test_order.py", order_test(RIGHT))
            elif n == 2:
                tf.write(ws, "total.txt", "3\n")
                tf.write(ws, "tests/test_total.py", tf.frozen_test("total", body="self.assertEqual(open('total.txt').read(), '3\\n')"))
            return {"done": True, "summary": f"did {n}"}
        right = WRONG_PRD.replace("UNMATCHED_TRANSFER_IN, then UNMATCHED_TRANSFER_OUT", "UNMATCHED_TRANSFER_OUT, then UNMATCHED_TRANSFER_IN")
        script = self.script(prd=pa.prd_writer(right), issues=tf.covering(), implement=implement, amend=keeps("it is right"), amend_judge=pa.judging(),
                             review=claiming((1,), serious(ORDER_QUOTE, ["docs/PRD.md:6"], evidence="order.txt:1 looks reversed")))
        state, _ = self.run_stack_build(script, state={"slug": "app", "idea": ORDER_IDEA, "cost_usd": 0.0}, stages=tf.frozen_stages(self.log),
                                        quality={"stacks": ["demo"], "red_check": True})
        self.assertEqual(state["node"], END, state.get("failure"))
        (name,) = [n for n in self.statuses() if n.startswith("003")]
        self.assertNotIn("revises:", (self.ws / "issues" / name).read_text())
        self.assertNotIn(name, state.get("revises_granted") or {})

    def repair(self, red_check):
        def implement(ws, n):
            if n == 1:
                tf.write(ws, "order.txt", WRONG)
                tf.write(ws, "tests/test_order.py", order_test(WRONG))
            elif n == 2:
                tf.write(ws, "total.txt", "3\n")
                tf.write(ws, "tests/test_total.py", tf.frozen_test("total", body="self.assertEqual(open('total.txt').read(), '3\\n')"))
            else:
                tf.write(ws, "order.txt", RIGHT)
                tf.write(ws, "tests/test_order.py", order_test(RIGHT))
            return {"done": True, "summary": f"did {n}"}

        def amend(ws, n):
            pa.edit(ws, "prints UNMATCHED_TRANSFER_IN, then UNMATCHED_TRANSFER_OUT", "prints UNMATCHED_TRANSFER_OUT, then UNMATCHED_TRANSFER_IN")
            return {"summary": "order", "changes": [pa.change(issues=(NAME,), brief=ORDER_QUOTE, why="the idea prints OUT first")], "unchanged": []}
        script = self.script(prd=pa.prd_writer(WRONG_PRD), issues=tf.covering(), implement=implement, amend=amend, amend_judge=pa.judging(),
                             review=claiming((1,), claim(ORDER_QUOTE, ["docs/PRD.md:6"])))
        state, _ = self.run_stack_build(script, state={"slug": "app", "idea": ORDER_IDEA, "cost_usd": 0.0}, stages=tf.frozen_stages(self.log),
                                        quality={"stacks": ["demo"], "red_check": red_check})
        self.assertEqual(state["node"], END, state.get("failure"))
        (name,) = [n for n in self.statuses() if n.startswith("003")]
        if red_check:
            self.assertEqual(state["red_checks"][name], ["red"])
        self.assertIn("revises: [001]", (self.ws / "issues" / name).read_text())
        self.assertEqual(self.statuses()[name], "done")
        self.assertIn("US-1.2: prints UNMATCHED_TRANSFER_OUT, then UNMATCHED_TRANSFER_IN", (self.ws / "docs/PRD.md").read_text())
        self.assertEqual((self.ws / "order.txt").read_text(), RIGHT)
        self.assertEqual((self.ws / "tests/test_order.py").read_text(), order_test(RIGHT))
        self.assertEqual(state["revises_granted"][name]["by"], "amendment")
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


if __name__ == "__main__":
    unittest.main()
