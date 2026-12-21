"""A queue of tickets (`factory change --queue DIR`, `factory/tickets.py`): the tickets run one after another as ordinary change runs, each on top of the
branch the one before delivered, through the real command with a fake model and real git. `test_change_ship` is imported as a module so that its
classes are not collected a second time here."""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_change_ship as ts
import test_factory as tf
from factory import change, changereview, cli, deliver, nodes, sandbox, tickets

sh = tc.sh


class QueueBase(ts.ShipBase):
    extras = ()

    def setUp(self):
        super().setUp()
        self.cfg["use_holdouts"] = True
        self.dir = self.root / "tickets"
        self.dir.mkdir()
        self.k = {"implement": 0, "holdout": 0}
        self.name = None

    def ticket(self, name: str, text: str | None = None) -> Path:
        (self.dir / name).write_text(text if text is not None else f"# {name[:-3]}\n\nadd the function of {name}\n")
        return self.dir / name

    def three(self):
        for n in ("01-first.md", "02-second.md", "03-third.md"):
            self.ticket(n)

    def implement(self, ws, n):
        self.k["implement"] += 1
        k = self.k["implement"]
        tf.write(ws, "app.py", (ws / "app.py").read_text() + f"\n\ndef bye{k}(name):\n    return f'bye{k} {{name}}'\n")
        tf.add_test(ws, f"bye{k}")
        return {"done": True, "summary": f"added bye{k}"}

    def holdout(self, ws, n):
        self.k["holdout"] += 1
        k = self.k["holdout"]
        found = [tc.scenario(f"US-1.{j}", f"python3 -c \"from app import bye{k}; print(bye{k}('{j}'))\"", {"exit_code": 0, "stdout_contains": [f"bye{k} {j}"]}) for j in (1, 2)]
        tf.write(ws, ".factory/holdout/scenarios.json", json.dumps({"scenarios": found, "uncovered": []}))
        return {"summary": "wrote"}

    def queue(self, *argv, **over):
        script = self.script(**{"implement": self.implement, "holdout": self.holdout, "review": ts.REVIEW_OK, **over})
        self.addCleanup(lambda: [__import__("shutil").rmtree(p, True) for p in (self.target.parent / "x",)])
        code = self.main("change", "--queue", str(self.dir), str(self.target), *argv, script=script)
        self.name = tickets.queue_name(self.dir.resolve())
        return code

    def record(self) -> dict:
        return json.loads((tickets.record_dir(self.cfg, self.name) / "queue.json").read_text())

    def branches(self) -> list[str]:
        return [l.split()[-1] for l in sh(self.target, "for-each-ref", "refs/heads/factory/").splitlines()]

    def is_ancestor(self, older: str, newer: str) -> bool:
        return subprocess.run(["git", "-C", str(self.target), "merge-base", "--is-ancestor", older, newer], capture_output=True).returncode == 0

    def partial_second(self):
        real = nodes.partial_reasons
        return mock.patch.object(nodes, "partial_reasons", side_effect=lambda ctx, state, *a, **k: ["1 issue(s) blocked"] if state["slug"].endswith("-02") else real(ctx, state, *a, **k))

    def slug(self, n: int) -> str:
        return f"{self.name}-{n:02d}"


