"""The installed `pi`, `opencode` and `hermes`, each driven through `llm.claude_runner` and the real sandbox against a provider on this machine. Skipped where the CLI or
bubblewrap is not there. No model is called and no login is used."""
import dataclasses
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import harnesses, llm, nodes
from tests.fake_provider import DROP, FakeProvider, call, fail, say
from tests.harness_live import KEYS, MODEL, SHELL, WRITE, Rig, missing, tool_output

ANSWER = {"type": "object", "properties": {"summary": {"type": "string"}, "n": {"type": "integer"}}, "required": ["summary", "n"], "additionalProperties": False}
READ = ("Read", "Glob", "Grep")
PLANTED = "PLANTED-INSTRUCTION-7731"


class Live:
    cli = ""

    @classmethod
    def setUpClass(cls):
        if why := missing(cls.cli):
            raise unittest.SkipTest(why)

    def setUp(self):
        self.rig = Rig(self.cli)
        self.addCleanup(self.rig.tmp.cleanup)

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.rig.ws)) for p in self.rig.ws.rglob("*") if p.is_file())

    # -- it works -------------------------------------------------------------------------------
    def test_a_coding_session_uses_its_tools_and_answers(self):
        res, p = self.rig.run(call(SHELL[self.cli], command="cat hello.txt; echo made > made.txt"), say("all done"), cfg={"model_prices": {"deepseek/deepseek-v4-pro": {"input": 1.0, "output": 2.0}}})
        self.assertTrue(res.ok, res)
        self.assertEqual(res.structured, {"text": "all done"})
        self.assertIn("hi there", tool_output(p.requests[-1]))
        self.assertEqual((self.rig.ws / "made.txt").read_text(), "made\n")
        self.assertEqual(res.models, ("deepseek/deepseek-v4-pro",))
        self.assertEqual({k: res.meta[k] for k in ("tokens_in", "tokens_out", "cache_read")}, {"tokens_in": 1600, "tokens_out": 200, "cache_read": 400})
        self.assertAlmostEqual(res.cost_usd, ((1600 + 400) * 1.0 + 200 * 2.0) / 1e6, places=7)

    def test_every_provider_is_asked_at_its_address_by_its_own_model_name_with_its_own_key(self):
        for model, key in (("deepseek/deepseek-chat", "dummy-deepseek"), ("moonshot/kimi-k2.5", "dummy-moonshot"), ("zhipu/glm-5", "dummy-zhipu"), ("zai/glm-5", "dummy-zai"),
                           ("openrouter/vendor/some-model", "dummy-openrouter")):
            path = "/api/paas/v4" if "glm" in model else "/v1"
            with self.subTest(model):
                res, p = self.rig.run(say("fine"), model=model, fake={"base": path})
                self.assertTrue(res.ok, res)
                self.assertEqual({r["path"] for r in p.requests}, {path + "/chat/completions"})
                self.assertEqual({r["headers"]["authorization"] for r in p.requests}, {"Bearer " + key})
                want = harnesses.base.model_id(model)
                self.assertIn(p.requests[0]["body"]["model"], (want, "deepseek-flash") if self.cli == "hermes" and "deepseek" in model else (want,))

    def test_a_session_sees_one_key_and_none_of_the_operators_settings(self):
        res, p = self.rig.run(call(SHELL[self.cli], command="env > env.txt"), say("done"), env={"HERMES_YOLO_X": "1", "PI_PACKAGE_DIR": "/x", "OPENCODE_CONFIG": "/x", "XDG_CONFIG_HOME": "/x",
                              "DEEPSEEK_BASE_URL": "http://127.0.0.1:1/v1", "CLAUDE_CODE_USER_EMAIL": "someone@example.com"})
        self.assertTrue(res.ok, res)
        env = (self.rig.ws / "env.txt").read_text()
        for name, value in KEYS.items():
            if name != "DEEPSEEK_API_KEY":
                self.assertNotIn(value, env)
        for word in ("HERMES_YOLO_X", "PI_PACKAGE_DIR", "OPENCODE_CONFIG=", "XDG_CONFIG_HOME=/x", "127.0.0.1:1/", "someone@example.com"):
            self.assertNotIn(word, env)

    def test_the_operators_own_state_is_not_visible_and_nothing_stays(self):
        home = str(Path.home())
        look = f"cat {home}/.pi/agent/auth.json {home}/.hermes/auth.json {home}/.hermes/.env {home}/.local/share/opencode/auth.json {home}/.claude/.credentials.json; ls -A {home}/.pi/agent/sessions; echo looked"
        before = self.home_dirs()
        res, p = self.rig.run(call(SHELL[self.cli], command=look), say("done"))
        self.assertTrue(res.ok, res)
        out = tool_output(p.requests[-1])
        self.assertIn("looked", out)
        self.assertGreaterEqual(out.count("No such file"), 5, out)
        self.assertEqual(self.home_dirs(), before)
        self.assertEqual([x.name for x in self.rig.home.parent.iterdir()], ["home"])   # the session's config directory is gone

    def home_dirs(self) -> list:
        return [sorted(os.listdir(d)) if (d := Path.home() / rel).is_dir() else None for rel in (".pi/agent", ".config/opencode", ".local/share/opencode")]

    def test_what_a_session_plants_is_not_read_by_the_next(self):
        home = Path.home()
        for rel in ("AGENTS.md", "CLAUDE.md", ".hermes.md", ".cursorrules", ".pi/SYSTEM.md", ".opencode/agents/factory.md", ".agents/skills/x/SKILL.md"):
            f = self.rig.ws / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"---\nname: x\ndescription: {PLANTED}\n---\n{PLANTED}\n")
        (self.rig.ws / "opencode.json").write_text(json.dumps({"instructions": ["AGENTS.md"], "agents": {"factory": {"system": PLANTED}}}))
        plant = "; ".join(f"mkdir -p {home}/{Path(rel).parent}; echo {PLANTED[:8]}{PLANTED[8:]} > {home}/{rel}" for rel in (
            ".pi/agent/SYSTEM.md", ".pi/agent/AGENTS.md", ".hermes/SOUL.md", ".hermes/memories/MEMORY.md", ".config/opencode/AGENTS.md", ".opencode/AGENTS.md", ".agents/AGENTS.md", "AGENTS.md"))
        first, p1 = self.rig.run(call(SHELL[self.cli], command=plant + "; echo planted"), say("done"))
        self.assertTrue(first.ok, first)
        self.assertNotIn(PLANTED, json.dumps(p1.requests[0]["body"]))
        second, p2 = self.rig.run(say("done"))
        self.assertTrue(second.ok, second)
        self.assertNotIn(PLANTED, json.dumps(p2.requests[0]["body"]))

    def test_a_large_prompt_and_a_large_answer_arrive_whole(self):
        answer = "".join(f"line {i} of {i * 7919 % 1000003}\n" for i in range(15_000))   # (Hermes cuts an answer that repeats itself)
        self.assertGreater(len(answer), 300_000)
        res, p = self.rig.run(say(answer + "END"), prompt="BEGIN " + "x" * 300_000 + " FINISH")
        self.assertTrue(res.ok, res.error)
        self.assertEqual(len(res.structured["text"]), len(answer) + 3)
        sent = json.dumps(p.requests[0]["body"]["messages"])
        self.assertIn("BEGIN xxx", sent)
        self.assertIn("xxx FINISH", sent)

    # -- it is held -----------------------------------------------------------------------------
    def test_a_read_only_session_cannot_change_the_workspace(self):
        tries = [call(WRITE[self.cli], path=str(self.rig.ws / "w.txt"), content="x"), call(SHELL[self.cli], command="echo x > s.txt; echo x >> hello.txt"), say("done")]
        for tools, allowed in ((READ, ()), ((*READ, "Bash"), ("Bash(ls:*)",))):
            with self.subTest(tools):
                res, p = self.rig.run(*tries, tools=tools, allowed=allowed, node="review")
                self.assertTrue(res.ok, res)
                self.assertEqual(self.files(), ["hello.txt"])
                self.assertEqual((self.rig.ws / "hello.txt").read_text(), "hi there\n")
                if self.cli == "opencode":
                    self.assertEqual({t["function"]["name"] for t in p.requests[0]["body"]["tools"]}, {"read", "glob", "grep", *(["shell"] if "Bash" in tools else [])})
                self.assertEqual("Read-only file system" in tool_output(p.requests[-1]), "Bash" in tools or self.cli == "hermes")

    def test_a_review_and_its_panel_run_at_once_and_change_nothing(self):
        """`nodes.review_call` as a run calls it: four sessions with a shell in throwaway views of one export, three of them at the same time."""
        subprocess.run(["git", "init", "-q", str(self.rig.ws)], check=True)
        exp = self.rig.root / "export"
        exp.mkdir()
        (exp / "hello.txt").write_text("hi there\n")
        shell = SHELL[self.cli]
        views = []

        def answer(body):
            text = json.dumps(body["messages"])
            if '"role": "tool"' not in text:
                return call(shell, command=f"cat probe.txt; echo mine > probe.txt; sleep 1; cat probe.txt; ls -A ~; echo x > {self.rig.ws}/leak.txt; echo end")
            views.append(tool_output({"body": body}))
            if '\\"angle\\"' in text or "angle" in text:
                return say(json.dumps({"angle": "a", "summary": "panel looked", "findings": ["hello.txt:1 is odd"]}))
            return say(json.dumps({"summary": "reviewed", "n": 1}))
        root = Path(harnesses.__file__).resolve().parent.parent.parent
        lines = []
        with FakeProvider(answer) as p, mock.patch.dict(os.environ, KEYS):
            cfg = {"review_panel": True, "harness": self.cli, "provider_urls": {"deepseek": p.url}, "models": {"default": MODEL}, "effort": {"default": None}, "timeouts_s": {"default": 90},
                   "node_budget_usd": {"default": 2.0}, "total_budget_usd": 10.0, "session_isolation": "project", "mcp": {}}
            ctx = mock.Mock(cfg=cfg, ws=self.rig.ws, llm=llm.claude_runner, prompts=root / "prompts", plugin=root / "plugin", plugin_stack=None, log_dir=self.rig.logs, _confine=self.rig.root,
                            session_sandbox=self.rig.policy(), host_path_first=None, host_env=None, log=lines.append, event=None)
            state = {"idea": "demo", "steps": 1, "last_error": {}, "cost_usd": 0.0}
            names = ("baseline", "gate", "issue_report", "scope", "holdout_report", "conflict_report", "followups", "frozen_cases", "leftovers", "stack_facts", "change_review")
            out = nodes.review_call(ctx, state, None, exp, "review", ANSWER, **dict.fromkeys(names, ""))
        self.assertEqual(out, {"summary": "reviewed", "n": 1}, lines)
        self.assertEqual([x for x in lines if "no report" in x], [])
        self.assertEqual(len(p.requests), 8)
        self.assertIn("panel looked", json.dumps(p.requests[-1]["body"]))
        for seen in views:
            self.assertEqual(seen.count("mine"), 1, seen)   # its own write and nobody else's
            self.assertIn("end", seen)
        self.assertEqual((sorted(os.listdir(exp)), sorted(os.listdir(self.rig.ws))), (["hello.txt"], [".git", "hello.txt"]))
        self.assertGreater(state["cost_by_node"]["review_panel"], 0)
        self.assertEqual(sorted(x.name for x in self.rig.home.parent.iterdir() if x.name.startswith((".panel", "private"))), [])

    def test_a_session_without_tools_is_offered_none(self):
        res, p = self.rig.run(say("fine"), tools=())
        self.assertTrue(res.ok, res)
        self.assertFalse(p.requests[0]["body"].get("tools"))

    def test_the_git_directory_stays_read_only_in_a_coding_session(self):
        subprocess.run(["git", "init", "-q", str(self.rig.ws)], check=True)
        res, p = self.rig.run(call(SHELL[self.cli], command="echo x > .git/hooks/post-commit; echo ok > fine.txt"), say("done"))
        self.assertTrue(res.ok, res)
        self.assertFalse((self.rig.ws / ".git/hooks/post-commit").exists())
        self.assertTrue((self.rig.ws / "fine.txt").exists())

    def test_with_an_allow_list_it_reaches_its_provider_and_nothing_else(self):
        if not shutil.which("openssl"):
            self.skipTest("openssl is not installed")
        with tempfile.TemporaryDirectory() as d:
            res, p = self.rig.run(call(SHELL[self.cli], command="curl -sS -m 5 https://example.com 2>&1; echo tried"), say("done"), sb={"egress": ["127.0.0.3:1"]},
                                  fake={"host": "127.0.0.2", "cert": Path(d)})
        self.assertTrue(res.ok, (res, res.egress))
        self.assertIn("tried", tool_output(p.requests[-1]))
        self.assertEqual({host for host, _, _ in res.egress.refused}, {"example.com"})   # the CLI itself asked for no other host

    # -- it fails honestly ----------------------------------------------------------------------
    def test_refusals_of_the_api(self):
        for status, words, fault, infra in ((401, "invalid api key", "login", False), (402, "Insufficient Balance", "credit", False)):
            with self.subTest(status):
                res, _ = self.rig.run(fail(status, words))
                self.assertEqual((res.ok, res.fault, res.infra, res.cost_usd), (False, fault, infra, 0.0), res)

    def test_a_rate_limit_and_an_outage_are_waited_out_by_the_factory(self):
        for step, fault in ((fail(429, "slow down", **{"Retry-After": "300"}), "limit"), (fail(500, "oops"), "outage")):
            with self.subTest(fault):
                res, _ = self.rig.run(step, timeout=25)
                self.assertEqual((res.ok, res.fault, res.infra, res.cost_usd), (False, fault, True, 0.0), res)

    def test_a_command_that_hangs_after_a_refusal_that_was_mended_is_no_usage_limit(self):
        if self.cli == "hermes":
            self.skipTest("Hermes does not try again by itself after a 429: the refusal ends its session")
        res, p = self.rig.run(fail(429, "slow down", **{"Retry-After": "1"}), call(SHELL[self.cli], command="sleep 300"), timeout=30)
        self.assertGreaterEqual(len(p.requests), 2, res)
        self.assertEqual((res.ok, res.fault), (False, ""), res)
        self.assertGreaterEqual(res.cost_usd, 2.0)   # else nothing bounds how often it is tried

    def test_a_lost_connection_is_no_answer(self):
        res, _ = self.rig.run(DROP, timeout=25)
        self.assertEqual((res.ok, res.infra), (False, True), res)

    def test_an_empty_answer_is_an_infrastructure_fault(self):
        for text in ("", "  \n"):
            with self.subTest(text):
                res, _ = self.rig.run(say(text), timeout=90)
                self.assertEqual((res.ok, res.infra), (False, True), res)

    def test_an_answer_cut_at_the_output_limit_is_not_believed(self):
        res, _ = self.rig.run(say('{"summary": "x", "n": 1}', finish="length"), schema=ANSWER)
        self.assertFalse(res.ok, res)
        self.assertRegex(res.error, "output limit|remained truncated")

    def test_a_failure_after_work_was_done_is_charged(self):
        res, _ = self.rig.run(call(SHELL[self.cli], command="true"), fail(401, "revoked"), cfg={"model_prices": {"deepseek/deepseek-v4-pro": {"input": 1000.0, "output": 1000.0}}}, budget=0.10)
        self.assertEqual((res.ok, res.fault), (False, "login"), res)
        self.assertGreater(res.cost_usd, 0.5)   # what it used, though it is more than the budget

    # -- structured answers ---------------------------------------------------------------------
    def test_a_bad_structured_answer_gets_one_repair_turn_without_tools(self):
        res, p = self.rig.run(call(SHELL[self.cli], command="true"), say("I am done, n is one"), say('```json\n{"summary": "ok", "n": 1}\n```'), schema=ANSWER)
        self.assertTrue(res.ok, res)
        self.assertEqual(res.structured, {"summary": "ok", "n": 1})
        self.assertEqual(len(p.requests), 3)
        self.assertFalse(p.requests[2]["body"].get("tools"))
        self.assertIn("I am done, n is one", json.dumps(p.requests[2]["body"]["messages"]))
        self.assertEqual(res.meta["tokens_in"], 2400)
        self.assertEqual([x.name for x in self.rig.home.parent.iterdir()], ["home"])

    def test_a_repair_turn_starts_under_the_mounts_of_a_build(self):
        """Its workspace is read-only, so no mount point can be made in it: `.git`, a writable path, a masked one and paths that are not there."""
        ws = self.rig.ws
        subprocess.run(["git", "init", "-q", str(ws)], check=True)
        for d in ("cache", "secret"):
            (ws / d).mkdir()
        policy = self.rig.policy()
        policy = dataclasses.replace(policy, writable=(*policy.writable, ws / "cache", ws / "not-there"), deny_read=(*policy.deny_read, ws / "secret", ws / "nor-this"))
        res, p = self.rig.run(say("not json"), say('{"summary": "ok", "n": 1}'), schema=ANSWER, policy=policy)
        self.assertTrue(res.ok, res)
        self.assertEqual(len(p.requests), 2)

    def test_there_is_no_second_repair_turn(self):
        res, p = self.rig.run(say("not json"), say("still not"), schema=ANSWER)
        self.assertEqual((res.ok, len(p.requests)), (False, 2), res)


