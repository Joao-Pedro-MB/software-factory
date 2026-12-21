"""A correction of what a hidden check expects is read against the PRD by an independent session before it is stored (`holdout_support`).

The mirror: the PRD says the program prints `goodbye`, the build prints `hello`, eight correct checks expect `goodbye`, and an arbiter that is wrong
quotes a real sentence of the PRD and gives eight corrections that expect `hello`. The mechanical rules accept them (the quote is real, they fail on the
scaffold and pass on HEAD because they mirror the build); the independent reading must not.

`test_holdout_disputes` is imported as a module, so that its classes are not collected a second time here.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
import unittest
from unittest import mock

import test_factory as tf
import test_holdout_disputes as td
from factory import arbitration as arb
from factory import disputes as dp
from factory import nodes
from factory.graph import END
from factory.llm import LLMResult

IDS = [f"US-1.{i}" for i in range(1, 9)]
PINNED = ["A", "B", "A", "A", "B", "B", "A", "B"]   # the labels of the new expectation for IDS, as the hash gives them


def choosing(test, word: str | None = None, pick: str | None = None, drop: tuple[str, ...] = ()):
    """A scripted reading of the PRD: for each case the label of the candidate that expects `word` (or `pick` for every case), without the ids of `drop`."""
    def judge(ws, n):
        out = []
        for sid, cands in tf.support_cases(test.llm.prompts[-1][1]).items():
            label = next((k for k, c in cands.items() if word in c["expect"].get("stdout_contains", [])), "unclear")
            if sid not in drop:
                out.append({"id": sid, "pick": pick or label, "reason": f"the PRD says {word}"})
        return {"verdicts": out}
    return judge


def naming(test, name: str):
    """A scripted reading that chooses, for every case, the candidate that has a fixture file called `name`."""
    def judge(ws, n):
        cases = tf.support_cases(test.llm.prompts[-1][1])
        return {"verdicts": [{"id": sid, "pick": next((k for k, c in cands.items() if name in (c.get("files") or {})), "unclear"), "reason": "the files say so"}
                             for sid, cands in cases.items()]}
    return judge


class Reader:
    """The script of the reading of the PRD of a test (None: the default of `tests/test_factory.py`)."""
    support = None

    def run_factory(self, script, state=None, **cfg):
        if isinstance(script, dict) and self.support is not None:
            script = {**script, "holdout_support": self.support}
        return super().run_factory(script, state, **cfg)


class Support(Reader, tf.Base):
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.support = None

    build = td.Arbitration.build
    store = td.Arbitration.store
    stored = td.Arbitration.stored
    report = td.Arbitration.report
    events = td.Arbitration.events
    implement_first = td.Arbitration.implement
    run_it = td.SharedCause.run_it

    RUN_ASK = td.Arbitration.RUN_ASK

    def implement(self, ws, n):
        return self.implement_first(ws, n)

    def sessions(self) -> int:
        return self.llm.calls.count("holdout_support")

    def expects(self) -> dict[str, list]:
        return {i: sc["expect"].get("stdout_contains") for i, sc in self.stored().items() if i in IDS}

    # ---- the mirror

    def mirror(self, rounds=1):
        """The PRD says goodbye; the build prints hello; eight checks expect goodbye; the arbiter wrongly says they share a mistake and quotes the PRD."""
        self.support = choosing(self, "goodbye")
        return self.run_it(prd=td.prd_bye, rounds=rounds, words="The program prints")

    def test_the_mirror_of_the_build_is_not_stored_and_the_run_is_not_complete(self):
        state = self.mirror()
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.expects(), {i: ["goodbye"] for i in IDS})                 # the checks still expect what the PRD says
        self.assertEqual(self.sessions(), 1)                                            # one session for the eight corrections
        self.assertNotEqual(state["outcome"], "complete")
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((rec["corrected"], sorted(rec["refused"])), ([], IDS))
        self.assertEqual(set(rec["refused"].values()), {arb.SUPPORT_REFUSED})            # a fixed sentence of the code
        self.assertEqual(sorted(i for i in state["holdout"]["failing"] for i in [i["id"]]), IDS)

    def test_with_the_setting_off_the_mirror_is_stored_as_it_was_before(self):
        self.cfg["holdout_support"] = False
        state = self.mirror()
        self.assertEqual(self.sessions(), 0)
        self.assertEqual(self.expects(), {i: ["hello"] for i in IDS})
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertNotIn("support", state["holdout"])

    def test_when_the_reading_chooses_the_corrected_expectation_it_is_stored_and_the_run_can_be_complete(self):
        self.support = choosing(self, "hello")
        state = self.run_it(rounds=1)
        self.assertEqual(self.sessions(), 1)
        self.assertEqual(self.expects(), {i: ["hello"] for i in IDS})
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(state["holdout"]["shared_passes"][0]["refused"], {})

    def test_the_default_reading_of_the_shared_fake_chooses_the_corrected_expectation(self):
        state = self.run_it(rounds=1)                                                            # no script: `tests/test_factory.py` supporting(): the check that is not as stored
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        self.assertEqual(self.sessions(), 1)

    def test_an_answer_that_does_not_choose_the_corrected_expectation_refuses_it(self):
        failed = lambda ws, n: LLMResult(ok=False, error="the session broke " + td.MARK)   # noqa: E731
        cases = {
            "the stored one": (lambda: choosing(self, "goodbye"), IDS, arb.SUPPORT_REFUSED),
            "neither": (lambda: choosing(self, "hello", pick="neither"), IDS, arb.SUPPORT_REFUSED),
            "unclear": (lambda: choosing(self, "hello", pick="unclear"), IDS, arb.SUPPORT_REFUSED),
            "a missing id": (lambda: choosing(self, "hello", drop=("US-1.3",)), ["US-1.3"], arb.SUPPORT_UNAVAILABLE),
            "a malformed answer": (lambda: (lambda ws, n: {"verdicts": "hello"}), IDS, arb.SUPPORT_UNAVAILABLE),
            "a pick that is no pick": (lambda: (lambda ws, n: {"verdicts": [{"id": i, "pick": "C"} for i in IDS]}), IDS, arb.SUPPORT_UNAVAILABLE),
            "a session that ran and failed": (lambda: failed, IDS, arb.SUPPORT_UNAVAILABLE),
        }
        for name, (script, refused, why) in cases.items():
            with self.subTest(name):
                self.setUp()
                self.support = script()
                state = self.run_it(rounds=1)
                self.assertEqual(self.sessions() >= 1, True)
                rec = state["holdout"]["shared_passes"][0]
                self.assertEqual(sorted(rec["refused"]), refused)
                self.assertEqual(set(rec["refused"].values()), {why})
                for i in refused:
                    self.assertEqual(self.expects()[i], ["goodbye"])                    # the check stands as stored
                for i in set(IDS) - set(refused):
                    self.assertEqual(self.expects()[i], ["hello"])
                self.assertEqual(state["outcome"], "partial")
                if name == "a session that ran and failed":                             # the session's own words never reach the run log, the console or the events
                    for text in (self.ctx_.log_dir.joinpath("run.log").read_text(), json.dumps(self.events()), json.dumps(state), self.report()):
                        self.assertNotIn(td.MARK, text)
                    self.assertIn(td.MARK, (self.store / "errors.log").read_text())     # beside the store
                self.tearDown()

    def test_a_budget_that_cannot_pay_the_reading_leaves_no_entry_and_no_session_is_made(self):
        real = nodes.budget_short
        short = lambda ctx, st, est: (0.0, est) if est == nodes.session_estimate(ctx, st, "holdout_support") else real(ctx, st, est)   # noqa: E731
        with mock.patch.object(nodes, "budget_short", side_effect=short):
            state = self.run_it(rounds=1)
        self.assertEqual(self.sessions(), 0)
        rec = state["holdout"]["shared_passes"][0]
        self.assertEqual((rec["corrected"], rec["refused"]), ([], {}))                  # neither corrected nor refused: waiting
        self.assertEqual(dp.read_log(self.store), [e for e in dp.read_log(self.store) if not e.get("shared")])
        self.assertNotIn("support", state["holdout"])
        self.assertEqual(self.expects(), {i: ["goodbye"] for i in IDS})
        self.assertEqual(state["outcome"], "partial")

    def test_the_budget_guard_that_asks_the_arbiter_prices_the_reading_with_it(self):
        ctx = mock.Mock(cfg={"holdout_support": True, "total_budget_usd": 10.0, "models": {"default": "m"}, "node_budget_usd": {"default": 1.0}})
        state: dict = {}
        with_it = nodes.work_estimate(ctx, state, arbitrations=1)
        ctx.cfg["holdout_support"] = False
        self.assertAlmostEqual(with_it - nodes.work_estimate(ctx, state, arbitrations=1), 0.5)   # the node's cap, nothing paid yet


    def test_the_answer_is_final_no_second_session_is_asked(self):
        self.support = choosing(self, "hello", pick="unclear")
        self.run_it(rounds=1)
        self.assertEqual(self.sessions(), 1)

    # ---- who is asked

    def test_a_correction_the_mechanical_rules_refuse_is_never_sent(self):
        def arbiter(ws, n, llm):
            out = td.pass_answer(llm.prompts[-1][1])
            for c in out["corrections"]:
                if c["id"] == "US-1.3":
                    c["prd_words"] = "words that are not in the PRD at all"          # not a quote: refused before any session
            return out
        state = self.run_it(arbiter=arbiter, rounds=1)
        shown = list(tf.support_cases(next(p for n, p in self.llm.prompts if n == "holdout_support")))
        self.assertEqual(shown, [i for i in IDS if i != "US-1.3"])
        self.assertEqual(state["holdout"]["support"][0]["ids"], [i for i in IDS if i != "US-1.3"])

    def test_the_second_answer_of_a_re_ask_is_read_in_a_session_of_its_own(self):
        a = td.Arbitration
        arbiter = a.after_run(self, td.row(scenario=a.WEAK), td.row(scenario=a.CONTROL))
        state = self.build(arbiter=arbiter, prd=td.prd_hello)
        self.assertEqual(self.sessions(), 2)                                               # the first answer, then the second
        self.assertEqual(state["holdout"]["arbitrated"], [{"id": "US-2.3", "verdict": "scenario", "settled": True}])
        self.assertEqual([r["ids"] for r in state["holdout"]["support"]], [["US-2.3"], ["US-2.3"]])

    # ---- what the reader is shown

    def test_the_reader_is_shown_the_prd_and_two_candidates_and_nothing_of_the_build_or_the_arbiter(self):
        kept = []
        real = nodes.keep_private_logs
        with mock.patch.object(nodes, "keep_private_logs", side_effect=lambda ctx, store, node: (kept.append(node), real(ctx, store, node))[1]):
            self.mirror()
        self.assertIn("holdout_support", kept)                                               # its log moves beside the store, as the arbiter's does
        node, prompt = next((n, p) for n, p in self.llm.prompts if n == "holdout_support")
        self.assertIn("The program prints goodbye", prompt)                                 # the whole PRD
        self.assertIn("Candidate A:", prompt)
        self.assertIn("Candidate B:", prompt)
        self.assertIn("cat app.txt", prompt)                                                # the check's command, as context
        for text in (td.MARK, "printed and returned", "prd_words", "The program prints\n", "arbiter", "the build"):
            self.assertNotIn(text, prompt)
        template = (tf.ROOT / "prompts/holdout_support.md").read_text().lower()
        for word in ("old", "new", "correct", "arbiter", "build"):
            self.assertNotRegex(template, rf"\b{word}\w*")
        self.assertEqual(self.llm.tools["holdout_support"], [])
        self.assertEqual(self.llm.persist[self.llm.calls.index("holdout_support")], False)   # a private session: no transcript
        self.assertEqual(self.llm.models["holdout_support"], self.cfg["models"]["holdout_support"])
        self.assertEqual(self.llm.models["holdout_support"], "claude-haiku-5-5")           # the cheapest, by default
        self.assertEqual(self.llm.schemas["holdout_support"], arb.HOLDOUT_SUPPORT)
        for other, text in self.llm.prompts:
            if other not in ("holdout_arbiter", "holdout_support"):
                self.assertNotIn("Candidate A:", text)

    def test_the_assignment_of_a_and_b_is_a_stable_hash_of_the_id_and_the_two_texts(self):
        old = {"id": "US-1.1", "title": "t", "cmd": "cat app.txt", "expect": {"exit_code": 0, "stdout_contains": ["goodbye"]}}
        labels = []
        for i in IDS:
            new = {**old, "id": i, "expect": {"exit_code": 0, "stdout_contains": ["hello"]}}
            mine, theirs = arb.support_parts({**old, "id": i}, new)
            dump = lambda x: json.dumps(x, indent=2, sort_keys=True, ensure_ascii=False)   # noqa: E731
            expected_a = bin(int.from_bytes(hashlib.sha256(f"{i}\n{dump(mine)}\n{dump(theirs)}".encode()).digest(), "big")).count("1") % 2 == 1
            text, label = arb.support_case(i, {**old, "id": i}, new)
            self.assertEqual(label, "A" if expected_a else "B")
            self.assertEqual(label, arb.support_case(i, {**old, "id": i}, new)[1])           # the same every time
            cands = tf.support_cases(f"The cases (data\n{text}")[i]
            self.assertEqual(cands[label]["expect"]["stdout_contains"], ["hello"])           # the label names the corrected one
            self.assertEqual(cands["B" if label == "A" else "A"]["expect"]["stdout_contains"], ["goodbye"])
            labels.append(label)
        self.assertEqual(labels, PINNED)                                                     # pinned: not randomness
        self.assertGreater(len(set(labels)), 1)

    def test_a_candidate_is_the_whole_check_with_the_same_keys_and_the_contents_of_every_fixture(self):
        old = {"id": "US-1.1", "title": "t", "cmd": "prog --a", "stdin": "x\n", "files": {"in": "1\n", "same": "s\n"}, "expect": {"exit_code": 0}}
        new = {**old, "cmd": "prog --b", "files": {"in": "2\n", "same": "s\n"}}
        mine, theirs = arb.support_parts(old, new)
        self.assertEqual(mine, {"cmd": "prog --a", "stdin": "x\n", "files": {"in": "1\n", "same": "s\n"}, "expect": {"exit_code": 0}})
        self.assertEqual(theirs["files"], {"in": "2\n", "same": "s\n"})                       # an unchanged file's content is shown, with its name
        added = {"id": "US-4.1", "title": "t", "cmd": "app run", "expect": {"stdout": "a\n"}}
        mine, theirs = arb.support_parts(added, {**added, "files": {"x.txt": "q"}, "expect": {"stdout": "b\n"}})
        self.assertEqual((sorted(mine), sorted(theirs)), (sorted(theirs), sorted(mine)))      # the same keys
        self.assertEqual((mine["files"], theirs["files"]), ({}, {"x.txt": "q"}))

    def test_a_long_file_is_cut_and_the_cut_is_marked(self):
        sc = {"id": "US-1.1", "title": "t", "cmd": "c", "files": {"a": "x" * 5000, "b": "y" * 5000}, "expect": {"exit_code": 0}}
        one = arb.support_candidate(sc, {"files"})
        self.assertIn("more character(s) not shown", one["files"]["a"])
        self.assertLessEqual(sum(len(v) for v in one["files"].values()), arb.MAX_SUPPORT_FILES + 200)

    def test_two_candidates_that_cannot_be_told_apart_as_shown_are_not_asked_about(self):
        big = "x" * 13000
        old = {"id": "US-3.1", "title": "t", "cmd": "app", "expect": {"stdout": big + "goodbye"}}
        self.assertEqual(arb.support_case("US-3.1", old, {**old, "expect": {"stdout": big + "hello"}}), (None, ""))     # over the cap
        files = {"id": "US-3.2", "title": "t", "cmd": "app", "files": {"a": "z" * 3000 + "1"}, "expect": {"exit_code": 0}}
        self.assertEqual(arb.support_case("US-3.2", files, {**files, "files": {"a": "z" * 3000 + "2"}}), (None, ""))   # equal as shown
        self.assertIsNotNone(arb.support_case("US-3.3", files, {**files, "expect": {"exit_code": 1}})[0])

    def test_a_pair_that_cannot_be_told_apart_is_refused_for_good_with_no_session(self):
        big = "x" * 13000
        sc = {**td.shared_scenario(1), "expect": {"exit_code": 0, "stdout_contains": [big + "goodbye"]}}
        fix = {**td.shared_scenario(1, fixed=True), "expect": {"exit_code": 0, "stdout_contains": [big + "hello"]}}
        state = self.run_it(arbiter=lambda ws, n, llm: {**td.pass_answer(llm.prompts[-1][1]), "corrections": [
            {"id": "US-1.1", "step": "expect.stdout_contains", "prd_words": "prints hello", "scenario": fix}]}, scenarios=[td.GOOD_B, sc, *td.EIGHT[1:]], rounds=1)
        self.assertEqual(self.sessions(), 0)
        self.assertEqual(state["holdout"]["shared_passes"][0]["refused"], {"US-1.1": arb.SUPPORT_UNREADABLE})

    def test_the_prd_is_bounded_keeping_the_lines_of_the_criteria_and_saying_what_was_left_out(self):
        lines = [f"filler line {i} " + "x" * 80 for i in range(2000)]
        lines[1500] = "- US-1.7: the program prints goodbye"
        prd = "\n".join(lines)
        cut = arb.support_prd(prd, ["US-1.7"], limit=20000)
        self.assertLessEqual(len(cut), 20000)
        self.assertIn("- US-1.7: the program prints goodbye", cut)
        self.assertRegex(cut, r"\[\.\.\. \d+ line\(s\) of the PRD left out here \.\.\.\]")
        self.assertEqual(arb.support_prd("short", ["US-1.7"]), "short")

    # ---- the record, the event, the report

    def test_the_record_the_event_and_the_report_line_have_ids_and_counts(self):
        state = self.mirror()
        self.assertEqual(state["holdout"]["support"], [{"round": 1, "ids": IDS, "taken": 0, "refused": 8}])
        self.assertEqual(state["holdout"]["support_totals"], {"taken": 0, "refused": 8})
        ev = [e for e in self.events() if e["kind"] == "holdout_support"]
        self.assertEqual([(e["round"], e["ids"], e["taken"], e["refused"]) for e in ev], [(1, IDS, 0, 8)])
        self.assertIn("8 correction(s) of what a check expects (a rename of fixtures included) were read against the PRD by an independent reader", self.report())
        self.assertIn("0 confirmed", self.report())
        self.assertIn("8 refused", self.report())
        for text in (json.dumps(state), self.report(), json.dumps(self.events())):
            self.assertNotIn(td.MARK, text)

    def test_the_report_counts_what_the_reading_confirmed(self):
        self.support = choosing(self, "hello")
        state = self.run_it(rounds=1)
        self.assertEqual(state["holdout"]["support"], [{"round": 1, "ids": IDS, "taken": 8, "refused": 0}])
        self.assertIn("8 confirmed", self.report())

    def test_the_kind_of_event_and_the_settings_are_known(self):
        from factory import cli
        self.assertIn("holdout_support", cli.EVENT_KINDS)
        cfg = tomllib.loads((tf.ROOT / "config.toml").read_text())
        self.assertIs(cfg["holdout_support"], True)
        for table in ("models", "effort", "node_budget_usd", "timeouts_s"):
            self.assertIn("holdout_support", cfg[table], table)
        self.assertTrue((tf.ROOT / "prompts/holdout_support.md").is_file())
        for placeholder in ("$prd", "$cases"):
            self.assertIn(placeholder, (tf.ROOT / "prompts/holdout_support.md").read_text())
        self.assertIn("holdout_support", (tf.ROOT / "docs/settings.md").read_text())
        self.assertIn("holdout_support", (tf.ROOT / "docs/hidden-scenarios.md").read_text())
        self.assertIn("holdout_support", (tf.ROOT / "docs/pipeline.md").read_text())
        for name in ("holdout_arbiter", "holdout_shared"):
            self.assertIn("independent reader who is not told what the program does", (tf.ROOT / f"prompts/{name}.md").read_text())

    # ---- the bound

    def test_more_corrections_than_the_bound_judge_the_first_twelve_by_id_and_refuse_the_rest(self):
        self.assertEqual(arb.MAX_SUPPORT_BATCH, 12)
        many = [td.shared_scenario(i) for i in range(1, 15)]
        ids = [s["id"] for s in many]

        def arbiter(ws, n, llm):
            return {"shared": True, "reason": "x", "corrections": [{"id": i, "step": "expect.stdout_contains", "prd_words": "prints hello",
                                                                       "scenario": td.shared_scenario(int(i.split(".")[1]), fixed=True)} for i in ids]}
        self.support = choosing(self, "hello")
        state = self.run_it(arbiter=arbiter, scenarios=[td.GOOD_B, *many], rounds=1)
        self.assertEqual(self.sessions(), 1)
        shown = list(tf.support_cases(next(p for n, p in self.llm.prompts if n == "holdout_support")))
        self.assertEqual(shown, ids[:12])                                                   # id order: US-1.10 before US-1.13, not by text
        self.assertEqual(state["holdout"]["support"], [{"round": 1, "ids": ids[:12], "taken": 12, "refused": 2}])
        self.assertEqual({i: v for i, v in state["holdout"]["shared_passes"][0]["refused"].items()}, {"US-1.13": arb.SUPPORT_CAPPED, "US-1.14": arb.SUPPORT_CAPPED})
        stored = self.stored()
        self.assertEqual([stored[i]["expect"]["stdout_contains"] for i in ids], [["hello"]] * 12 + [["goodbye"]] * 2)


class TheReportLine(unittest.TestCase):
    def test_the_line_reports_the_running_totals_not_the_bounded_list(self):
        ho = {"support": [{"round": 1, "ids": ["US-1.1"], "taken": 1, "refused": 0}] * arb.MAX_SUPPORT_RECORDS, "support_totals": {"taken": 90, "refused": 15}}
        text = "\n".join(dp.report_lines({"holdout": ho}))
        self.assertIn("105 correction(s)", text)
        self.assertIn("90 confirmed", text)
        self.assertIn("15 refused", text)


class AfterTheFix(Reader, tf.Base):
    """The roads after a fix: a check that fails in two rounds running although its issue was tried is arbitrated with no dispute."""
    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.support = None

    build = td.Arbitration.build
    store = td.Arbitration.store
    stored = td.Arbitration.stored
    report = td.Arbitration.report
    events = td.Arbitration.events
    implement_first = td.Arbitration.implement
    implement = td.AfterAFix.implement
    run_it = td.AfterAFix.run_it
    quiet = staticmethod(td.AfterAFix.quiet)
    GAVE_UP = td.AfterAFix.GAVE_UP

    def test_the_plain_mirror_after_a_failed_fix_is_refused_and_the_run_is_partial(self):
        self.support = choosing(self, "goodbye")
        state = self.run_it(td.answering(td.row(prd_words="The program prints")), prd=td.prd_bye, rounds=3)
        self.assertEqual(self.stored()["US-2.3"]["expect"]["stdout_contains"], ["goodbye"])
        self.assertEqual(self.llm.calls.count("holdout_support"), 1)
        self.assertEqual(state["outcome"], "partial")
        self.assertEqual(state["holdout"]["support"][0]["refused"], 1)

    def test_a_reading_that_could_not_be_had_writes_no_entry_and_a_later_round_asks_again(self):
        good = choosing(self, "hello")
        self.support = lambda ws, n: LLMResult(ok=False, infra=True, error="session ended in an error: the API is overloaded " + td.MARK) if n == 1 else good(ws, n)
        state = self.run_it(td.answering(td.row()), rounds=4)
        self.assertEqual(self.llm.calls.count("holdout_support"), 2)
        self.assertEqual(self.llm.calls.count("holdout_arbiter"), 2)                    # the arbiter is asked again: the outage left no entry
        self.assertEqual(self.stored()["US-2.3"]["expect"], td.FIXED["expect"])          # stored once the reading could be had
        self.assertEqual([r["round"] for r in state["holdout"]["support"]], [3])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))
        for text in (self.ctx_.log_dir.joinpath("run.log").read_text(), json.dumps(self.events())):
            self.assertNotIn(td.MARK, text)

    def test_a_short_budget_for_the_reading_leaves_no_entry_and_a_later_round_asks_again(self):
        real, calls = nodes.budget_short, []

        def short(ctx, st, est):
            if est == nodes.session_estimate(ctx, st, "holdout_support") and not calls:
                calls.append(est)
                return (0.0, est)
            return real(ctx, st, est)
        with mock.patch.object(nodes, "budget_short", side_effect=short):
            state = self.run_it(td.answering(td.row()), rounds=4)
        self.assertEqual(self.llm.calls.count("holdout_support"), 1)
        self.assertEqual([r["round"] for r in state["holdout"]["support"]], [3])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))

    RENAME_OLD = {"id": "US-2.3", "title": "criterion US-2.3", "cmd": 'cat "$HOLDOUT_TMP/$(cat app.txt).txt"', "files": {"goodbye.txt": "ok\n"},
                  "expect": {"exit_code": 0, "stdout_contains": ["ok"]}}

    def test_a_rename_that_only_mirrors_the_build_is_read_and_refused(self):
        renamed = {**self.RENAME_OLD, "files": {"hello.txt": "ok\n"}}   # the build's app.txt says hello: the file name is input to the program
        self.support = naming(self, "goodbye.txt")
        state = self.run_it(td.answering(td.row(scenario=renamed, step="files", prd_words="The program prints")), prd=td.prd_bye, rounds=3, scenarios=[td.GOOD, self.RENAME_OLD])
        self.assertEqual(list(self.stored()["US-2.3"]["files"]), ["goodbye.txt"])
        self.assertEqual(self.llm.calls.count("holdout_support"), 1)                  # a rename is read like any correction
        self.assertNotEqual(state["outcome"], "complete")

    def test_a_genuine_rename_is_read_and_taken_when_the_checks_own_helper_opens_that_name(self):
        self.support = naming(self, "1.out")
        old = td.wrong_on_its_face(1)
        state = self.run_it(lambda ws, n: {"verdicts": [td.face_row(1)]}, prd=td.prd_hello, rounds=3, scenarios=[td.GOOD, old])
        prompt = next(p for n, p in self.llm.prompts if n == "holdout_support")
        self.assertIn('cat \\"$HOLDOUT_TMP/1.out\\"', prompt)                          # the helper's own content is shown, so the name is decidable
        self.assertEqual(self.llm.calls.count("holdout_support"), 1)
        self.assertIn("1.out", self.stored()["US-3.1"]["files"])
        self.assertEqual(state["outcome"], "complete", state.get("partial_reasons"))


class ThePicks(unittest.TestCase):
    def test_only_a_usable_pick_of_an_asked_id_counts_and_two_different_picks_of_one_id_are_unclear(self):
        out = {"verdicts": [{"id": "US-1.1", "pick": "A"}, {"id": "US-1.2", "pick": "C"}, {"id": "US-9.9", "pick": "A"}, {"id": "US-1.3", "pick": "A"},
                            {"id": "US-1.3", "pick": "B"}, "junk", {"pick": "A"}, {"id": "US-1.4", "pick": "neither"}]}
        self.assertEqual(arb.support_picks(out, ["US-1.1", "US-1.2", "US-1.3", "US-1.4", "US-1.5"]), {"US-1.1": "A", "US-1.3": "unclear", "US-1.4": "neither"})
        for bad in (None, [], {}, {"verdicts": None}, {"verdicts": "A"}):
            self.assertEqual(arb.support_picks(bad, ["US-1.1"]), {})


if __name__ == "__main__":
    unittest.main()
