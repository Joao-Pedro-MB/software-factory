"""`factory watch`: the queue's rules with a fake runner, and whole runs of a feature, a bug and a failed spec with a fake model."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_bug_runs as tb
import test_change as tc
import test_factory as tf
import test_solve_runs as tsr
from factory import change, cli, gitops, safefs, services, solve, watch, webhook
from factory.watch import MACHINE, Outcome

BAD = Outcome(MACHINE, "the login has expired")


class QueueRules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = Path(tmp.name)
        self.said: list[str] = []
        self.waits: list[float] = []

    def spec(self, *names: str, text: str = "do it\n") -> None:
        for n in names:
            (self.q / n).write_text(text)

    def watch(self, fn, **kw):
        return watch.watch_queue(self.q, fn, **{"once": True, "log": self.said.append, "sleep_fn": self.waits.append, **kw})

    def record(self) -> dict:
        return json.loads((self.q / watch.STATE_FILE).read_text())

    def test_a_fault_of_the_machine_fails_nobody_and_stops_a_single_pass(self):
        self.spec("1.md", "2.md", "3.md")
        ran: list[str] = []
        s = self.watch(lambda p: ran.append(p.name) or BAD)
        self.assertEqual((ran, s.failed, s.stopped, s.exit_code), (["1.md", "2.md"], (), MACHINE, watch.EXIT_MACHINE))   # two in a row: it is the machine
        self.assertEqual((self.record()["1.md"]["attempts"], self.record()["1.md"]["reason"]), (0, "the login has expired"))
        s = self.watch(lambda p: True)   # mended: all run, with no flag
        self.assertEqual((s.succeeded, s.exit_code), (("3.md", "1.md", "2.md"), 0))   # those that had a fault come last

    def test_a_supervisor_waits_longer_each_time_and_goes_on_when_the_machine_is_back(self):
        self.spec("1.md", "2.md")
        self.age()
        down = [True] * 7

        def run(p):
            return BAD if down and down.pop() else True

        def sleep(s):
            self.waits.append(s)
            if len(self.waits) > 7:
                raise KeyboardInterrupt
        s = self.watch(run, once=False, poll_s=5, sleep_fn=sleep)
        self.assertEqual(self.waits, [60, 120, 240, 480, 960, 1800, 1800, 5])
        self.assertEqual(set(s.succeeded), {"1.md", "2.md"})

    def age(self):
        old = time.time() - 60
        for p in self.q.glob("*.md"):
            os.utime(p, (old, old))

    def supervise(self, fn, rounds: int, each=lambda n: None, **kw):
        def sleep(s):
            self.waits.append(s)
            if len(self.waits) > rounds:
                raise KeyboardInterrupt
            each(len(self.waits))
            self.age()
        self.age()
        return self.watch(fn, once=False, poll_s=5, sleep_fn=sleep, **kw)

    def test_a_spec_that_always_breaks_the_machine_is_set_aside_when_the_others_run(self):
        self.spec("1-odd.md", "2.md")
        s = self.supervise(lambda p: BAD if "odd" in p.name else True, 20, lambda n: self.spec(f"new-{n}.md"))
        self.assertEqual(self.record()["1-odd.md"]["status"], watch.BLOCKED)
        self.assertEqual(s.failed, ("1-odd.md",))
        ran: list[str] = []
        self.watch(lambda p: ran.append(p.name) or True, retry_failed=True)
        self.assertIn("1-odd.md", ran)

    def test_an_outage_sets_nothing_aside_however_long_it_lasts(self):
        self.spec("1.md", "2.md", "3.md")
        ran: list[str] = []
        self.supervise(lambda p: ran.append(p.name) or (True if len(ran) == 1 else BAD), 40)
        self.assertEqual([r["status"] for r in self.record().values()], ["ok", MACHINE, MACHINE])

    def test_one_spec_that_always_faults_does_not_keep_the_others_from_a_single_pass(self):
        self.spec("1-odd.md", "2.md", "3.md")
        for _ in range(2):
            self.watch(lambda p: BAD if "odd" in p.name else True)
        self.assertEqual({n: r["status"] for n, r in self.record().items()}, {"1-odd.md": MACHINE, "2.md": "ok", "3.md": "ok"})

    def test_what_a_spec_that_was_cut_off_may_have_spent_counts_for_the_ceiling(self):
        self.spec("2.md")

        def cut(p):
            raise KeyboardInterrupt
        self.watch(cut, max_spend=5.0, need=lambda p: 4.0)
        self.assertEqual((self.record()["2.md"]["status"], self.record()["2.md"]["reserved_usd"]), (watch.RUNNING, 4.0))
        self.spec("1.md")
        ran: list[str] = []
        s = self.watch(lambda p: ran.append(p.name) or Outcome(watch.OK, cost_usd=4.0), max_spend=5.0, need=lambda p: 4.0)
        self.assertEqual((ran, s.exit_code), ([], watch.EXIT_CEILING))
        (self.q / "1.md").unlink()
        self.watch(lambda p: ran.append(p.name) or Outcome(watch.OK, slug="two", cost_usd=4.0), max_spend=5.0, need=lambda p: 1.0)
        self.assertEqual((ran, watch._spent(self.record())), (["2.md"], 4.0))   # finished on what was set apart for it, and counted once

    def test_a_fault_before_the_run_is_reached_keeps_what_is_known_of_it(self):
        self.spec("1.md")
        self.watch(lambda p: Outcome(watch.FAILURE, "red", "one", cost_usd=2.0))
        self.watch(lambda p: BAD, retry_failed=True)
        self.watch(lambda p: Outcome(watch.OK, "", "one", cost_usd=3.0))
        self.assertEqual(watch._spent(self.record()), 3.0)

    def test_a_failed_spec_is_tried_a_bounded_number_of_times_and_its_reason_is_kept(self):
        self.spec("1.md")
        runs: list[int] = []
        fails = lambda p: runs.append(1) or Outcome(watch.FAILURE, "the gate is red", "one", cost_usd=2.0)   # noqa: E731
        for _ in range(5):
            self.watch(fails, retry_failed=True)
        self.assertEqual((len(runs), self.record()["1.md"]["reason"]), (watch.MAX_ATTEMPTS, "the gate is red"))
        self.assertTrue(any("the gate is red" in line for line in self.said))
        self.assertEqual(self.record()["1.md"]["cost_usd"], 2.0)   # one run taken up again, not three

    def test_a_failure_that_cannot_end_otherwise_is_not_tried_again_and_neither_is_a_partial_one(self):
        self.spec("1.md", "2.md")
        runs: list[str] = []
        self.watch(lambda p: runs.append(p.name) or (Outcome(watch.FAILURE, "x", final=True) if p.name == "1.md" else Outcome(watch.PARTIAL, "y")), retry_failed=True)
        s = self.watch(lambda p: runs.append(p.name) or True, retry_failed=True)
        self.assertEqual((runs, s.processed), (["1.md", "2.md"], ()))

    def test_partial_is_not_success_and_not_failure(self):
        self.spec("1.md")
        s = self.watch(lambda p: Outcome(watch.PARTIAL, "one check fails"))
        self.assertEqual((s.partial, s.failed, s.exit_code), (("1.md",), (), 2))

    def test_the_ceiling_holds_across_calls_and_starts_nothing_that_may_pass_it(self):
        self.spec("1.md", "2.md", "3.md")
        kw = {"max_spend": 10.0, "need": lambda p: 4.0}
        s = self.watch(lambda p: Outcome(watch.OK, cost_usd=3.5, slug=p.name), **kw)
        self.assertEqual((s.succeeded, s.stopped, s.exit_code), (("1.md", "2.md"), "ceiling", watch.EXIT_CEILING))
        self.assertEqual(self.watch(lambda p: True, **kw).processed, ())
        self.assertEqual(self.watch(lambda p: True, **{**kw, "max_spend": 11.0}).succeeded, ("3.md",))

    def test_the_text_that_was_run_is_what_is_recorded_so_an_edit_during_the_run_is_seen(self):
        self.spec("1.md")

        def run(p):
            p.write_text("something else\n")
            return True
        self.watch(run)
        self.assertEqual(self.watch(lambda p: True, rerun_changed=True).processed, ("1.md",))

    def test_a_file_that_is_still_being_written_is_left_for_the_next_look(self):
        self.spec("1.md")
        self.assertEqual(watch.pending_specs(self.q, {}, settled_before=time.time() - 60), [])
        self.assertEqual(len(watch.pending_specs(self.q, {}, settled_before=time.time() + 1)), 1)

    def test_a_record_that_cannot_be_read_stops_the_queue_instead_of_paying_for_everything_again(self):
        self.spec("1.md")
        (self.q / watch.STATE_FILE).write_text("{")
        with self.assertRaises(RuntimeError):
            self.watch(lambda p: True)


    def test_a_single_pass_tries_each_spec_once_and_goes_on_past_one_fault(self):
        self.spec("1.md", "2.md", "3.md", "4.md")
        ran: list[str] = []
        fn = lambda p: ran.append(p.name) or {"1.md": BAD, "2.md": Outcome(watch.FAILURE, "red"), "3.md": BAD}.get(p.name, True)   # noqa: E731
        s = self.watch(fn, retry_failed=True)
        self.assertEqual((ran, s.succeeded, s.failed, s.exit_code), (["1.md", "2.md", "3.md", "4.md"], ("4.md",), ("2.md",), watch.EXIT_MACHINE))
        (self.q / "2.md").unlink()
        ran.clear()
        self.assertEqual((self.watch(fn).exit_code, sorted(ran)), (watch.EXIT_MACHINE, ["1.md", "3.md"]))   # two in a row: the pass ends

    def test_a_change_that_only_lacks_its_pull_request_does_not_count_towards_the_two(self):
        self.spec("1.md", "2.md", "3.md")
        ran: list[str] = []
        s = self.watch(lambda p: ran.append(p.name) or Outcome(MACHINE, "gh is down", done=True))
        self.assertEqual((ran, s.exit_code), (["1.md", "2.md", "3.md"], watch.EXIT_MACHINE))

    def test_a_fault_is_said_by_the_exit_status_also_when_the_ceiling_ends_the_pass(self):
        self.spec("1.md", "2.md")
        s = self.watch(lambda p: BAD, max_spend=5.0, need=lambda p: 6.0 if p.name == "2.md" else 1.0)
        self.assertEqual((s.stopped, s.exit_code), (MACHINE, watch.EXIT_MACHINE))

    def test_an_interrupted_single_pass_does_not_exit_0(self):
        self.spec("1.md")

        def cut(p):
            raise KeyboardInterrupt   # what SIGTERM and Ctrl-C end up as
        self.assertEqual(self.watch(cut).exit_code, watch.EXIT_STOPPED)

    def test_a_spec_refused_for_nothing_runs_again_once_its_text_has_changed(self):
        self.spec("1.md", "2.md")
        self.watch(lambda p: Outcome(watch.FAILURE, "unknown base", "one", final=True, cost_usd=0.0 if p.name == "1.md" else 2.0))
        ran: list[str] = []
        self.assertEqual(self.watch(lambda p: ran.append(p.name) or True).processed, ())
        self.spec("1.md", "2.md", text="written again\n")
        self.watch(lambda p: ran.append(p.name) or True)
        self.assertEqual(ran, ["1.md"])   # the one that cost something waits for --rerun-changed
        self.assertIn("1.md: its text has changed since it was refused: taken up again", self.said)

    def test_a_spec_held_for_the_rules_about_ai_runs_again_only_without_pull_requests(self):
        self.spec("1.md")
        held = Outcome(watch.FAILURE, "rules", "one", final=True, ai_rules_unread=True)
        self.watch(lambda p: held, open_pr=True)
        for kw in ({"open_pr": True}, {"open_pr": True, "retry_failed": True}, {}):   # a plain function says nothing of pull requests
            self.assertEqual(self.watch(lambda p: True, **kw).processed, (), kw)
        self.assertEqual(self.watch(lambda p: True, open_pr=False).succeeded, ("1.md",))
        self.assertEqual(self.watch(lambda p: True, open_pr=False).processed, ())

    def test_a_spec_that_was_held_and_then_kills_the_queue_stays_set_aside(self):
        class Killed(BaseException):
            pass

        def die(p):
            raise Killed
        self.spec("1.md")
        self.watch(lambda p: Outcome(watch.FAILURE, "rules", "one", final=True, ai_rules_unread=True), open_pr=True)
        for _ in range(watch.MAX_FAULTS):
            with self.assertRaises(Killed):
                self.watch(die, open_pr=False)
        self.watch(die, open_pr=False)   # set aside now: not run
        self.assertEqual(self.record()["1.md"]["status"], watch.BLOCKED)
        self.assertEqual(self.watch(die, open_pr=False).processed, ())

    def test_a_spec_that_kills_the_queue_again_and_again_is_set_aside(self):
        class Killed(BaseException):
            """Nothing catches it: what a kill of the process leaves in the record."""
        self.spec("1.md", "2.md")
        ran: list[str] = []

        def run(p):
            ran.append(p.name)
            if p.name == "1.md":
                raise Killed
            return True
        kw = {"max_spend": 5.0, "need": lambda p: 4.0 if p.name == "1.md" else 1.0}
        for _ in range(watch.MAX_FAULTS):
            with self.assertRaises(Killed):
                self.watch(run, **kw)
        s = self.watch(run, **kw)
        self.assertEqual((ran.count("1.md"), self.record()["1.md"]["status"], s.failed), (watch.MAX_FAULTS, watch.BLOCKED, ("1.md",)))
        self.assertIn("killed 5 times", self.record()["1.md"]["reason"])
        s = self.watch(lambda p: Outcome(watch.OK, slug="one", cost_usd=3.0), retry_failed=True, **kw)   # what was set apart for it is not counted twice
        self.assertEqual((s.succeeded, watch._spent(self.record())), (("1.md",), 3.0))

    def test_an_orderly_stop_is_not_a_kill(self):
        self.spec("1.md")

        def cut(p):
            raise KeyboardInterrupt
        for _ in range(watch.MAX_FAULTS + 2):
            self.watch(cut)
        self.assertEqual(self.watch(lambda p: True).succeeded, ("1.md",))

    def test_an_error_of_a_run_is_recorded_with_what_it_had_spent(self):
        self.spec("1.md", "2.md")
        cfg = {"builds_dir": str(self.q / "builds"), "total_budget_usd": 5.0}

        def run(ws, state, cfg):
            state["cost_usd"] = 4.0
            raise OSError(28, "No space left on device") if state["slug"] == "1" else KeyError("plan")
        runner = watch.Runner(lambda: cfg, run, cli.slugify)
        self.watch(runner, max_spend=9.0, need=runner.need)
        rec = self.record()
        self.assertEqual([(r["status"], r["cost_usd"]) for r in rec.values()], [(MACHINE, 4.0), (watch.FAILURE, 4.0)])
        self.spec("3.md")
        self.assertNotIn("3.md", self.watch(runner, max_spend=9.0, need=runner.need).processed)

    def test_a_record_that_cannot_be_written_stops_the_queue_and_the_one_on_disk_is_kept(self):
        self.spec("1.md", "2.md")
        self.watch(lambda p: Outcome(watch.OK, cost_usd=1.0), need=lambda p: 1.0, max_spend=1.0)
        was = (self.q / watch.STATE_FILE).read_text()
        with mock.patch.object(watch.safefs, "atomic_write", side_effect=OSError(28, "No space left on device")):
            with self.assertRaisesRegex(RuntimeError, "cannot be written.*No space left"):
                self.watch(lambda p: True)
        self.assertEqual((self.q / watch.STATE_FILE).read_text(), was)


    def test_a_name_that_is_not_text_stops_nothing(self):
        with open(os.path.join(os.fsencode(self.q), b"0-caf\xe9.md"), "wb") as f:
            f.write(b"an idea\n")
        self.spec("1.md")
        (self.q / "builds" / "0-caf").mkdir(parents=True)
        (self.q / "builds" / "0-caf" / "taken").write_text("x")
        runner = watch.Runner(lambda: {"builds_dir": str(self.q / "builds"), "total_budget_usd": 1.0},
                              lambda ws, state, cfg: state.update(node="END") or 0, cli.slugify)
        s = self.watch(runner, max_spend=9.0, need=runner.need, log=lambda t: self.said.append(t.encode("utf-8").decode()))
        self.assertEqual(len(s.succeeded), 2, self.said)

    def test_a_spec_whose_need_cannot_be_told_is_its_own_fault(self):
        self.spec("1.md", "2.md")
        ran: list[str] = []

        def need(p):
            if p.name == "1.md":
                raise PermissionError(13, "Permission denied")
            return 1.0
        s = self.watch(lambda p: ran.append(p.name) or True, max_spend=9.0, need=need)
        self.assertEqual((ran, self.record()["1.md"]["status"], s.exit_code), (["2.md"], MACHINE, watch.EXIT_MACHINE))

    def test_what_a_killed_run_may_have_spent_stays_set_apart_until_its_cost_is_known(self):
        class Killed(BaseException):
            pass

        def kill(p):
            raise Killed
        self.spec("a.md")
        with self.assertRaises(Killed):
            self.watch(kill, max_spend=15.0, need=lambda p: 10.0)
        for out in (BAD, Outcome(watch.FAILURE, "names taken", final=True)):
            self.watch(lambda p, out=out: out, max_spend=15.0, need=lambda p: 10.0)
            self.assertEqual(watch._spent(self.record()), 10.0, out.reason)
        self.spec("b.md")
        ran: list[str] = []
        self.watch(lambda p: ran.append(p.name) or True, max_spend=15.0, need=lambda p: 10.0)
        self.assertEqual(ran, [])

    def test_an_interrupted_pass_exits_130_also_beside_a_failed_spec(self):
        self.spec("1.md", "2.md")

        def run(p):
            if p.name == "2.md":
                raise KeyboardInterrupt
            return Outcome(watch.FAILURE, "red")
        self.assertEqual(self.watch(run).exit_code, watch.EXIT_STOPPED)


class SpecFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = Path(tmp.name)
        (self.q / "shop").mkdir()

    def read(self, text: str, repo: str = "") -> watch.Spec:
        (self.q / "s.md").write_text(text)
        return watch.read_spec(self.q / "s.md", repo)

    def test_a_plain_text_is_a_new_project(self):
        s = self.read("# A todo CLI\n\nwith tags\n")
        self.assertEqual((s.kind, s.text), ("new", "# A todo CLI\n\nwith tags"))

    def test_the_keys_name_the_project_and_the_kind(self):
        s = self.read("---\nkind: bug\nrepo: shop   # beside this file\ntest-cmd: make test\nbudget: $4\n---\nThe total is wrong\n")
        self.assertEqual((s.kind, s.repo, s.test_cmd, s.budget, s.text), ("bug", str((self.q / "shop").resolve()), "make test", 4.0, "The total is wrong"))
        self.assertEqual(self.read("add tags", str(self.q / "shop")).kind, "feature")
        self.assertEqual(self.read("---\nkind: new\n---\nanother", str(self.q / "shop")).kind, "new")

    def test_a_byte_order_mark_and_blank_lines_do_not_turn_a_bug_into_a_new_project(self):
        for start in ("\ufeff", "\n", "\ufeff\n  \n"):
            self.assertEqual(self.read(start + "---\nkind: bug\nrepo: shop\n---\nx\n").kind, "bug", repr(start))

    def test_a_repo_that_cannot_be_read_is_refused_for_that_spec_alone(self):
        for repo in ("~nosuchuser9/shop", "a\0b", "x" * 5000):
            with self.assertRaises(watch.SpecError, msg=repr(repo[:20])):
                self.read(f"---\nrepo: {repo}\n---\nx\n")
        (self.q / "s.md").write_text("---\nrepo: ~nosuchuser9/shop\n---\nx\n")
        (self.q / "t.md").write_text("an idea\n")
        ran: list[str] = []
        runner = watch.Runner(lambda: {"builds_dir": str(self.q / "builds"), "total_budget_usd": 1.0},
                              lambda ws, state, cfg: ran.append(state["slug"]) or state.update(node="END") or 0, cli.slugify)
        s = watch.watch_queue(self.q, runner, once=True)
        self.assertEqual((ran, s.failed), (["t"], ("s.md",)))

    def test_the_kind_is_read_whatever_its_case(self):
        self.assertEqual(self.read("---\nkind: Bug\nrepo: shop\n---\nx\n").kind, "bug")

    def test_values_keep_their_own_quotes_and_hashes(self):
        for text, want in (("#12", "#12"), ("#12 # the coupon one", "#12"), ("pytest -k 'not slow'", "pytest -k 'not slow'"), ('"pytest -k \'a # b\'" # why', "pytest -k 'a # b'"),
                           ("'main'", "main"), ("# nothing", ""), ("", "")):
            self.assertEqual(watch._value(text), want, text)

    def test_an_issue_that_does_not_exist_is_the_specs_fault_and_a_login_is_not(self):
        import subprocess
        def said(text):
            return type(solve._unread("gh", subprocess.CompletedProcess([], 1, "", text)))
        self.assertIs(said("GraphQL: Could not resolve to an issue or pull request with the number of 999."), ValueError)
        self.assertIs(said("gh: not logged in"), RuntimeError)

    def test_a_spec_says_that_the_rules_about_ai_were_read(self):
        self.assertFalse(self.read("add tags", str(self.q / "shop")).ai_rules_read)
        for value, want in (("true", True), ("Yes", True), ("false", False), ("", False)):
            self.assertIs(self.read(f"---\nrepo: shop\nai-rules-read: {value}\n---\nx\n").ai_rules_read, want, value)
        for text, why in (("---\nrepo: shop\nai_rules_read: ok\n---\nx", "ai_rules_read 'ok' is not true or false"), ("---\nkind: new\nai_rules_read: true\n---\nx", "ai_rules_read")):
            with self.assertRaises(watch.SpecError) as e:
                self.read(text)
            self.assertIn(why, str(e.exception))

    def test_front_matter_of_the_document_itself_is_text(self):
        text = "---\ntitle: Shop\n---\nBuild a shop"
        self.assertEqual(self.read(text).text, text)

    def test_what_cannot_be_followed_is_refused_and_says_why(self):
        for text, why in (("---\nkind: feature\nbugdet: 3\nrepo: shop\n---\nx", "bugdet"), ("---\nkind: feature\n---\nx", "--repo"), ("---\nkind: chore\n---\nx", "chore"),
                          ("---\nkind: bug\nrepo: nowhere\n---\nx", "not a directory"), ("---\nkind: new\nbase: main\n---\nx", "base"), ("---\nkind: new\nbudget: -1\n---\nx", "budget"),
                          ("---\nrepo: shop\n---\n", "no request")):
            with self.assertRaises(watch.SpecError) as e:
                self.read(text)
            self.assertIn(why, str(e.exception))


class WholeQueue(tsr.SolveBase):
    """The command itself on a queue, with real change runs."""

    def setUp(self):
        super().setUp()
        self.q = self.root / "queue"
        self.q.mkdir()

    def queue(self, *argv, **over):
        script = self.script(**{"diagnose": tb.reproduce, "prd": self.prd, "implement": self.work, "holdout": self.scenarios,
                                "review": lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}, **over})
        with mock.patch.object(cli, "start_gc", return_value=[]):
            return self.main("watch", str(self.q), "--once", *argv, script=script)

    @staticmethod
    def bug(ws) -> bool:
        return (ws / ".factory/repro").exists() or "spaces" in (ws / "docs/IDEA.md").read_text()

    def prd(self, ws, n):
        return tc.prd_writer(tc.change_prd(kind="fix", changes="greet") if self.bug(ws) else tc.change_prd())(ws, n)

    def work(self, ws, n):
        return self.fix(ws, n) if self.bug(ws) else self.feature(ws, n)

    def scenarios(self, ws, n):
        self.turn = getattr(self, "turn", 0) + 1
        return tc.writer(*((tc.NEW_BYE, tc.BYE_B) if self.turn == 1 else (tb.STRIPS, tb.STRIPS_TAB)))(ws, n)

    def record(self) -> dict:
        return json.loads((self.q / watch.STATE_FILE).read_text())

    def test_a_feature_and_a_bug_of_one_project_each_end_in_a_branch_of_their_own(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        (self.q / "2-spaces.md").write_text("---\nkind: bug\n---\ngreet keeps the spaces around a name\n")
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)
        self.assertEqual(self.llm.calls.count("diagnose"), 1)
        rec = self.record()
        self.assertEqual([r["result"] for r in rec.values()], ["factory/1-farewell", "factory/2-spaces"])
        self.assertIn("def bye", tc.sh(self.target, "show", "factory/1-farewell:app.py"))
        self.assertIn("strip()", tc.sh(self.target, "show", "factory/2-spaces:app.py"))
        self.assertTargetUntouched()

    def project_file(self, name: str, text: str) -> None:
        tf.write(self.target, name, text)
        tc.sh(self.target, "add", "-A")
        tc.sh(self.target, "commit", "-q", "-m", "rules")
        tc.sh(self.target, "push", "-q", "origin", "HEAD")

    def test_an_ordinary_agents_file_does_not_hold_a_pull_request_back(self):
        self.project_file("AGENTS.md", "# Guide for coding agents\n\nRun `python3 -m unittest` before finishing. Claude must not edit migrations/.\n")
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)
        self.assertEqual(self.record()["1-farewell.md"]["result"], tsr.URL)

    def test_a_spec_held_for_the_rules_is_taken_up_once_it_says_that_they_were_read(self):
        self.project_file("AI_POLICY.md", "Pull requests made with AI tools must say so.\n")
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 1, self.out + self.err)
        reason = self.record()["1-farewell.md"]["reason"]
        self.assertIn("AI_POLICY.md", reason)
        self.assertIn("ai_rules_read: true", reason)
        self.assertNotIn("--ai-rules-read", reason)
        self.assertEqual((self.llm.calls, self.asked()), ([], []))
        (self.q / "1-farewell.md").write_text("---\nai_rules_read: true\n---\nadd a farewell\n")
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)
        self.assertEqual((self.record()["1-farewell.md"]["result"], len(self.asked())), (tsr.URL, 1))

    def test_a_spec_held_for_the_rules_runs_without_pull_requests_and_not_again_with_them(self):
        self.project_file("AI_POLICY.md", "Pull requests made with AI tools must say so.\n")
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        self.queue("--repo", str(self.target), "--open-pr")
        held = self.record()
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr", "--retry-failed"), 0, self.out + self.err)
        self.assertEqual(self.record(), held)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)
        self.assertEqual((self.record()["1-farewell.md"]["result"], self.asked()), ("factory/1-farewell", []))

    def test_a_failed_spec_is_taken_up_where_it_stopped(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        self.cfg["max_node_retries"] = 0

        def broken(ws, n):
            raise cli.NodeError("no answer")
        self.assertEqual(self.queue("--repo", str(self.target), review=broken), 1)
        self.assertIn("no answer", self.record()["1-farewell.md"]["reason"])
        self.assertEqual(self.queue("--repo", str(self.target), "--retry-failed"), 0, self.out + self.err)
        self.assertEqual(self.llm.calls, ["review"])   # nothing before it was paid for twice

    def test_a_run_that_was_cut_off_before_it_was_recorded_is_finished_and_not_begun_again(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")

        def cut(ws, n):
            raise KeyboardInterrupt
        self.queue("--repo", str(self.target), review=cut)
        self.assertEqual(self.record()["1-farewell.md"]["status"], watch.RUNNING)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)
        self.assertEqual(self.llm.calls, ["review"])

    def test_a_configuration_that_is_refused_is_nobodys_failure(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        with mock.patch.object(cli, "check_login", side_effect=SystemExit("the login has expired")):
            self.assertEqual(self.queue("--repo", str(self.target)), watch.EXIT_MACHINE)
        self.assertEqual(self.record()["1-farewell.md"]["status"], MACHINE)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)

    def test_a_refusal_before_the_first_checkpoint_does_not_use_up_the_name_of_the_run(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        for _ in range(3):
            with mock.patch.object(services, "state_problem", return_value="docker is down"):
                self.assertEqual(self.queue("--repo", str(self.target)), watch.EXIT_MACHINE, self.out + self.err)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)
        self.assertEqual(self.record()["1-farewell.md"]["result"], "factory/1-farewell")

    def test_a_configuration_that_breaks_while_the_queue_runs_is_a_fault_of_the_machine(self):
        (self.q / "1.md").write_text("add a farewell\n")

        def refused():
            raise SystemExit("config.local.toml: not valid TOML")
        runner = watch.Runner(refused, None, cli.slugify)
        self.assertEqual(runner.need(self.q / "1.md"), 0.0)
        out = runner(self.q / "1.md")
        self.assertEqual((out.status, out.reason), (MACHINE, "config.local.toml: not valid TOML"))

    def test_a_forge_that_is_down_at_the_end_keeps_the_spec_until_its_pull_request_is_open(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        (self.root / "gh-down").touch()
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), watch.EXIT_MACHINE, self.out + self.err)
        self.assertIn("not logged in", self.record()["1-farewell.md"]["reason"])
        (self.root / "gh-down").unlink()
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)
        self.assertEqual((self.llm.calls, self.record()["1-farewell.md"]["result"]), ([], tsr.URL))

    def test_a_clone_that_fails_is_a_fault_of_the_machine(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        real = gitops.host_git
        with mock.patch.object(gitops, "host_git", lambda cwd, *a, **k: (128, b"", "No space left on device") if a[0] == "clone" else real(cwd, *a, **k)):
            self.assertEqual(self.queue("--repo", str(self.target)), watch.EXIT_MACHINE, self.out + self.err)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)

    def test_commits_that_are_not_pushed_are_a_fault_until_they_are(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        tf.write(self.target, "private.txt", "not yet\n")
        tc.sh(self.target, "add", "-A")
        tc.sh(self.target, "commit", "-q", "-m", "mine")
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), watch.EXIT_MACHINE, self.out + self.err)
        self.assertEqual(self.llm.calls, [])
        tc.sh(self.target, "push", "-q", "origin", "HEAD")
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)

    def test_a_bug_that_no_test_can_prove_is_partial_in_a_queue(self):
        (self.q / "1-spaces.md").write_text("---\nkind: bug\n---\ngreet keeps the spaces around a name\n")
        self.cfg["max_node_retries"] = 0
        self.turn = 1
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr", diagnose=tb.unread, implement=lambda ws, n: tb.NotProvable.fix_only(self, ws, n)), 2,
                         self.out + self.err)
        self.assertEqual(self.asked(), [])
        rec = self.record()["1-spaces.md"]
        self.assertEqual((rec["status"], rec["final"]), (watch.PARTIAL, True))
        self.assertIn("not proven by a test that failed before it", rec["reason"])

    def test_the_run_taken_up_for_its_pull_request_does_not_say_shipped_again(self):
        note, script = self.root / "notes", self.root / "note.sh"
        script.write_text(f"#!/bin/sh\necho $FACTORY_EVENT >> {note}\n")
        script.chmod(0o755)
        self.cfg["gates"] = {**self.cfg["gates"], "notify_cmd": [str(script)]}
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        (self.root / "gh-down").touch()
        self.queue("--repo", str(self.target), "--open-pr")
        (self.root / "gh-down").unlink()
        self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)
        self.assertEqual(note.read_text().split(), ["shipped"])

    def test_a_request_too_long_is_refused_before_anything_is_spent(self):
        (self.q / "1.md").write_text("add a farewell\n" + "x" * 30_000)
        self.assertEqual(self.queue("--repo", str(self.target)), 1, self.out + self.err)
        rec = self.record()["1.md"]
        self.assertEqual((rec["status"], rec["final"], rec["cost_usd"], self.llm.calls), (watch.FAILURE, True, 0.0, []))
        self.assertIn("the limit is 19800", rec["reason"])

    def test_the_pull_request_that_opens_later_is_told_once(self):
        sent: list[str] = []
        self.cfg["gates"] = {**self.cfg["gates"], "notify_webhook": "http://127.0.0.1:9/x"}
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        with mock.patch.object(webhook, "send_webhook", lambda url, event, payload, **kw: sent.append(event) or mock.Mock(ok=True)):
            (self.root / "gh-down").touch()
            self.queue("--repo", str(self.target), "--open-pr")
            sent.clear()
            (self.root / "gh-down").unlink()
            self.assertEqual(self.queue("--repo", str(self.target), "--open-pr"), 0, self.out + self.err)
        self.assertEqual(sent, ["shipped"])

    def test_a_clone_whose_state_could_not_be_written_does_not_keep_the_name(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        real = safefs.atomic_write

        def full(path, *a, **k):
            if Path(path).name == "state.json":
                raise OSError(28, "No space left on device")
            return real(path, *a, **k)
        for _ in range(3):
            with mock.patch.object(watch.safefs, "atomic_write", full):
                self.assertEqual(self.queue("--repo", str(self.target)), watch.EXIT_MACHINE, self.out + self.err)
        self.assertEqual(self.queue("--repo", str(self.target)), 0, self.out + self.err)

    def test_a_clone_that_was_cut_off_by_a_kill_is_made_again_and_nobody_elses_directory_is_removed(self):
        class Killed(BaseException):
            pass
        real = gitops.host_git

        def killed(cwd, *args, **kw):
            got = real(cwd, *args, **kw)
            if args[0] == "clone":
                raise Killed
            return got
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        theirs = Path(self.cfg["builds_dir"]) / "2-mine"
        theirs.mkdir(parents=True)
        (theirs / "work.txt").write_text("x\n")
        for _ in range(2):
            with mock.patch.object(gitops, "host_git", killed), mock.patch.object(change.safefs, "remove_tree", lambda p: None):
                with self.assertRaises(Killed):
                    self.queue("--repo", str(self.target))
        (self.q / "2-mine.md").write_text("add a farewell\n")
        self.turn = 0
        self.queue("--repo", str(self.target))
        self.assertEqual(self.record()["1-farewell.md"]["result"], "factory/1-farewell", self.out + self.err)
        self.assertTrue((theirs / "work.txt").exists())

    def test_a_delivery_that_was_refused_is_not_ok(self):
        (self.q / "1-farewell.md").write_text("add a farewell\n")
        tc.sh(self.target, "branch", "factory/1-farewell")
        self.assertEqual(self.queue("--repo", str(self.target)), 2, self.out + self.err)
        rec = self.record()["1-farewell.md"]
        self.assertEqual(rec["status"], watch.PARTIAL)
        self.assertIn("no branch was delivered: ", rec["reason"])

    def test_the_operator_is_still_notified_and_no_gate_waits_for_anybody(self):
        self.cfg["gates"] = {"plan_review": "pause", "notify_cmd": ["true"]}
        runner = watch.Runner(lambda: self.cfg, None, cli.slugify)
        self.assertEqual(runner.config()["gates"], {"notify_cmd": ["true"]})


if __name__ == "__main__":
    unittest.main()