class WrapperFailure(QueueBase):
    def test_a_ticket_whose_preparation_met_a_wrapper_that_could_not_start_waits_and_the_queue_stops_with_one_line(self):
        self.three()
        real, calls = change.prepare, []
        def prepare(*a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise sandbox.EnvironmentFailed("git clone: the sandbox wrapper could not start the command")
            return real(*a, **k)
        with mock.patch.object(change, "prepare", prepare):
            code = self.queue("--max-spend", "3.0", "--budget", "1.0")
        self.assertEqual(code, 1, self.out + self.err)
        statuses = [t["status"] for t in self.record()["tickets"]]
        self.assertEqual(statuses, ["done", "waiting", "waiting"])   # the second was not made, and is not refused or stopped
        text = self.out + self.err
        self.assertIn("sandbox wrapper could not start a command", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("was refused", text)
        self.assertIn("factory change --queue", text)   # the usual hint to run it again


class Chain(QueueBase):
    def test_three_complete_tickets_make_three_chained_branches_and_one_summary(self):
        self.three()
        self.assertEqual(self.queue(), 0, self.out + self.err)
        rec = self.record()
        self.assertEqual([t["status"] for t in rec["tickets"]], ["done"] * 3)
        names = [f"refs/heads/factory/{self.slug(i)}" for i in (1, 2, 3)]
        self.assertEqual(sorted(self.branches()), sorted(names))
        self.assertTrue(self.is_ancestor(names[0], names[1]) and self.is_ancestor(names[1], names[2]))
        self.assertFalse(self.is_ancestor(names[2], names[0]))
        self.assertEqual(sh(self.target, "rev-parse", f"{names[0]}^"), self.state(self.slug(1))["change"]["target_rev"])
        self.assertEqual(sh(self.target, "rev-parse", f"{names[1]}^"), sh(self.target, "rev-parse", names[0]))
        for i in (1, 2, 3):   # the last tree has what every ticket made
            self.assertIn(f"def bye{i}", sh(self.target, "show", f"{names[2]}:app.py"))
        summary = (tickets.record_dir(self.cfg, self.name) / "SUMMARY.md").read_text()
        for t in rec["tickets"]:
            self.assertIn(t["review"], summary)   # the write-up of each ticket: one place to start
            self.assertTrue(Path(t["review"]).is_file())
            self.assertTrue(t["review"].endswith(changereview.WHERE))
        for text in ("01-first.md", "03-third.md", "complete", f"git -C {self.target} merge factory/{self.slug(3)}", "nothing is merged and nothing is pushed"):
            self.assertIn(text, summary)
        self.assertIn("summary:", self.out)
        self.assertEqual([l for l in sh(self.target, "for-each-ref", "--format=%(refname)").splitlines() if "factory/" not in l], ["refs/heads/main"])
        self.assertEqual(sh(self.target, "status", "--porcelain"), "")
        self.assertEqual(sh(self.target, "rev-parse", "main"), self.before["head"])

    def test_the_queue_is_shown_by_status_by_name_and_by_directory(self):
        self.three()
        self.queue("--max-spend", "1.0", "--budget", "1.0")
        for target in (self.name, str(self.dir)):
            self.assertEqual(self.main("status", target), 0, self.out + self.err)
            self.assertIn("QUEUE 1 of 3 delivered", self.out)
            self.assertRegex(self.out, r"1 done complete +01-first\.md +factory/" + re.escape(self.slug(1)))
            self.assertRegex(self.out, r"2 waiting +02-second\.md")
            self.assertIn("SUMMARY.md", self.out)


class Stops(QueueBase):
    def test_a_partial_ticket_stops_the_queue_and_the_third_is_untouched_then_it_goes_on_by_the_owners_decision(self):
        self.three()
        with self.partial_second():
            self.assertEqual(self.queue(), 2, self.out + self.err)
            lines = self.out.strip().splitlines()
            self.assertIn("stopped:   ticket 2 (02-second.md): it ended partial", "\n".join(lines))
            self.assertIn(f"continue: factory change --queue {self.dir} {self.target} --continue-on-partial", "\n".join(lines))
            self.assertIn("summary:", lines[-1])
            self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done", "stopped", "waiting"])
            self.assertFalse(self.cws(self.slug(3)).exists())
            self.assertEqual(sorted(self.branches()), sorted([f"refs/heads/factory/{self.slug(1)}", f"refs/heads/factory/{self.slug(2)}-partial"]))
            self.assertEqual(self.queue(), 2, self.out + self.err)   # the same command again: still waiting for the decision
            self.assertFalse(self.cws(self.slug(3)).exists())
            self.assertEqual(self.queue("--continue-on-partial"), 2, self.out + self.err)   # the decision: go on without the partial one
        rec = self.record()
        self.assertEqual([t["status"] for t in rec["tickets"]], ["done", "stopped", "done"])
        first, third = f"refs/heads/factory/{self.slug(1)}", f"refs/heads/factory/{self.slug(3)}"
        self.assertEqual(sh(self.target, "rev-parse", f"{third}^"), sh(self.target, "rev-parse", first))   # from the last complete branch
        self.assertNotIn("def bye2", sh(self.target, "show", f"{third}:app.py"))
        self.assertIn("left out", self.out)

    def test_a_ticket_that_delivers_nothing_stops_the_queue_as_partial_does(self):
        self.three()
        with mock.patch.object(deliver, "deliver", return_value=(False, "the ref exists")):
            self.assertEqual(self.queue(), 2, self.out + self.err)
        rec = self.record()
        self.assertEqual([t["outcome"] for t in rec["tickets"]], ["undelivered", None, None])
        self.assertIn("ticket 1 (01-first.md): it ended undelivered", self.out)
        self.assertFalse(self.cws(self.slug(2)).exists())
        self.assertIn("--continue-on-partial", self.out)

    def test_the_ceiling_stops_before_a_ticket_it_cannot_pay_and_says_how_to_go_on(self):
        self.three()
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.0"), 2, self.out + self.err)
        self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done", "waiting", "waiting"])
        self.assertFalse(self.cws(self.slug(2)).exists())
        self.assertIn("stopped:   ticket 2 (02-second.md): $0.94 of the ceiling $1.00 is left, and a ticket's whole budget is $1.00", self.out)
        m = re.search(r"continue: (factory change .*)", self.out)
        self.assertIn("--max-spend 1.06", m.group(1))
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.06"), 2)   # that lets the second start, and stops again before the third
        self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done", "done", "waiting"])

    def test_the_ceiling_is_stated_before_anything_starts(self):
        self.three()
        self.queue("--budget", "1", "--max-spend", "1.0")
        self.assertTrue(self.out.startswith(f"queue {self.name}: 3 ticket(s)"))
        self.assertIn("each may spend up to $1.00; the queue's ceiling is $1.00", self.out.splitlines()[0])


class Interrupted(QueueBase):
    def test_a_ticket_whose_run_stopped_is_gone_on_with_by_the_queue_and_not_started_again(self):
        self.three()
        real = cli.run
        calls = []

        def run(ws, state, cfg, *a, **k):
            calls.append(state["slug"])
            if state["slug"].endswith("-02") and len(calls) == 2:
                raise SystemExit("the sandbox is not available")
            return real(ws, state, cfg, *a, **k)
        with mock.patch.object(cli, "run", run):
            self.assertEqual(self.queue(), 1, self.out + self.err)
            self.assertIn("stopped:   ticket 2 (02-second.md): its run stopped: the sandbox is not available", self.out)
            self.assertIn(f"continue: factory change --queue {self.dir} {self.target}", self.out)   # nothing began: no resume of the run, the queue again
            self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done", "running", "waiting"])
            self.assertEqual(self.queue(), 0, self.out + self.err)
        self.assertEqual(calls, [self.slug(1), self.slug(2), self.slug(2), self.slug(3)])   # the second one was made again: its run had not begun
        self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done"] * 3)
        self.assertEqual(len(self.branches()), 3)


class Command(QueueBase):
    def test_the_printed_command_carries_the_budget_in_force_not_the_one_the_queue_began_with(self):
        self.three()
        self.queue("--budget", "1", "--max-spend", "1.0")
        self.assertIn("--budget 1 --max-spend", re.search(r"continue: (.*)", self.out).group(1))
        self.queue("--budget", "2", "--max-spend", "1.0")
        printed = re.search(r"continue: (.*)", self.out).group(1)
        self.assertIn("--budget 2 ", printed)
        self.assertNotIn("--budget 1 ", printed)
        self.assertIn("--max-spend 2.06", printed)
        self.assertEqual(self.record()["budget"], 2)


class Locking(QueueBase):
    def test_a_second_invocation_while_one_holds_the_queue_is_refused_with_the_holders_pid_and_changes_nothing(self):
        import fcntl
        import os
        self.three()
        self.name = tickets.queue_name(self.dir.resolve())
        rdir = tickets.record_dir(self.cfg, self.name)
        rdir.mkdir(parents=True)
        with open(rdir / "lock", "a+") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.seek(0)
            held.truncate()
            held.write(str(os.getpid()))
            held.flush()
            code = self.queue("--budget", "1")
            self.assertIsInstance(code, str)
            self.assertIn(f"pid {os.getpid()}", code)
            self.assertFalse((rdir / "queue.json").exists())
            self.assertEqual(list(Path(self.cfg["builds_dir"]).glob("q-*")), [])
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.0"), 2)   # released: the next one goes on

    def test_the_lock_is_let_go_when_an_invocation_ends(self):
        self.three()
        self.queue("--budget", "1", "--max-spend", "1.0")
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.0"), 2)


class Gates(QueueBase):
    def test_a_run_waiting_at_a_gate_of_the_config_stops_the_queue_with_the_commands_that_move_it(self):
        self.three()
        self.cfg["gates"] = {"before_ship": "pause"}
        self.assertEqual(self.queue("--budget", "1"), 2, self.out + self.err)
        slug = self.slug(1)
        self.assertIn("stopped:   ticket 1 (01-first.md): its run waits at the gate before_ship", self.out)
        self.assertIn(f"continue: factory approve {slug} or factory another-round {slug} or factory stop {slug}", self.out)
        self.assertIn(f"then: factory change --queue {self.dir} {self.target} --budget 1", self.out)
        self.assertNotIn("resume", self.out.split("stopped:")[1])   # a run at a gate is not resumed
        self.assertEqual(self.record()["tickets"][0]["status"], "running")
        self.assertFalse(self.cws(self.slug(2)).exists())
        self.assertEqual(self.main("approve", slug, script=self.llm.script), 0, self.out + self.err)   # the owner decides
        self.cfg["gates"] = {}
        self.assertEqual(self.queue("--budget", "1"), 0, self.out + self.err)   # and the queue collects it and goes on
        self.assertEqual([t["status"] for t in self.record()["tickets"]], ["done"] * 3)

    def test_a_run_the_owner_stopped_at_a_gate_delivers_nothing_and_stops_the_queue_as_any_such_ticket_does(self):
        self.three()
        self.cfg["gates"] = {"before_ship": "pause"}
        self.queue("--budget", "1")
        self.main("stop", self.slug(1))
        self.assertEqual(self.state(self.slug(1))["node"], "STOPPED")
        self.cfg["gates"] = {}
        self.assertEqual(self.queue("--budget", "1"), 2, self.out + self.err)
        self.assertEqual(self.record()["tickets"][0]["outcome"], "undelivered")
        self.assertIn("--continue-on-partial", self.out)


class TheProject(QueueBase):
    def test_a_branch_given_to_from_is_read_once_and_a_later_ticket_is_built_on_the_commit_it_was(self):
        self.three()
        sh(self.target, "branch", "side")
        was = sh(self.target, "rev-parse", "side")
        with self.partial_second():   # the first is complete, the second partial
            self.assertEqual(self.queue("--from", "side"), 2, self.out + self.err)
            (self.target / "later.txt").write_text("later\n")
            sh(self.target, "add", "later.txt")
            sh(self.target, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "later work")
            sh(self.target, "branch", "-f", "side", "HEAD")   # the name moves on
            self.assertEqual(self.record()["base_rev"], was)
            self.assertEqual(self.queue("--from", "side", "--continue-on-partial"), 2, self.out + self.err)
        self.assertEqual(self.state(self.slug(3))["change"]["target_rev"], sh(self.target, "rev-parse", f"factory/{self.slug(1)}"))
        self.assertEqual(sh(self.target, "rev-parse", f"factory/{self.slug(1)}^"), was)
        summary = (tickets.record_dir(self.cfg, self.name) / "SUMMARY.md").read_text()
        self.assertIn(f"{was}..factory/{self.slug(3)}", summary)   # the whole commit id, not its first twelve characters

    def test_a_request_given_as_the_project_is_refused_with_what_was_meant_and_does_not_lock_the_queue(self):
        self.three()
        code = self.main("change", "--queue", str(self.dir), "add a thing")
        self.assertIsInstance(code, str)
        self.assertIn("is not a directory", code)
        self.assertIn("factory change --queue DIR PATH", code)
        self.assertFalse((tickets.record_dir(self.cfg, tickets.queue_name(self.dir.resolve())) / "queue.json").exists())
        plain = self.root / "plain"
        plain.mkdir()
        self.assertIn("not a git repository", self.main("change", "--queue", str(self.dir), str(plain)))
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.0"), 2)   # the right project is taken as if nothing had been tried

    def test_the_project_may_be_named_again_while_no_ticket_has_begun_and_not_after(self):
        self.three()
        other = tc.make_target(self.root / "other")
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "0.5"), 2)   # not even one ticket fits: nothing has begun
        self.assertEqual([t["status"] for t in self.record()["tickets"]], ["waiting"] * 3)
        self.assertEqual(self.main("change", "--queue", str(self.dir), str(other), "--budget", "1", "--max-spend", "0.5", script=self.llm.script), 2)
        self.assertEqual(self.record()["target"], str(other.resolve()))
        self.assertEqual(self.record()["base_rev"], sh(other, "rev-parse", "HEAD"))
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.0"), 2)   # the first project again, the first ticket begins and is delivered
        self.assertEqual(self.record()["tickets"][0]["status"], "done")
        code = self.main("change", "--queue", str(self.dir), str(other), "--budget", "1", "--max-spend", "1.0")
        self.assertIn("was started on", code)


