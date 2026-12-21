"""A whole run as a real process, killed with SIGKILL, then resumed to its release: no real `claude`, no network, no model.

The orchestrator is started as a child process (`python3 -B -c`, which runs the real `cli.main`). `bin/factory` has no option for a
configuration file, and the shipped `config.toml` has the sandbox on, the operator's directories and the Postgres service, so the child
wraps `cli.load_config` to put its own directories (builds, state, holdouts, toolbox) under a temporary directory, the sandbox off and no
stack: that is the whole of the patch, and it is the only way this test differs from `bin/factory new` / `bin/factory resume`. HOME points into
the same temporary directory.

A stand-in `claude` (a Python script first on PATH) answers `--version` and each node of a session like `happy_script` of the main suite,
and prints one result document as `claude -p --output-format json` does. It knows the node from the prompt's `# Step:` heading. To hold a
session at a known moment it writes a marker and waits for a file that the test never writes, so the test kills the orchestrator while
the session is certainly running, not after a sleep. The second case holds the child just after the commit of an issue (a wrapper of
`gitops.commit_staged`), before the orchestrator has recorded it.

Run: python3 -m unittest tests.test_orchestrator_process
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COST = 0.01
WAIT_S = 60    # the longest the test waits for a marker or for a process; a run takes seconds

STAND_IN = r'''#!/usr/bin/env python3
"""A stand-in `claude`: answers like the happy path of the fake model, prints one `--output-format json` result document."""
import json, os, sys, time
from pathlib import Path

ctl = Path(os.environ["STANDIN_CTL"])
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("0.0.0-stand-in (Claude Code)")
    sys.exit(0)
prompt = sys.stdin.read()
model = args[args.index("--model") + 1] if "--model" in args else "stand-in"
with open(ctl / "pids.log", "a") as f:
    f.write(f"{os.getpid()}\n")
heading = next((l for l in prompt.splitlines() if l.startswith("# Step:")), "# Step: ?")[len("# Step:"):].strip().lower()
node = {"research": "research", "decide (the self-grilling step)": "decide", "prd": "prd", "plan review": "plan_review", "scaffold": "scaffold",
        "issues": "issues", "implement one issue": "implement", "hidden acceptance checks": "holdout", "code review": "review",
        "ship": "ship"}.get(heading, heading)
with open(ctl / "calls.log", "a") as f:
    f.write(node + "\n")
n = [l.strip() for l in (ctl / "calls.log").read_text().splitlines()].count(node)   # this is the n-th call of this node

# held: wait for a file the test never writes, after saying where we are, so that the test kills the orchestrator in the middle of a session
hold = ctl / f"hold-{node}"
if hold.exists() and int(hold.read_text().strip() or 1) == n:
    (ctl / f"held-{node}").write_text(str(os.getpid()))
    Path("partial.txt").write_text("half of an attempt\n")   # what a killed session leaves in the workspace
    deadline = time.time() + 120
    while not (ctl / "release").exists() and time.time() < deadline:
        time.sleep(0.05)
    sys.exit(3)


def write(rel, text):
    p = Path(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def add_test(name):
    write(f"tests/test_{name}.py", f"import unittest\nclass T(unittest.TestCase):\n    def test_{name}(self):\n        self.assertTrue(True)\n")


out = {"summary": "ok"}
if node == "research":
    write("docs/research.md", "# Research\nuse python\n")
elif node == "decide":
    write("docs/decisions.md", "# Decisions\n")
elif node == "prd":
    write("docs/PRD.md", "# PRD\n")
elif node == "plan_review":
    out = {"approved": True, "problems": []}
elif node == "scaffold":
    write(".factory/contract.json", json.dumps({"test_cmd": "python3 -m unittest discover -s tests 2>&1", "run_cmd": "true"}))
    add_test("smoke")
elif node == "issues":
    for i in (1, 2, 3):
        write(f"issues/00{i}-thing-{i}.md", f"---\nid: 00{i}\ntitle: thing {i}\nstatus: open\n---\n# thing {i}\n")
elif node == "implement":
    issue = prompt.split("Your issue is `issues/", 1)[1].split(".md`", 1)[0]
    add_test("feature_" + issue.split("-", 1)[0])
    out = {"done": True, "summary": f"did {issue}"}
elif node == "holdout":
    write(".factory/holdout/scenarios.json", json.dumps({"scenarios": [{"id": "S-1", "title": "app greets", "cmd": "echo SECRET-MARKER", "expect": {"exit_code": 0}}], "uncovered": []}))
elif node == "review":
    out = {"verdict": "ship", "summary": "good", "findings": []}
elif node == "ship":
    write("README.md", "# App\n")
else:
    sys.exit(f"stand-in: no answer for {heading!r}")

with open(ctl / "answers.log", "a") as f:   # what the stand-in handed over: the cost the orchestrator may charge is this, at most
    f.write(node + "\n")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": %(cost)s, "num_turns": 1,
                  "result": "", "structured_output": out, "permission_denials": [],
                  "usage": {"input_tokens": 10, "output_tokens": 5}, "modelUsage": {model: {}}}))
''' % {"cost": COST}

# The child: the real `cli.main`, with `load_config` given a temporary home for every directory, no sandbox and no stack, and (for the
# second case) a hold just after the n-th `feat:` commit. Everything else is the orchestrator as `bin/factory` runs it.
CHILD = r'''
import json, os, sys, time
from pathlib import Path
from factory import cli, gitops

ctl = Path(os.environ["STANDIN_CTL"])
over = json.loads((ctl / "config.json").read_text())
real = cli.load_config


def load_config(profile=None, path=cli.ROOT / "config.toml"):
    cfg = real(profile, path)
    cfg.update(over)
    cfg["sandbox"] = {"mode": "off"}
    cfg["quality"] = {**cfg["quality"], "stacks": []}
    cfg.pop("services", None)
    cfg["leftover_check"] = False   # the stand-in session leaves `partial.txt` (what a killed session leaves) and the calls are counted: no extra session for it
    cfg["fidelity_check"] = False   # the stand-in session answers every plan review the same way: the check of the brief is not what these runs are about
    return cfg


cli.load_config = load_config
commit = gitops.commit_staged
feats = []


def commit_staged(ws, tree, message):
    made = commit(ws, tree, message)
    if made and message.startswith("feat:"):
        feats.append(message)
        hold = ctl / "hold-after-feat"
        if hold.exists() and int(hold.read_text().strip() or 1) == len(feats):
            (ctl / "held-after-feat").write_text(str(os.getpid()))
            time.sleep(120)   # killed from outside before this ends
    return made


gitops.commit_staged = commit_staged
sys.exit(cli.main(sys.argv[1:]))
'''


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"   # a zombie is dead
    except OSError:
        return False


class KilledRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sf-process-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.stop_everything)
        self.ctl, self.home, self.bin = self.tmp / "ctl", self.tmp / "home", self.tmp / "bin"
        for d in (self.ctl, self.home, self.bin):
            d.mkdir()
        (self.bin / "claude").write_text(STAND_IN)
        (self.bin / "claude").chmod(0o755)
        (self.ctl / "child.py").write_text(CHILD)
        self.builds = self.tmp / "builds"
        (self.ctl / "config.json").write_text(json.dumps({
            "builds_dir": str(self.builds), "holdout_dir": str(self.tmp / "holdouts"), "toolbox_dir": str(self.tmp / "toolbox"),
            "use_holdouts": False, "total_budget_usd": 5.0, "infra_backoff_s": 0, "test_timeout_s": 60}))
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                    "STANDIN_CTL": str(self.ctl), "XDG_STATE_HOME": str(self.home / "state"), "XDG_CONFIG_HOME": str(self.home / "config"),
                    "XDG_CACHE_HOME": str(self.home / "cache"), "ANTHROPIC_API_KEY": "", "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}
        self.children: list[subprocess.Popen] = []
        self.ws = self.builds / "app"

    # ---- processes
    def start(self, *args: str) -> subprocess.Popen:
        log = open(self.tmp / f"orchestrator-{len(self.children)}.log", "w")
        self.addCleanup(log.close)
        p = subprocess.Popen([sys.executable, "-B", "-c", "import runpy, sys; sys.argv[0] = 'factory'; runpy.run_path(%r, run_name='__main__')" % str(self.ctl / "child.py"), *args],
                             cwd=self.tmp, env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.children.append(p)
        return p

    def output(self, p: subprocess.Popen) -> str:
        return (self.tmp / f"orchestrator-{self.children.index(p)}.log").read_text(errors="replace")

    def wait_for(self, name: str, p: subprocess.Popen) -> int:
        """The pid written in the marker file `name`, once it exists (the orchestrator must still be running then)."""
        marker = self.ctl / name
        deadline = time.monotonic() + WAIT_S
        while not marker.exists() or not marker.read_text().strip():
            if p.poll() is not None:
                self.fail(f"the orchestrator ended (status {p.returncode}) before {name}:\n{self.output(p)[-3000:]}")
            if time.monotonic() > deadline:
                self.fail(f"no {name} within {WAIT_S}s:\n{self.output(p)[-3000:]}")
            time.sleep(0.02)
        return int(marker.read_text())

    def kill_hard(self, p: subprocess.Popen) -> None:
        os.kill(p.pid, signal.SIGKILL)
        p.wait(timeout=WAIT_S)
        self.assertEqual(p.returncode, -signal.SIGKILL)

    def finish(self, p: subprocess.Popen) -> None:
        try:
            p.wait(timeout=WAIT_S * 3)
        except subprocess.TimeoutExpired:
            self.fail(f"the run did not end:\n{self.output(p)[-3000:]}")
        self.assertEqual(p.returncode, 0, self.output(p)[-3000:])

    def stop_everything(self) -> None:
        """Whatever the test started and is still there: the orchestrators (their groups), and every stand-in (each has a group of its own)."""
        for p in self.children:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
        pids = (self.ctl / "pids.log")
        for pid in ([int(x) for x in pids.read_text().split()] if pids.exists() else []) + [int(x.read_text()) for x in self.ctl.glob("held-*") if x.read_text().strip()]:
            if alive(pid):
                try:
                    if str(self.tmp) in Path(f"/proc/{pid}/cmdline").read_text().replace("\0", " ") or str(self.tmp) in str(Path(f"/proc/{pid}/cwd").resolve()):
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
                except (OSError, ProcessLookupError):
                    pass

    # ---- what the run left
    def git(self, *a: str) -> str:
        return subprocess.run(["git", *a], cwd=self.ws, capture_output=True, text=True, check=True).stdout

    def state(self) -> dict:
        return json.loads((self.ws / ".factory" / "state.json").read_text())

    def events(self) -> list[dict]:
        return [json.loads(l) for l in (self.ws / ".factory" / "events.jsonl").read_text().splitlines() if l.strip()]

    def log_lines(self, name: str) -> list[str]:
        p = self.ctl / name
        return p.read_text().split() if p.exists() else []

    def check_finished(self, *, lost_sessions: int) -> None:
        """What must be true of a run that was killed and went on to its release."""
        state = self.state()
        self.assertEqual(state["node"], "END", state.get("failure"))
        self.assertEqual(self.git("tag", "--list").split(), ["v0.1.0"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        # `partial.txt` (what the killed session left) is not judged here: a failed attempt's work is the next attempt's start, and the
        # next green commit carries it. Either way the tree is clean, which is checked above.
        subjects = self.git("log", "--format=%s").splitlines()
        self.assertEqual(len(subjects), len(set(subjects)), f"a commit is doubled: {subjects}")
        for n in (1, 2, 3):   # each issue is done once, in one commit, and says so
            self.assertEqual(len([s for s in subjects if s.startswith(f"feat: 00{n}-")]), 1, subjects)
        statuses = [re.search(r"^status: (\w+)", (self.ws / "issues" / f.name).read_text(), re.M).group(1) for f in sorted((self.ws / "issues").glob("*.md"))]
        self.assertEqual(statuses, ["done"] * 3)
        done = [e["issue"] for e in self.events() if e["kind"] == "issue_status" and e.get("status") == "done"]
        self.assertTrue(done)
        self.assertEqual(sorted(done), sorted(set(done)), f"an issue was reported done twice: {done}")
        self.assertFalse((self.ws / ".factory" / "lock").exists(), "the lock of the finished run is still there")
        self.assertEqual(self.state()["retries"], {})
        # counters: every implement session the orchestrator recorded is one of the stand-in's answers, and at least one per issue
        answered = self.log_lines("answers.log")
        runs = state.get("implement_runs", 0)
        self.assertGreaterEqual(runs, 3 - lost_sessions)
        self.assertLessEqual(runs, answered.count("implement"))
        for issue, tries in state.get("issue_attempts", {}).items():
            self.assertLessEqual(tries, 3, issue)
        self.assertEqual(state["history"][-1]["next"], "END")
        # the charged cost: never above what the stand-in handed over (no session counted twice), and short only by the sessions whose
        # record was lost with the process
        self.assertLessEqual(state["cost_usd"], COST * len(answered) + 1e-9)
        self.assertGreaterEqual(state["cost_usd"], COST * (len(answered) - lost_sessions) - 1e-9)
        self.assertAlmostEqual(sum(state["cost_by_node"].values()), state["cost_usd"], places=6)

    def new(self) -> subprocess.Popen:
        return self.start("new", "a small test app", "--slug", "app")

    # ---- the cases
    def test_killed_while_a_session_works_the_run_resumes_to_its_release(self):
        (self.ctl / "hold-implement").write_text("2")   # the second implement session: the first issue is done and committed by then
        p = self.new()
        pid = self.wait_for("held-implement", p)
        self.assertTrue(alive(pid))
        self.assertTrue((self.ws / "partial.txt").exists())
        before = self.state()
        self.assertEqual(before["node"], "implement")
        # the held session has not ended: its count is on disk only together with the marker that hands it back on resume (`inflight`)
        self.assertEqual(before["implement_runs"], 2)
        self.assertEqual(before["attempt_inflight"]["run"], 2)
        self.kill_hard(p)
        os.kill(pid, signal.SIGKILL)   # the stand-in has a session of its own and outlives its parent
        lock = (self.ws / ".factory" / "lock")
        self.assertTrue(lock.exists())
        self.assertFalse(alive(int(lock.read_text())), "the lock names a process that is gone")
        (self.ctl / "hold-implement").unlink()   # the resumed run's sessions are not held

        r = self.start("resume", "app")
        self.finish(r)
        self.assertNotIn("another factory run", self.output(r))
        self.check_finished(lost_sessions=0)
        # the killed session cost nothing recorded, and was run again: three issues, three implement sessions, and the held one makes four calls
        self.assertEqual(self.log_lines("calls.log").count("implement"), 4)
        self.assertEqual(self.log_lines("answers.log").count("implement"), 3)
        self.assertEqual(self.state()["implement_runs"], 3)

    def test_killed_right_after_a_commit_the_issue_is_not_done_twice(self):
        (self.ctl / "hold-after-feat").write_text("2")   # just after the commit of the second issue, before it is recorded
        p = self.new()
        pid = self.wait_for("held-after-feat", p)
        self.assertEqual(pid, p.pid)
        self.assertEqual(len([s for s in self.git("log", "--format=%s").splitlines() if s.startswith("feat:")]), 2)
        # the record of that session was never written: its count is on disk only together with the marker that hands it back on resume
        held = self.state()
        self.assertEqual(held["implement_runs"], 2)
        self.assertEqual(held["attempt_inflight"]["run"], 2)
        self.kill_hard(p)
        (self.ctl / "hold-after-feat").unlink()

        r = self.start("resume", "app")
        self.finish(r)
        self.check_finished(lost_sessions=1)
        calls = self.log_lines("calls.log")
        self.assertEqual(calls.count("implement"), 3)   # the committed issue was not implemented again
        self.assertEqual(self.log_lines("answers.log").count("implement"), 3)


if __name__ == "__main__":
    unittest.main()
