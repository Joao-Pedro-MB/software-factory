"""Section C of the run-survival follow-up: tokens that include the subagents', the factory's commit in the state and
the serious findings per review round in `factory stats`. Names from test_factory are reached through the module, so the
classes there are not collected a second time."""
from __future__ import annotations

import csv
import io
import unittest
from unittest import mock

import test_factory as tf
from factory import bench, cli, llm, nodes, revision, stats

USAGE = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 4}


def model(i=1, o=2, r=3, w=4, **extra):
    return {"inputTokens": i, "outputTokens": o, "cacheReadInputTokens": r, "cacheCreationInputTokens": w, **extra}


class TokensIncludeSubagents(unittest.TestCase):
    def test_tokens_are_the_sum_over_the_models_of_the_result(self):
        doc = {"usage": USAGE, "modelUsage": {"a": model(10, 20, 30, 40, costUSD=1), "b": model(1, 1, 1, 1)}}
        m = llm.session_meta(doc)
        self.assertEqual((m["tokens_in"], m["tokens_out"], m["cache_read"], m["cache_write"]), (11, 21, 31, 41))

    def test_without_model_usage_the_main_thread_figures_are_kept(self):
        for doc in ({"usage": USAGE}, {"usage": USAGE, "modelUsage": {}}, {"usage": USAGE, "modelUsage": []},
                    {"usage": USAGE, "modelUsage": "x"}):
            self.assertEqual(llm.session_meta(doc)["tokens_in"], 1, doc)

    def test_a_partly_usable_model_usage_is_not_used_at_all(self):
        # one model with a missing, negative, boolean or oversized figure: the sum would look complete and be short, so
        # the whole object is set aside and every field comes from `usage` (never a mix of the two sources)
        for bad in (model(1, 2, 3, None), {"inputTokens": 5}, model(-1), model(True), model(10 ** 13), "x", None):
            doc = {"usage": USAGE, "modelUsage": {"a": model(10, 20, 30, 40), "b": bad}}
            m = llm.session_meta(doc)
            self.assertEqual((m["tokens_in"], m["tokens_out"], m["cache_read"], m["cache_write"]), (1, 2, 3, 4), bad)

    def test_a_sum_that_is_too_large_or_too_many_models_is_not_believed(self):
        big = {"a": model(llm.MAX_COUNT, 0, 0, 0), "b": model(1, 0, 0, 0)}
        self.assertEqual(llm.session_meta({"usage": USAGE, "modelUsage": big})["tokens_in"], 1)
        many = {f"m{i}": model() for i in range(llm.MAX_USAGE_MODELS + 1)}
        self.assertEqual(llm.session_meta({"usage": USAGE, "modelUsage": many})["tokens_in"], 1)

    def test_nothing_usable_anywhere_gives_no_token_keys_and_no_error(self):
        m = llm.session_meta({"num_turns": 2, "modelUsage": {"a": {}}, "usage": "x"})
        self.assertEqual(m, {"turns": 2})

    def test_record_session_keeps_the_figures_meta_carries(self):
        state: dict = {}
        res = llm.LLMResult(ok=True, models=("a",), meta={"tokens_in": 11, "tokens_out": 21})
        nodes.record_session(state, "review", "", "m", res, 0.1, 1.0)
        self.assertEqual((state["sessions"][0]["tokens_in"], state["sessions"][0]["tokens_out"]), (11, 21))


H1, H2, H3 = "a" * 40, "b" * 40, "c" * 40