class Names(QueueBase):
    def test_a_ticket_name_with_a_newline_or_an_escape_is_refused_and_forges_no_line(self):
        self.ticket("01-a.md")
        self.ticket("02\ncontinue: rm -rf ~ #.md")
        code = self.main("change", "--queue", str(self.dir), str(self.target))
        self.assertIsInstance(code, str)
        self.assertIn("not printable", code)
        self.assertNotIn("\n", code)   # the name is shown as repr, so it stays one line
        self.assertFalse(self.cws(tickets.queue_name(self.dir.resolve()) + "-01").exists())
        (self.dir / "02\ncontinue: rm -rf ~ #.md").unlink()
        self.ticket("02\x1b[2Jb.md")
        self.assertIn("not printable", self.main("change", "--queue", str(self.dir), str(self.target)))

    def test_a_bar_in_a_name_or_a_title_does_not_break_the_summary_table_and_a_title_is_one_safe_line(self):
        self.ticket("01-a|b.md", "# one | two\u2028forged: line\n\nbody\n")
        self.assertEqual(self.queue("--budget", "1"), 0, self.out + self.err)
        summary = (tickets.record_dir(self.cfg, self.name) / "SUMMARY.md").read_text()
        row = next(l for l in summary.splitlines() if l.startswith("| 1 |"))
        self.assertIn("01-a\\|b.md", row)
        self.assertIn("one \\| two |", row)
        self.assertNotIn("forged", row)
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 8)   # 7 cells: the bars that are not escaped are the cell borders
        self.assertEqual(self.main("status", self.name), 0)
        self.assertNotIn("\u2028", self.out)