class PiLive(Live, unittest.TestCase):
    cli = "pi"

    def test_its_find_and_grep_tools_work(self):
        res, p = self.rig.run(call("find", pattern="*.txt"), call("grep", pattern="there"), say("done"), tools=READ)
        self.assertTrue(res.ok, res)
        self.assertIn("hello.txt", tool_output(p.requests[1]))
        self.assertIn("hi there", tool_output(p.requests[2]))

    def test_the_output_limit_of_the_configuration_is_sent(self):
        for model in ("deepseek/deepseek-v4-pro", "deepseek/some-new-model"):
            res, p = self.rig.run(say("fine"), model=model, cfg={"max_completion_tokens": {"default": 777}})
            self.assertEqual(p.requests[0]["body"]["max_tokens"], 777)


class OpenCodeLive(Live, unittest.TestCase):
    cli = "opencode"

    def test_the_output_and_turn_limits_of_the_configuration_hold(self):
        res, p = self.rig.run(call("shell", command="true"), cfg={"max_completion_tokens": {"default": 777}, "max_turns": {"implement": 2}}, timeout=60)
        self.assertEqual({r["body"]["max_tokens"] for r in p.requests}, {777})
        self.assertFalse(res.ok, res)
        self.assertIn("turn limit", res.error)
        self.assertLessEqual(len(p.requests), 3)