class FactoryCommitInTheState(unittest.TestCase):
    def note(self, state, value):
        with mock.patch.object(revision, "factory_commit", return_value=value):
            revision.note(state)
        return state

    def test_the_first_commit_is_recorded_and_the_same_one_is_not_recorded_again(self):
        state = self.note({}, H1)
        self.assertEqual(state["factory_commits"], [H1])
        self.assertEqual(self.note(state, H1)["factory_commits"], [H1])

    def test_a_different_commit_after_a_resume_is_added_and_going_back_is_a_change(self):
        state = {}
        for value in (H1, H2, H2, H1):
            self.note(state, value)
        self.assertEqual(state["factory_commits"], [H1, H2, H1])

    def test_a_checkout_that_cannot_be_told_records_nothing(self):
        self.assertNotIn("factory_commits", self.note({}, None))
        self.assertEqual(self.note({"factory_commits": [H1]}, None)["factory_commits"], [H1])

    def test_the_list_is_short_and_a_state_that_is_odd_does_not_raise(self):
        state = {}
        for i in range(30):
            self.note(state, f"{i:040x}")
        self.assertEqual(len(state["factory_commits"]), revision.MAX_COMMITS)
        self.assertEqual(state["factory_commits"][-1], f"{29:040x}")
        for odd in ("x", 3, {"a": 1}, [1, None, "y"]):
            self.assertEqual(self.note({"factory_commits": odd}, H1)["factory_commits"], [H1])

    def test_the_bench_still_has_the_function_and_its_row_keeps_the_meaning(self):
        self.assertIs(bench.factory_commit, revision.factory_commit)

    def test_the_module_does_not_import_the_graph_or_the_bench(self):
        src = (tf.ROOT / "factory" / "revision.py").read_text()
        self.assertNotIn("import bench", src)
        self.assertNotIn("nodes", src.replace("note", ""))


class RunRecordsTheFactoryCommit(tf.Base):
    """Every start or resume goes through `cli.run`."""

    def sandboxed(self):
        pol = tf.sandbox.Policy(tf.Path(self.tmp.name) / "home", (), (), (), True)
        return mock.patch.object(cli.Ctx, "_policies", new=(pol, pol))

    def test_a_start_and_a_resume_record_the_commit_when_it_differs(self):
        seen = []

        class Fake:
            def run(self, ctx, st):
                seen.append(list(st.get("factory_commits", [])))
                return {**st, "node": tf.END}
        state = {"slug": "app", "idea": "x", "node": "research", "cost_usd": 0.0}
        for value in (H1, H1, H2):
            with mock.patch.object(cli, "build_graph", return_value=Fake()), mock.patch.object(cli, "check_sandbox"), \
                 mock.patch.object(cli, "print_status"), mock.patch.object(cli.gitops, "configure"), self.sandboxed(), \
                 mock.patch.object(revision, "factory_commit", return_value=value):
                cli.run(self.ws, state, self.cfg)
        self.assertEqual(seen, [[H1], [H1], [H1, H2]])
        self.assertEqual(state["factory_commits"], [H1, H2])


def review(rnd, blocker=0, major=0, minor=0, **kw):
    return {"kind": "review", "round": rnd, "verdict": "changes", "blocker": blocker, "major": major, "minor": minor, **kw}