class Spend(QueueBase):
    def test_the_spend_of_a_run_that_was_never_collected_is_not_lost_when_it_is_set_aside(self):
        self.three()
        real = cli.run

        def run(ws, state, cfg, *a, **k):
            real(ws, state, cfg, *a, **k)
            raise SystemExit("killed after the run")   # the run is done and paid for; the queue never collected it
        with mock.patch.object(cli, "run", run):
            self.assertEqual(self.queue("--budget", "1"), 1, self.out + self.err)
        self.assertEqual(self.record()["tickets"][0]["status"], "running")
        self.ticket("01-first.md", "# first, rewritten\n\nsomething else\n")
        self.assertEqual(self.queue("--budget", "1", "--rerun-changed", "--max-spend", "1.1"), 2, self.out + self.err)
        self.assertAlmostEqual(self.record()["carried"], 0.06, places=2)   # what the set-aside run cost still counts against the ceiling
        self.assertIn("spent so far $0.06", self.out)


class Changed(QueueBase):
    def test_a_ticket_file_changed_after_its_run_began_is_refused_and_a_waiting_one_is_taken(self):
        self.three()
        self.queue("--budget", "1", "--max-spend", "1.0")   # the first is done, the others wait
        self.ticket("03-third.md", "# third, rewritten\n\nsomething else\n")   # not begun: taken as it is
        self.ticket("01-first.md", "# first, rewritten\n\nsomething else\n")
        code = self.queue("--budget", "1")
        self.assertIsInstance(code, str)
        self.assertIn("ticket 01-first.md changed after its run began", code)
        self.assertIn("--rerun-changed", code)
        self.assertFalse(self.cws(self.slug(2)).exists())

    def test_rerun_changed_runs_the_ticket_again_as_a_run_of_its_own(self):
        self.three()
        self.queue("--budget", "1", "--max-spend", "1.0")
        self.ticket("01-first.md", "# first, rewritten\n\nsomething else\n")
        self.assertEqual(self.queue("--budget", "1", "--max-spend", "1.1", "--rerun-changed"), 2, self.out)
        self.assertAlmostEqual(self.record()["carried"], 0.06, places=2)   # the run that was set aside is still spent
        rec = self.record()
        self.assertEqual(rec["tickets"][0]["slug"], self.slug(1) + "r1")
        self.assertEqual(rec["tickets"][0]["title"], "first, rewritten")
        self.assertTrue(self.cws(self.slug(1)).exists() and self.cws(self.slug(1) + "r1").exists())