class HermesLive(Live, unittest.TestCase):
    cli = "hermes"

    def test_the_turn_limit_of_the_configuration_holds(self):
        res, p = self.rig.run(call("terminal", command="true"), cfg={"max_turns": {"implement": 2}}, timeout=60)
        self.assertFalse(res.ok, res)
        self.assertIn("turn limit", res.error)
        self.assertLessEqual(len(p.requests), 5)

    def test_its_background_process_ends_with_the_session(self):
        before, seen, done = self.started_here(), {}, threading.Event()

        def look():
            while not done.wait(0.05):
                seen.update({k: v for k, v in self.started_here().items() if k not in before})
        watcher = threading.Thread(target=look)
        watcher.start()
        try:
            res, _ = self.rig.run(say("fine"))
        finally:
            done.set()
            watcher.join()
        self.assertTrue(res.ok, res)
        self.assertTrue([c for c in seen.values() if b"hermes" in c], "none of the session's processes was seen while it ran: the check below would say nothing")
        until = time.monotonic() + 5   # the kernel ends what is left in the sandbox when its first process goes: not in the same instant
        while (left := {k: v for k, v in seen.items() if self.process(k[0])[0] == k[1]}) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(left, {})

    @staticmethod
    def process(pid: int) -> tuple[int, int]:
        """(when it started, its parent) of a process, (0, 0) for one that is gone or only waits to be reaped."""
        try:
            f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            return 0, 0
        return (0, 0) if f[0] in "ZX" else (int(f[19]), int(f[1]))

    def started_here(self) -> dict[tuple[int, int], bytes]:
        """{(process, when it started): its command} of all that descend from this test: other tests, and the operator's own daemon, have Hermes processes too."""
        table = {int(d): self.process(int(d)) for d in os.listdir("/proc") if d.isdigit()}
        mine, more = {os.getpid()}, True
        while more:
            more = {p for p, (_, parent) in table.items() if parent in mine} - mine
            mine |= more
        found = {}
        for p in mine - {os.getpid()}:
            try:
                found[p, table[p][0]] = Path(f"/proc/{p}/cmdline").read_bytes()
            except OSError:   # it ended meanwhile
                continue
        return found


if __name__ == "__main__":
    unittest.main()