class StatsShowsCommitAndSeriousFindings(tf.FactoryStats):
    """Uses the helpers of `FactoryStats`; its tests are not run again here (see the end of this file)."""

    def row(self, events=(), **state):
        self.sandboxed("app", state=self.state(**state), events=list(events) if events is not None else None)
        return self.collect()[0][0]

    def test_serious_findings_per_round_are_blockers_and_majors_in_round_order(self):
        r = self.row([review(2, 0, 1, 5), review(1, 2, 1), review(3)])
        self.assertEqual(stats.cells(r)["serious_by_round"], "3,1,0")

    def test_a_repeated_round_counts_once_with_its_last_event(self):
        r = self.row([review(1, 1, 1), review(1, 0, 1), review(2, 4, 0)])
        self.assertEqual(stats.cells(r)["serious_by_round"], "1,4")

    def test_a_run_with_no_log_or_no_review_shows_nothing_not_zero(self):
        self.assertEqual(stats.cells(self.row(None))["serious_by_round"], "")
        self.assertEqual(stats.cells(self.row(self.EVENTS))["serious_by_round"], "")

    def test_odd_review_events_are_ignored_and_never_raise(self):
        odd = [review("1", 1, 1), review(True, 1, 1), review(0, 1, 1), review(-1, 1, 1), review(10 ** 9, 1, 1),
               review(1, "x", 1), review(1, -1, 1), review(1, float("inf"), 0), {"kind": "review"}, {"kind": "review", "round": 1},
               review(2.5, 1, 0), review(3, 1, 2, extra="\x1b[31m")]
        r = self.row(odd)
        self.assertEqual(stats.cells(r)["serious_by_round"], "3")   # only round 3 is whole
        r = self.row([review(n, 1, 0) for n in range(1, 500)])
        self.assertLessEqual(len(stats.cells(r)["serious_by_round"].split(",")), stats.MAX_ROUNDS_SHOWN)

    def test_the_commit_is_short_in_the_table_and_whole_in_the_csv(self):
        full = "0123456789abcdef" * 2 + "01234567"
        r = self.row(self.EVENTS, factory_commits=[full + "+dirty"])
        cell = stats.cells(r)["factory_commit"]
        self.assertEqual(cell, full[:10] + "+dirty")
        parsed = list(csv.reader(io.StringIO(stats.csv_text([r]))))
        col = parsed[0].index("factory_commit")
        self.assertEqual(parsed[1][col], full + "+dirty")
        self.assertEqual(parsed[2][col], "")   # the totals row

    def test_more_than_one_commit_is_marked_and_the_last_one_is_shown(self):
        r = self.row(self.EVENTS, factory_commits=[H1, H2, H3])
        self.assertEqual(stats.cells(r)["factory_commit"], "c" * 10 + " (3)")
        parsed = list(csv.reader(io.StringIO(stats.csv_text([r]))))
        self.assertEqual(parsed[1][parsed[0].index("factory_commit")], ";".join([H1, H2, H3]))

    def test_a_state_without_commits_or_with_odd_ones_shows_none(self):
        self.assertEqual(stats.cells(self.row(self.EVENTS))["factory_commit"], "")
        for odd in ("x", 3, {"a": 1}, [None, 5, "../x", "g" * 40, "a" * 39, "a" * 40 + "+dirty\n", "A" * 40]):
            self.assertEqual(stats.cells(self.row(self.EVENTS, factory_commits=odd))["factory_commit"], "", odd)
        r = self.row(self.EVENTS, factory_commits=["../x", H1, 7, H2 + "+dirty"])
        self.assertEqual(stats.cells(r)["factory_commit"], "b" * 10 + "+dirty (2)")

    def test_the_totals_row_and_the_table_stay_sensible(self):
        self.sandboxed("a", state=self.state("a", factory_commits=[H1, H2 + "+dirty"]), events=[review(1, 2, 0), review(2, 0, 1)])
        self.sandboxed("b", state=self.state("b"), events=None)
        rows, _ = self.collect()
        total = stats.cells(stats.total_of(rows))
        self.assertEqual((total["factory_commit"], total["serious_by_round"]), ("", ""))
        text = stats.table_text(rows)
        header = text.splitlines()[0]
        self.assertIn("factory", header)
        self.assertIn("serious/round", header)
        self.assertIn("2,1", text)
        self.assertLessEqual(max(len(l) for l in text.splitlines()), 330)
        parsed = list(csv.reader(io.StringIO(stats.csv_text(rows))))
        self.assertTrue(all(len(x) == len(stats.COLUMNS) for x in parsed))
        self.assertEqual(parsed[0][-2:], ["factory_commit", "serious_by_round"])


for _name in dir(tf.FactoryStats):   # the helpers of `FactoryStats` are used, its tests are not run again: a name set to None is no test
    if _name.startswith("test") and _name not in StatsShowsCommitAndSeriousFindings.__dict__:
        setattr(StatsShowsCommitAndSeriousFindings, _name, None)


if __name__ == "__main__":
    unittest.main()