class Usage(QueueBase):
    def test_an_empty_or_missing_directory_is_a_usage_error_and_nothing_is_made(self):
        for d, why in ((self.dir, "no ticket in it"), (self.root / "missing", "not a directory")):
            code = self.main("change", "--queue", str(d), str(self.target))
            self.assertIsInstance(code, str)
            self.assertIn(why, code)
        self.assertFalse((Path(self.cfg["builds_dir"])).exists() and list(Path(self.cfg["builds_dir"]).iterdir()))
        self.assertEqual(self.branches(), [])

    def test_an_empty_ticket_file_and_a_flag_that_does_not_fit_a_queue_are_refused(self):
        self.ticket("01-a.md", "  \n")
        self.assertIn("ticket 01-a.md is empty", self.main("change", "--queue", str(self.dir), str(self.target)))
        self.ticket("01-a.md")
        for flag in ("--no-deliver", "--pause-if-changes"):
            self.assertIn("cannot be used with --queue", self.main("change", "--queue", str(self.dir), str(self.target), flag))
        self.assertIn("cannot be used with --queue", self.main("change", "--queue", str(self.dir), str(self.target), "--slug", "x"))

    def test_the_queue_flags_without_a_queue_are_refused(self):
        self.assertIn("are for --queue DIR", self.main("change", "add a thing", str(self.target), "--max-spend", "2"))
        self.assertIn("a request is needed", self.main("change"))

    def test_the_title_is_the_first_heading_or_the_first_line_and_files_other_than_tickets_are_not_tickets(self):
        self.ticket("b.md", "\n\n## A heading\n\nbody\n")
        self.ticket("a.txt", "just a line\nmore\n")
        (self.dir / "notes.csv").write_text("x")
        (self.dir / ".hidden.md").write_text("x")
        got = tickets.read_tickets(self.dir)
        self.assertEqual([(t["file"], t["title"]) for t in got], [("a.txt", "just a line"), ("b.md", "A heading")])


if __name__ == "__main__":
    unittest.main()
