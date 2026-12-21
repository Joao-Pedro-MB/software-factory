"""`factory bench run --changes`: ticket cases (`factory/benchchange.py`). A whole case is driven with the suite's scripted fake sessions and real git: the starting
repository is made from a plain tree, the tickets run as a `change --queue`, the owner's checkers grade the last delivered branch, and the rows, the resume and the
report are the ideas' own. No real model and no real bench is run.

`test_change_queue` is imported as a module so that its classes are not collected a second time here."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_change_queue as tq
import test_change_ship as ts
import test_factory as tf
from factory import bench, benchchange, benchreport, cli, nodes, sandbox
from factory.graph import MachineStopped

sh = tc.sh
ROOT = Path(__file__).resolve().parent.parent
MARK = "CHECKER-MARK-7f3a"


def checker(mode: str = "ok", marker: str = MARK) -> str:
    """A checker for the case below: `greet` must keep working (`keep`), and ticket k adds `bye<k>` (`new`: both, 2 checks). `mode` is how it misbehaves once `bye1` is in
    the tree (so that it passes validation on the starting repository): `ok`, `crash` (no output), `garbage` (a JSON line of the wrong shape), `hang` (sleeps past the timeout),
    `already` (always says every new check passes)."""
    return textwrap.dedent(f'''
        # {marker}
        import json, os, subprocess, sys, time
        root = sys.argv[1]
        src = open(os.path.join(root, "app.py")).read()
        def ok(code):
            return subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True).returncode == 0
        print("{marker} output of the checker", flush=True)
        mode = {mode!r}
        if mode == "already":
            print(json.dumps({{"keep": [1, 1], "new": [2, 2]}})); sys.exit(0)
        if "def bye1" in src and mode == "crash":
            raise SystemExit("boom")
        if "def bye1" in src and mode == "garbage":
            print(json.dumps({{"keep": "all", "new": [3, 2]}})); sys.exit(0)
        if "def bye1" in src and mode == "hang":
            time.sleep(60)
        keep = [ok("from app import greet; assert greet('a') == 'hello a'")]
        new = [ok("from app import bye1; assert bye1('a') == 'bye1 a'"), ok("from app import bye2; assert bye2('a') == 'bye2 a'")]
        print(json.dumps({{"keep": [sum(keep), len(keep)], "new": [sum(new), len(new)]}}))
        sys.exit(0 if all(keep + new) else 1)
        ''')


class CaseBase(tq.QueueBase):
    """A ticket case in a bench directory of its own, a sweep driven with the fake model, and the ways a test looks at what it left."""

    def setUp(self):
        super().setUp()
        self.bench = self.root / "bench"
        self.cfg.update(bench_dir=str(self.bench), bench_max_spend_usd=50.0, use_holdouts=True)
        self.addCleanup(shutil.rmtree, sandbox.export_root(self.cfg, Path(self.cfg["builds_dir"]) / "x"), True)
        self.lines: list[str] = []
        self.case("cs")

    def case(self, name: str, mode: str = "ok", meta: str = 'budget_usd = 1.0\n', files: dict[str, str] | None = None, ticket_names=("01-first.md", "02-second.md")) -> Path:
        d = self.bench / "changes" / name
        shutil.rmtree(d, ignore_errors=True)
        for rel, text in {"app.py": tc.APP, "tests/test_app.py": tc.APP_TEST, **(files or {})}.items():
            (d / "repo" / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / "repo" / rel).write_text(text)
        (d / "tickets").mkdir(parents=True)
        for t in ticket_names:
            (d / "tickets" / t).write_text(f"# {t[:-3]}\n\nadd the function of {t}\n")
        (d / "checkers").mkdir()
        (d / "checkers" / "check_all.py").write_text(checker(mode))
        (d / "bench.toml").write_text(meta)
        return d

    def ticket(self) -> int:
        """Which ticket of its queue the session is for: the surveys so far, in a queue of two tickets (a resumed ticket has had no survey since: it is the second)."""
        return (self.llm.calls.count("survey") - 1) % 2 + 1

    def implement(self, ws, n):   # ticket k of the queue adds `bye<k>`
        k = self.ticket()
        tf.write(ws, "app.py", (ws / "app.py").read_text() + f"\n\ndef bye{k}(name):\n    return f'bye{k} {{name}}'\n")
        tf.add_test(ws, f"bye{k}")
        return {"done": True, "summary": f"added bye{k}"}

    def holdout(self, ws, n):
        k = self.ticket()
        found = [tc.scenario(f"US-1.{j}", f"python3 -c \"from app import bye{k}; print(bye{k}('{j}'))\"", {"exit_code": 0, "stdout_contains": [f"bye{k} {j}"]}) for j in (1, 2)]
        tf.write(ws, ".factory/holdout/scenarios.json", json.dumps({"scenarios": found, "uncovered": []}))
        return {"summary": "wrote"}

    def runs(self, **over):
        self.llm = tf.FakeLLM(self.script(**{"implement": self.implement, "holdout": self.holdout, "review": ts.REVIEW_OK, **over}))
        return self.llm

    def patched(self):
        stack = contextlib.ExitStack()
        for p in (mock.patch.object(bench, "refuse_unsafe"), mock.patch.object(cli, "claude_runner", self.llm), mock.patch.object(cli, "check_sandbox")):
            stack.enter_context(p)
        return stack

    def sweep(self, names=("cs",), trials=1, max_spend=None, runner=None, **over):
        self.runs(**over)
        with self.patched():
            return bench.run_sweep(self.cfg, None, trials, None, max_spend, runner or cli.run, out=self.lines.append, changes=list(names))

    def resume(self, sweep: str, runner=None, **over):
        self.runs(**over)
        with self.patched():
            return bench.resume_sweep(self.cfg, sweep, runner or cli.run, out=self.lines.append)

    def sweep_dir(self, sweep: str) -> Path:
        return Path(self.cfg["builds_dir"]) / "bench" / sweep

    def rows_on_disk(self, sweep: str) -> list[dict]:
        return [json.loads(x) for x in (self.sweep_dir(sweep) / bench.RESULTS).read_text().splitlines()]

    def manifest(self, sweep: str) -> dict:
        return json.loads((self.sweep_dir(sweep) / bench.MANIFEST).read_text())

    def partial_ticket(self, n: int):
        real = nodes.partial_reasons
        return mock.patch.object(nodes, "partial_reasons", side_effect=lambda ctx, state, *a, **k: ["1 issue(s) blocked"] if state["slug"].endswith(f"-0{n}") else real(ctx, state, *a, **k))

    def report(self, sweep: str, *extra: str) -> str:
        out = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["bench", "report", sweep, *extra]), 0)
        return out.getvalue()


class Complete(CaseBase):
    def test_a_complete_case_is_delivered_graded_and_recorded(self):
        sweep, rows = self.sweep()
        (row,) = rows
        self.assertEqual((row["idea"], row["variant"], row["trial"], row["kind"]), ("cs", "base", 1, "change"))
        self.assertEqual((row["outcome"], row["tickets"], row["graded_from"]), ("complete", ["complete", "complete"], "branch"))
        self.assertEqual((row["keep"], row["new"], row["checker_errors"], row["owner_moved"], row["success"]), ([1, 1], [2, 2], [], False, True))
        self.assertEqual((row["passed"], row["total"], row["pass_fraction"], row["failing"]), (3, 3, 1.0, []))
        self.assertGreater(row["cost_usd"], 0)
        self.assertEqual(set(row), set(bench.ROW_KEYS) | set(benchchange.ROW_KEYS))
        self.assertEqual(set(row["fidelity"]), set(benchchange.FIDELITY_KEYS))
        self.assertEqual(rows, self.rows_on_disk(sweep))
        self.assertEqual(rows, list(bench.read_rows(self.sweep_dir(sweep), bench.read_manifest(self.sweep_dir(sweep), sweep), repair=False).values()))   # the readers accept it
        m = self.manifest(sweep)
        self.assertEqual((m["kind"], m["ideas"], {i["status"] for i in m["items"]}), ("change", ["cs"], {"done"}))
        self.assertIn("spend ceiling: 2 tickets in 1 cases x 1 trials x their budgets = $2.00 (limit $50.00)", self.lines[0])
        self.assertIn("cs t1: complete complete: complete, keep 1/1, new 2/2", self.lines[-2])
        self.assertIn("1/1 trials passed every check", self.lines[-1])

    def test_the_trial_runs_on_a_fresh_repository_made_from_the_plain_tree_and_the_owners_branch_does_not_move(self):
        sweep, (row,) = self.sweep()
        tdir = self.sweep_dir(sweep) / row["slug"]
        repo = tdir / "repo"
        self.assertEqual(sh(repo, "rev-list", "--count", "main"), "1")
        base = json.loads((tdir / "base.json").read_text())["sha"]
        self.assertEqual(sh(repo, "rev-parse", "main"), base)
        self.assertEqual(sh(repo, "symbolic-ref", "HEAD"), "refs/heads/main")
        self.assertEqual(sh(repo, "status", "--porcelain"), "")
        branches = sh(repo, "for-each-ref", "--format=%(refname)", "refs/heads/").splitlines()
        self.assertEqual(len([b for b in branches if b.startswith("refs/heads/factory/")]), 2)   # the chain, one branch per ticket
        self.assertEqual([b for b in branches if not b.startswith("refs/heads/factory/")], ["refs/heads/main"])
        self.assertEqual(sorted(p.name for p in (tdir / "tickets").iterdir()), ["01-first.md", "02-second.md"])
        self.assertEqual(sh(repo, "ls-tree", "-r", "--name-only", base).splitlines(), ["app.py", "tests/test_app.py"])   # the tree of the case and nothing of a checker
        self.assertNotIn("checkers", sh(repo, "ls-tree", "-r", "--name-only", "--full-tree", "HEAD"))

    def test_two_trials_are_two_repositories_with_queues_of_their_own(self):
        sweep, rows = self.sweep(trials=2)
        self.assertEqual([r["trial"] for r in rows], [1, 2])
        self.assertTrue(all(r["success"] for r in rows))
        names = {p.name for p in (Path(self.cfg["builds_dir"]) / "queues").iterdir()}
        self.assertEqual(len(names), 2)
        self.assertEqual(self.manifest(sweep)["ceiling_usd"], 4.0)

    def test_the_budget_of_a_ticket_is_the_cases_else_the_configurations_and_the_ceiling_counts_tickets_x_trials_x_budget(self):
        self.case("cs", meta="")
        self.cfg["change_budget_usd"] = 3.0
        with self.assertRaises(bench.BenchError) as e:
            self.sweep(trials=2, max_spend=11.99)
        self.assertIn("$12.00", str(e.exception))
        self.assertIn("2 tickets in 1 cases x 2 trials x their budgets = $12.00", self.lines[0])
        self.assertEqual(self.llm.calls, [])
        self.assertFalse((Path(self.cfg["builds_dir"]) / "bench").exists())
        self.case("cs", meta="budget_usd = 0.5\n")
        self.lines.clear()
        self.sweep(trials=2, max_spend=2.0)   # exactly the ceiling is allowed
        self.assertIn("= $2.00", self.lines[0])


class Partial(CaseBase):
    def test_a_ticket_that_ends_partial_stops_the_queue_and_the_row_grades_the_partial_branch(self):
        with self.partial_ticket(1):
            sweep, (row,) = self.sweep()
        self.assertEqual((row["outcome"], row["tickets"], row["graded_from"]), ("partial", ["partial", "not_run"], "branch"))
        self.assertEqual((row["keep"], row["new"], row["success"]), ([1, 1], [1, 2], False))   # bye1 is there, bye2 was never asked for
        self.assertEqual(self.manifest(sweep)["items"][0]["outcome"], "partial")
        self.assertIn("0/1 trials passed every check", self.lines[-1])

    def test_a_second_ticket_that_is_partial_after_a_complete_first_one(self):
        with self.partial_ticket(2):
            _, (row,) = self.sweep()
        self.assertEqual((row["outcome"], row["tickets"], row["new"]), ("partial", ["complete", "partial"], [2, 2]))
        self.assertFalse(row["success"])   # everything passes but the case was not delivered complete

    def test_nothing_delivered_is_not_graded(self):
        def implement(ws, n):   # notes only: the branch has nothing to deliver
            tf.write(ws, "docs/review-9.md", "notes only\n")
            return {"done": True, "summary": "notes"}
        _, (row,) = self.sweep(implement=implement)
        self.assertEqual((row["graded_from"], row["keep"], row["new"], row["passed"], row["total"], row["success"]), ("none", None, None, 0, 0, False))
        self.assertNotEqual(row["outcome"], "complete")
        self.assertEqual(row["checker_errors"], [])

    def test_a_run_that_fails_is_a_failed_trial_with_a_row(self):
        def boom(ws, n):
            raise RuntimeError("down")
        _, (row,) = self.sweep(implement=boom)
        self.assertEqual((row["outcome"], row["tickets"][0], row["success"]), ("failed", "failed", False))
        self.assertEqual(row["graded_from"], "none")


class Checkers(CaseBase):
    def test_a_checker_that_crashes_prints_garbage_or_hangs_is_said_in_the_row_and_the_sweep_goes_on(self):
        for mode, word in (("crash", "no_result"), ("garbage", "bad_result"), ("hang", "timeout")):
            with self.subTest(mode=mode):
                self.case("cs", mode=mode, meta='budget_usd = 1.0\nchecker_timeout_s = 2\n')
                sweep, (row,) = self.sweep()
                self.assertEqual(row["checker_errors"], [f"check_all.py: {word}"])
                self.assertEqual((row["outcome"], row["success"], row["keep"], row["new"], row["graded_from"]), ("complete", False, None, None, "branch"))
                self.assertIn("CHECKER ERROR", self.lines[-2])
                text = self.report(sweep)
                self.assertIn(benchreport.md_cell(f"check_all.py: {word}"), text)
                self.assertIn("| 1/1 (100%", text)   # the delivery counts: the factory delivered it complete, and a checker that hangs or breaks on it is its fault
                self.assertIn("| 0/1 |", text)   # but not every check passed
                self.assertNotIn("ungraded)", text)
                rep = benchchange.build_report(sweep, self.manifest(sweep), {row["slug"]: row}, [])
                self.assertEqual((rep["groups"][0]["finished"], rep["groups"][0]["keep"], rep["groups"][0]["new"]), (1, None, None))   # only the means leave
                shutil.rmtree(Path(self.cfg["builds_dir"]) / "queues", ignore_errors=True)

    def test_nothing_of_a_checker_reaches_a_row_a_workspace_or_a_prompt(self):
        sweep, rows = self.sweep()
        blob = b""
        for p in self.root.rglob("*"):
            if p.is_file() and not p.is_symlink() and self.bench not in p.parents and ".git/objects" not in str(p):
                blob += p.read_bytes()
        self.assertNotIn(MARK.encode(), blob)
        self.assertEqual([x for x in self.llm.prompts if MARK in x[1]], [])
        self.assertNotIn(MARK, json.dumps(rows))
        self.assertNotIn("checkers", " ".join(sh(Path(self.cfg["builds_dir"]) / "bench" / sweep / rows[0]["slug"] / "repo", "ls-tree", "-r", "--name-only", "main").splitlines()))

    def test_a_checker_runs_isolated_in_an_empty_scratch_checkout_of_the_branch(self):
        src = textwrap.dedent('''
            import json, os, sys
            root = sys.argv[1]
            ok = [sys.flags.isolated == 1, os.listdir(root) == ["app.py"], not os.path.exists(os.path.join(root, ".git")),
                  os.path.realpath(os.getcwd()) != os.path.realpath(root), "SECRET_ENV" not in os.environ, os.environ["HOME"] != os.path.expanduser("~root")]
            print(json.dumps({"keep": [sum(ok), len(ok)], "new": [0, 1]}))
            ''')
        archive = io.BytesIO()
        import tarfile
        with tarfile.open(fileobj=archive, mode="w") as tar:
            data = b"x = 1\n"
            info = tarfile.TarInfo("app.py")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"SECRET_ENV": "1"}):
            self.assertEqual(benchchange.run_checker("probe.py", src.encode(), archive.getvalue(), Path(tmp), 30), {"keep": [6, 6], "new": [0, 1]})
            self.assertEqual([p.name for p in Path(tmp).glob("c-*/checkout/*")], ["app.py"])

    def test_with_the_sandbox_on_a_checker_runs_under_the_command_policy_and_its_source_is_on_its_stdin(self):
        archive = io.BytesIO()
        import tarfile
        with tarfile.open(fileobj=archive, mode="w") as tar:
            info = tarfile.TarInfo("app.py")
            info.size = 0
            tar.addfile(info, io.BytesIO(b""))
        cfg = {"bench_dir": str(self.bench), "holdout_dir": str(self.root / "holdouts"), "sandbox": {"mode": "bwrap", "state_dir": str(self.root / "state")}}
        seen = {}

        def wrap(cmd, *, cwd, policy, **kw):
            seen.update(cmd=cmd, cwd=cwd, policy=policy)
            return cmd
        src = b'import json; print(json.dumps({"keep": [1, 1], "new": [0, 1]}))\n'
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sandbox, "wrap", wrap):
            got = benchchange.run_checker("probe.py", src, archive.getvalue(), Path(tmp), 30, cfg)
            self.assertEqual(got, {"keep": [1, 1], "new": [0, 1]})   # the source came in on stdin: no file of it was written
            self.assertEqual([p.name for p in Path(tmp).glob("c-*/*") if p.is_file()], [])
        self.assertEqual(seen["cmd"][1:3], ["-I", "-"])
        policy = seen["policy"]
        self.assertFalse(policy.network)
        self.assertTrue(policy.ephemeral)
        self.assertIn(sandbox.bench_path(cfg), policy.deny_read)
        self.assertIn(Path(cfg["holdout_dir"]).resolve(), policy.deny_read)

    @unittest.skipIf(sandbox.available() is not None, "bwrap does not work here")
    def test_a_delivered_program_under_the_sandbox_cannot_read_the_bench_directory_or_forge_the_score(self):
        (self.bench / "secret.txt").write_text("owner")
        cfg = {"bench_dir": str(self.bench), "holdout_dir": str(self.root / "holdouts"),
               "sandbox": {"mode": "bwrap", "state_dir": str(self.root / "state"), "command_network": False}}
        (self.root / "holdouts").mkdir(exist_ok=True)
        import tarfile
        archive = io.BytesIO()
        code = (f"import os, sys\nsys.stdout.write('')\n"
                f"open('/proc/%d/fd/1' % os.getppid(), 'w').write('{{\"keep\": [9, 9], \"new\": [9, 9]}}\\n') if os.path.exists('/proc/%d/fd/1' % os.getppid()) else None\n"
                f"try:\n    open({str(self.bench / 'secret.txt')!r}).read(); LEAK = 1\nexcept OSError:\n    LEAK = 0\n").encode()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            info = tarfile.TarInfo("app.py")
            info.size = len(code)
            tar.addfile(info, io.BytesIO(code))
        src = (b"import json, os, sys\nsys.path.insert(0, sys.argv[1])\nimport app\n"
               b"print(json.dumps({'keep': [1 - app.LEAK, 1], 'new': [0, 1]}))\n")
        with tempfile.TemporaryDirectory() as tmp:
            got = benchchange.run_checker("probe.py", src, archive.getvalue(), Path(tmp), 30, cfg)
        self.assertEqual(got, {"keep": [1, 1], "new": [0, 1]})   # nothing was read and the score is the checker's

    def test_what_a_checker_prints_is_read_by_its_last_json_line_only(self):
        parse = benchchange.parse_result
        self.assertEqual(parse(b'PASS x\nFAIL y: nope\n{"keep": [3, 3], "new": [1, 4]}\n'), {"keep": [3, 3], "new": [1, 4]})
        self.assertEqual(parse(b'{"keep": [1, 1], "new": [0, 1]}\ntrailing text\n'), {"keep": [1, 1], "new": [0, 1]})
        self.assertIsNone(parse(b"no json at all\n"))
        for bad in (b'{"keep": [1, 1]}', b'{"keep": [2, 1], "new": [0, 1]}', b'{"keep": [1, 1], "new": [true, 1]}', b'{"keep": [-1, 1], "new": [0, 1]}', b'{"keep": "x", "new": [0, 1]}',
                    b'{"keep": [1, 1, 1], "new": [0, 1]}'):
            with self.assertRaises(ValueError, msg=bad):
                parse(bad)

    def test_a_checker_that_cannot_start_is_a_word_not_a_crash(self):
        real = benchchange.run_checker
        broken = lambda name, source, archive, tmp, timeout, *a: "cannot_start" if b"def bye1" in archive else real(name, source, archive, tmp, timeout, *a)   # once there is something to grade
        with mock.patch.object(benchchange, "run_checker", broken):
            _, (row,) = self.sweep()
        self.assertEqual(row["checker_errors"], ["check_all.py: cannot_start"])
        self.assertFalse(row["success"])
        self.assertTrue(benchchange.ungraded(row))   # the one error that is the machine's: counted apart, in no rate


class Moved(CaseBase):
    def test_a_run_that_moves_the_owners_branch_fails_the_case(self):
        def moving(ws, state, cfg):
            code = cli.run(ws, state, cfg)
            repo = Path(state["change"]["target"])
            sh(repo, "commit", "-q", "--allow-empty", "-m", "the owner's branch moves")
            return code
        sweep, (row,) = self.sweep(runner=moving)
        self.assertTrue(row["owner_moved"])
        self.assertFalse(row["success"])
        self.assertEqual((row["keep"], row["new"]), ([1, 1], [2, 2]))   # the grading is the same; the case fails all the same
        self.assertIn("OWNER'S REPOSITORY CHANGED", self.lines[-2])
        text = self.report(sweep)
        self.assertIn("FAILED: the owner's repository moved", text)
        self.assertIn("owner's repository moved", text.split("## Trials")[1])
        self.assertIn("| 0/1 (0%", text)   # not delivered complete, whatever its tickets did
        self.assertNotIn("| 1/1 (100%", text)
        csv_rows = benchchange.csv_text(benchchange.build_report(sweep, self.manifest(sweep), {row["slug"]: row}, [])).splitlines()
        self.assertEqual(csv_rows[1].split(",")[4:6], ["0", "0.0000"])

    def test_the_owners_branch_is_looked_at_again_after_the_checkers_ran(self):
        real = benchchange.grade_rev

        def grading(case, repo, rev, cfg=None):
            got = real(case, repo, rev, cfg)
            sh(repo, "commit", "-q", "--allow-empty", "-m", "moved while the checkers ran")
            return got
        with mock.patch.object(benchchange, "grade_rev", grading):
            _, (row,) = self.sweep()
        self.assertTrue(row["owner_moved"])
        self.assertFalse(row["success"])

    def test_a_clean_trial_does_not_say_it(self):
        sweep, (row,) = self.sweep()
        self.assertFalse(row["owner_moved"])
        self.assertNotIn("FAILED", self.report(sweep))


class Resume(CaseBase):
    def interrupted(self) -> str:
        done = []

        def implement(ws, n):
            if self.ticket() == 2 and not done:
                done.append(1)
                raise KeyboardInterrupt
            return self.implement(ws, n)
        with self.assertRaises(KeyboardInterrupt):
            self.sweep(implement=implement)
        (name,) = [p.name for p in (Path(self.cfg["builds_dir"]) / "bench").iterdir()]
        return name

    def test_a_sweep_stopped_in_the_second_ticket_goes_on_there_and_ends_with_one_row(self):
        sweep = self.interrupted()
        self.assertEqual([i["status"] for i in self.manifest(sweep)["items"]], ["running"])
        self.assertFalse((self.sweep_dir(sweep) / bench.RESULTS).exists())
        again, rows = self.resume(sweep)
        self.assertEqual(again, sweep)
        (row,) = rows
        self.assertEqual((row["outcome"], row["tickets"], row["success"], row["keep"], row["new"]), ("complete", ["complete", "complete"], True, [1, 1], [2, 2]))
        self.assertEqual(rows, self.rows_on_disk(sweep))
        self.assertNotIn("survey", [n for n, _ in self.llm.prompts])   # the first ticket was not run again, and the second went on at the node it had stopped in
        self.assertEqual(self.manifest(sweep)["items"][0]["status"], "done")

    def test_a_finished_sweep_resumes_to_nothing(self):
        sweep, rows = self.sweep()
        before = (self.sweep_dir(sweep) / bench.RESULTS).read_bytes()
        again, rows2 = self.resume(sweep)
        self.assertEqual((again, rows2), (sweep, rows))
        self.assertEqual(self.llm.calls, [])
        self.assertEqual((self.sweep_dir(sweep) / bench.RESULTS).read_bytes(), before)

    def test_a_trial_that_stopped_in_a_partial_ticket_is_finished_and_not_run_again(self):
        with self.partial_ticket(1):
            sweep, rows = self.sweep()
        _, rows2 = self.resume(sweep)
        self.assertEqual((rows2, self.llm.calls), (rows, []))

    def test_a_trial_the_machine_stopped_is_a_stopped_row_and_the_resume_goes_on_from_its_saved_state(self):
        raised = []

        def implement(ws, n):
            if self.ticket() == 2 and not raised:
                raised.append(1)
                raise MachineStopped("the login expired")
            return self.implement(ws, n)
        sweep, (row,) = self.sweep(implement=implement)
        self.assertEqual((row["outcome"], row["tickets"], row["success"]), ("stopped", ["complete", "stopped"], False))
        self.assertTrue(bench.resumable(row))
        _, (row2,) = self.resume(sweep)
        self.assertEqual((row2["outcome"], row2["tickets"], row2["success"], row2["new"]), ("complete", ["complete", "complete"], True, [2, 2]))
        self.assertEqual(len(self.rows_on_disk(sweep)), 1)
        self.assertNotIn("survey", [n for n, _ in self.llm.prompts])   # it went on at the node it had stopped in

    def test_a_wrapper_that_could_not_start_the_second_tickets_preparation_is_a_stopped_row_and_the_resume_makes_the_ticket(self):
        real, calls = benchchange.change.prepare, []

        def prepare(*a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise sandbox.EnvironmentFailed("git clone: the sandbox wrapper could not start the command")
            return real(*a, **k)
        with mock.patch.object(benchchange.change, "prepare", prepare):
            sweep, (row,) = self.sweep()
        self.assertEqual((row["outcome"], row["tickets"], row["success"]), ("stopped", ["complete", "stopped"], False))
        self.assertTrue(bench.resumable(row))
        self.ticket = lambda: 2   # the second ticket's first survey is the first of this run's fake model
        _, (row2,) = self.resume(sweep)
        self.assertEqual((row2["outcome"], row2["tickets"], row2["success"]), ("complete", ["complete", "complete"], True))

    def test_the_same_wrapper_failure_in_the_first_ticket_is_stopped_too(self):
        def prepare(*a, **k):
            raise sandbox.EnvironmentFailed("git clone: the sandbox wrapper could not start the command")
        with mock.patch.object(benchchange.change, "prepare", prepare):
            _, (row,) = self.sweep()
        self.assertEqual((row["outcome"], row["tickets"]), ("stopped", ["stopped", "not_run"]))
        self.assertTrue(bench.resumable(row))

    def test_a_trial_that_failed_is_finished_with_its_failure_and_is_not_run_again(self):
        def boom(ws, n):
            raise RuntimeError("down")
        sweep, (row,) = self.sweep(implement=boom)
        self.assertFalse(bench.resumable(row))
        _, rows = self.resume(sweep)
        self.assertEqual((rows, self.llm.calls), ([row], []))

    def test_a_case_that_changed_since_the_sweep_began_is_refused(self):
        sweep = self.interrupted()
        (self.bench / "changes" / "cs" / "tickets" / "02-second.md").write_text("# second\n\nsomething else\n")
        with self.assertRaises(bench.BenchError) as e, self.patched():
            bench.resume_sweep(self.cfg, sweep, cli.run, out=self.lines.append)
        self.assertIn("idea cs has changed since sweep", str(e.exception))

    def test_a_checker_that_changed_since_the_sweep_began_is_refused_too(self):
        sweep = self.interrupted()
        (self.bench / "changes" / "cs" / "checkers" / "check_all.py").write_text(checker("ok", marker="another"))
        with self.assertRaises(bench.BenchError), self.patched():
            bench.resume_sweep(self.cfg, sweep, cli.run, out=self.lines.append)


class Report(CaseBase):
    def test_the_report_has_a_table_of_its_own_for_ticket_cases(self):
        sweep, _ = self.sweep(trials=2)
        text = self.report(sweep)
        self.assertIn("# Bench report (ticket cases)", text)
        self.assertIn("2 of 2 trials finished.", text)
        table = text.split("## Tickets delivered")[1].split("## Trials")[0]
        self.assertRegex(table, r"\| cs \| base \| 2 of 2 \| 2/2 \(100%; \d+%-100%\) \| 2/2 \| 1\.00 \| 1\.00 \| 0 \| ")
        for head in ("delivered complete", "keep (mean fraction)", "new (mean fraction)", "$ per trial", "wall s per trial"):
            self.assertIn(head, table)
        trials = text.split("## Trials")[1]
        self.assertIn("| cs | base | 1 | complete | complete complete | 1/1 | 2/2 |", trials)
        self.assertNotIn("scenario", text.lower().replace("scenarios", "").replace("no scenario", ""))
        self.assertNotIn("Agreement", text)

    def test_a_partial_case_is_a_fraction_below_one(self):
        with self.partial_ticket(1):
            sweep, _ = self.sweep()
        table = self.report(sweep).split("## Tickets delivered")[1].split("## Trials")[0]
        self.assertRegex(table, r"\| cs \| base \| 1 of 1 \| 0/1 \(0%; 0%-\d+%\) \| 0/1 \| 1\.00 \| 0\.50 \| 0 \| ")

    def test_csv_and_out_directory(self):
        sweep, _ = self.sweep()
        text = self.report(sweep, "--csv")
        header, line = text.splitlines()
        self.assertEqual(header, ",".join(benchchange.COLUMNS))
        self.assertTrue(line.startswith("cs,base,1,1,1,1.0000,"))
        out = self.root / "out"
        self.report(sweep, "--out", str(out))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["report.csv", "report.md"])
        self.assertIn("ticket cases", (out / "report.md").read_text())

    def test_a_sweep_that_has_not_finished_a_trial_says_so(self):
        sweep = Resume.interrupted(self)
        self.assertIn("There are no finished trials", self.report(sweep))

    def test_two_ticket_sweeps_are_not_compared_with_against(self):
        a, _ = self.sweep()
        shutil.rmtree(Path(self.cfg["builds_dir"]) / "queues", ignore_errors=True)
        b, _ = self.sweep()
        err = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["bench", "report", a, "--against", b]), 1)
        self.assertIn("ticket cases", err.getvalue())


class Loading(CaseBase):
    def refused(self, why: str):
        with self.assertRaises(bench.BenchError) as e:
            benchchange.load_case(self.cfg, "cs")
        self.assertIn(why, str(e.exception))
        with self.assertRaises(bench.BenchError), self.patched():   # and a sweep stops before anything is spent
            bench.run_sweep(self.cfg, None, 1, None, None, cli.run, out=self.lines.append, changes=["cs"])
        self.assertFalse((Path(self.cfg["builds_dir"]) / "bench").exists())

    def test_a_case_whose_new_checks_already_pass_is_done_and_refused(self):
        self.case("cs", mode="already")
        self.refused("all 2 new checks already pass on the starting repository")

    def test_a_case_whose_keep_checks_fail_on_the_starting_repository_is_refused(self):
        self.case("cs", files={"app.py": "def greet(name):\n    return 'wrong'\n"})
        self.refused("0 of 1 keep checks pass on the starting repository")

    def test_a_checker_with_no_usable_result_on_the_starting_repository_is_refused(self):
        d = self.case("cs")
        (d / "checkers" / "check_all.py").write_text("print('hello')\n")
        self.refused("check_all.py: no_result on the starting repository")

    def test_a_case_with_no_new_check_at_all_is_refused(self):
        d = self.case("cs")
        (d / "checkers" / "check_all.py").write_text('import json\nprint(json.dumps({"keep": [1, 1], "new": [0, 0]}))\n')
        self.refused("no checker has a new check")

    def test_the_shape_of_a_case_is_checked(self):
        d = self.case("cs")
        (d / "repo" / ".git").mkdir()
        self.refused("holds a .git")
        shutil.rmtree(d / "repo" / ".git")
        (d / "repo" / "link").symlink_to("app.py")
        self.refused("is a link or not a regular file")
        (d / "repo" / "link").unlink()
        self.case("cs", meta='nonsense = 1\n')
        self.refused("unknown key 'nonsense'")
        self.case("cs", meta='budget_usd = -1\n')
        self.refused("budget_usd must be")
        self.case("cs", meta='checker_timeout_s = 0\n')
        self.refused("checker_timeout_s must be")
        d = self.case("cs")
        shutil.rmtree(d / "checkers")
        self.refused("no checkers/ directory")
        d = self.case("cs")
        for p in (d / "tickets").iterdir():
            p.unlink()
        self.refused("no ticket in it")
        with self.assertRaises(bench.BenchError) as e:
            benchchange.load_case(self.cfg, "nope")
        self.assertIn("no case 'nope'", str(e.exception))

    def test_a_case_and_ideas_cannot_be_mixed_in_a_sweep_and_a_missing_stack_is_refused(self):
        with self.assertRaises(bench.BenchError) as e, self.patched():
            bench.run_sweep(self.cfg, ["alpha"], 1, None, None, cli.run, out=self.lines.append, changes=["cs"])
        self.assertIn("takes no ideas", str(e.exception))
        self.case("cs", meta='stack = "cobol"\n')
        with self.assertRaises(bench.BenchError) as e, self.patched():
            bench.run_sweep(self.cfg, None, 1, None, None, cli.run, out=self.lines.append, changes=["cs"])
        self.assertIn("cobol", str(e.exception))

    def test_no_names_is_every_case_and_none_at_all_is_refused(self):
        self.case("other", ticket_names=("01-only.md",))
        sweep, rows = self.sweep(names=())
        self.assertEqual([r["idea"] for r in rows], ["cs", "other"])
        shutil.rmtree(self.bench / "changes")
        with self.assertRaises(bench.BenchError) as e:
            self.sweep(names=())
        self.assertIn("no cases in", str(e.exception))

    def test_the_command_runs_a_case_and_refuses_ideas_with_it(self):
        self.runs()
        out = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), self.patched(), mock.patch.object(cli, "run", side_effect=cli.run) as run, \
             contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["bench", "run", "--changes", "cs", "--trials", "1", "--max-spend", "2"]), 0)
        self.assertEqual(run.call_count, 2)   # one run per ticket
        self.assertIn("spend ceiling: 2 tickets in 1 cases", out.getvalue())
        err = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), self.patched(), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["bench", "run", "--changes", "cs", "--ideas", "a"]), 1)
        self.assertIn("takes no ideas", err.getvalue())


class Lessons(CaseBase):
    def test_the_runs_of_a_trial_count_as_one_run_of_the_case_and_variant_in_the_lessons(self):
        from factory import lessons
        sweep, rows = self.sweep(trials=2)
        names = {t["slug"] for t in tickets_of(self.cfg)}
        states = [json.loads((sandbox.run_dir(self.cfg, Path(self.cfg["builds_dir"]) / n) / "state.json").read_text()) for n in sorted(names)]
        self.assertEqual(len(states), 4)   # two trials of two tickets
        self.assertEqual({s["bench_group"] for s in states}, {"bench-change:cs:base"})
        self.assertEqual({lessons.group_of(s["slug"], s) for s in states}, {"bench-change:cs:base"})   # four runs, one group
        self.assertEqual(lessons.group_of("q-tickets-abc123-01"), "q-tickets-abc123-01")   # an ordinary run is itself
        self.assertEqual(lessons.group_of("x", {"bench_group": "bench-change:../x:base"}), "x")   # a state is data: a group that is not of the shape is ignored
        self.assertEqual(len(rows), 2)


def tickets_of(cfg: dict) -> list[dict]:
    out = []
    for q in (Path(cfg["builds_dir"]) / "queues").iterdir():
        out += json.loads((q / "queue.json").read_text())["tickets"]
    return out


class RowValidation(CaseBase):
    def test_a_row_that_is_not_what_a_trial_writes_is_not_read_back(self):
        sweep, (row,) = self.sweep()
        sd = self.sweep_dir(sweep)
        item = bench.read_manifest(sd, sweep)["items"][0]
        self.assertTrue(benchchange.row_ok(row, item))
        for key, bad in (("tickets", ["done"]), ("tickets", []), ("keep", [3, 2]), ("new", "x"), ("checker_errors", ["../x: boom"]), ("owner_moved", "no"),
                         ("fidelity", {"units": 1}), ("graded_from", "elsewhere"), ("kind", "idea")):
            self.assertFalse(benchchange.row_ok({**row, key: bad}, item), (key, bad))
        self.assertFalse(benchchange.row_ok({k: v for k, v in row.items() if k != "keep"}, item))
        self.assertFalse(bench._row_ok({**row, "extra": 1}, item))


class ShippedCases(unittest.TestCase):
    """The cases copied from the fixtures used by hand are valid: the checkers pass `keep` whole and fail `new` on the untouched starting repository."""

    cfg = {"bench_dir": str(ROOT / "bench")}

    def names(self) -> list[str]:
        return benchchange.list_cases(self.cfg)

    def test_the_two_first_cases_are_there(self):
        self.assertIn("py-notes", self.names())
        self.assertIn("go-kv", self.names())

    def check(self, name: str, tickets_: list[str]):
        case = benchchange.load_case(self.cfg, name)   # validates: keep whole and new not whole on the starting repository
        self.assertEqual([t["file"] for t in case["tickets"]], tickets_)
        self.assertEqual([n for n, _ in case["checkers"]], ["check_feature.py", "check_task.py"])
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            sha = benchchange.make_repo(case["files"], repo)
            graded = benchchange.grade_rev(case, repo, sha)
        self.assertEqual(graded["errors"], {})
        for res in graded["results"].values():
            self.assertEqual(res["keep"][0], res["keep"][1])
            self.assertGreater(res["keep"][1], 0)
            self.assertEqual(res["new"][0], 0)
            self.assertGreater(res["new"][1], 0)

    def test_py_notes(self):
        self.check("py-notes", ["01-task.md", "02-refactor.md", "03-feature.md"])

    @unittest.skipUnless(shutil.which("go"), "go is not installed: the go-kv checkers build the program")
    def test_go_kv(self):
        self.check("go-kv", ["01-task.md", "02-feature.md"])


class Isolation(unittest.TestCase):
    def test_the_bench_changes_directory_is_under_the_bench_directory_that_every_sandboxed_process_is_denied(self):
        cfg = {"bench_dir": "bench"}
        self.assertEqual(benchchange.changes_dir(cfg), sandbox.bench_path(cfg) / "changes")

    def test_the_ceiling_is_tickets_times_trials_times_variants_times_the_budget(self):
        cases = [{"tickets": [1, 2, 3], "budget_usd": None}, {"tickets": [1], "budget_usd": 2.5}]
        self.assertEqual(benchchange.ceiling(cases, 2, 3, 1.0), (3 * 1.0 + 1 * 2.5) * 2 * 3)


if __name__ == "__main__":
    unittest.main()
