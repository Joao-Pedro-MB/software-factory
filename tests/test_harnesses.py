"""The harness registry, its load-time checks, each adapter's command and the reading of its stream (recorded from the real CLIs: tests/fixtures/harness), cost, and the review panel. The CLIs
themselves are driven in tests/test_harness_live.py."""
from __future__ import annotations

import dataclasses
import json
import math
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import cli as cli_mod, harnesses, limits, llm, models, nodes, sandbox, sessiontools
from factory.harnesses import guards, schema as schema_mod, skills


class HarnessRegistryTests(unittest.TestCase):
    def test_known_harnesses_and_lookup(self):
        for name in ("claude", "opencode", "hermes", "pi"):
            self.assertTrue(harnesses.known(name))
            self.assertEqual(harnesses.get(name).name, name)
        self.assertFalse(harnesses.known("unknown-cli"))
        with self.assertRaises(ValueError):
            harnesses.get("unknown-cli")

    def test_name_for_precedence(self):
        cfg = {"harness": "opencode", "harnesses": {"default": "pi", "implement": "hermes"}}
        self.assertEqual(harnesses.name_for(cfg, "implement"), "hermes")
        self.assertEqual(harnesses.name_for(cfg, "review"), "pi")
        self.assertEqual(harnesses.name_for({"harness": "opencode"}, "review"), "opencode")
        self.assertEqual(harnesses.name_for({}, "review"), "claude")

    def test_capability_profiles(self):
        self.assertEqual(harnesses.capability_profile([]), "none")
        self.assertEqual(harnesses.capability_profile(["Read", "Glob"]), "read_only")
        self.assertEqual(harnesses.capability_profile(["Read", "Write"]), "plan_write")
        self.assertEqual(harnesses.capability_profile(["Read", "Bash"]), "review_exec")
        self.assertEqual(harnesses.capability_profile(["Read", "Write", "Bash"]), "code_exec")


class SchemaAndCostTests(unittest.TestCase):
    def test_extract_json_variants(self):
        self.assertEqual(schema_mod.extract_json('{"done": true, "summary": "ok"}'), {"done": True, "summary": "ok"})
        fenced = 'Thinking...\n```json\n{"done": true, "summary": "fenced"}\n```'
        self.assertEqual(schema_mod.extract_json(fenced), {"done": True, "summary": "fenced"})
        inline = 'All tests passed. Final result: {"done": false, "summary": "inline"}'
        self.assertEqual(schema_mod.extract_json(inline), {"done": False, "summary": "inline"})
        self.assertIsNone(schema_mod.extract_json("no json here"))

    def test_validate_schema_against_sessiontools(self):
        self.assertIsNone(schema_mod.validate_schema({"done": True, "summary": "all good"}, sessiontools.IMPLEMENT))
        self.assertIsNotNone(schema_mod.validate_schema({"done": "yes", "summary": "bad type"}, sessiontools.IMPLEMENT))
        self.assertIsNotNone(schema_mod.validate_schema({"done": True}, sessiontools.IMPLEMENT))
        good_review = {"verdict": "ship", "summary": "clean", "findings": []}
        self.assertIsNone(schema_mod.validate_schema(good_review, sessiontools.REVIEW))
        bad_review = {"verdict": "maybe", "summary": "bad enum", "findings": []}
        self.assertIsNotNone(schema_mod.validate_schema(bad_review, sessiontools.REVIEW))

FIXTURES = Path(__file__).resolve().parent / "fixtures/harness"
BWRAP = {"sandbox": {"mode": "bwrap"}}
PRICED = {"model_prices": {"deepseek/deepseek-v4-pro": {"input": 1.0, "output": 2.0}}}


def spec(model="deepseek/deepseek-v4-pro", schema=None, tools=("Read", "Write", "Bash"), budget=2.0, node="implement", cfg=None, effort="high"):
    return harnesses.SessionSpec(model=model, effort=effort, schema=schema, tools=list(tools), allowed=[], budget=budget, node=node, cfg=cfg)


def read(cli, stream, code=0, *, state=Path("/nonexistent"), stderr="", **kw):
    """The result of a recorded stream (a fixture's name, or the stream itself)."""
    if not stream.startswith("{") and stream:
        stream = (FIXTURES / f"{cli}-{stream}.jsonl").read_text()
    s = spec(**kw)
    return harnesses.get(cli).finished(stream, code, s.budget, stderr=stderr, spec=s, state=state)


class LoadTimeChecks(unittest.TestCase):
    def cfg(self, **kw):
        return {**BWRAP, "models": {"default": "deepseek/deepseek-chat"}, "harness": "pi", **kw}

    def test_the_kinds_of_session_are_the_ones_the_graph_starts(self):
        src = (Path(harnesses.__file__).resolve().parent.parent).glob("*.py")
        called = {m for f in src for m in re.findall(r"""\bcall\(ctx, state, "([a-z_]+)\"""", f.read_text())}
        self.assertEqual(called - set(harnesses.NODES), set())
        self.assertGreaterEqual(len(called), 10)

    def test_any_uses_claude_looks_at_every_node(self):
        self.assertTrue(harnesses.any_uses_claude({}))
        self.assertFalse(harnesses.any_uses_claude({"harness": "opencode"}))
        self.assertTrue(harnesses.any_uses_claude({"harness": "opencode", "harnesses": {"review": "claude"}}))
        self.assertFalse(harnesses.any_uses_claude({"harness": "claude", "harnesses": dict.fromkeys(harnesses.NODES, "pi")}))

    def test_what_is_accepted(self):
        for cfg in ({}, {"harness": "claude", "session_isolation": "bare", "mcp": {"research": "x.json"}}, self.cfg(), self.cfg(harness="opencode", max_turns={"default": 80}),
                    self.cfg(harness="hermes", max_turns={"implement": 80}), self.cfg(max_completion_tokens={"default": 16384}),
                    self.cfg(provider_urls={"deepseek": "https://gw.example.com/v1", "zhipu": "http://127.0.0.1:8080/v1"}),
                    self.cfg(fallback_models={"default": ["haiku"], **dict.fromkeys(harnesses.NODES, [])}),
                    {"harnesses": {"implement": "pi"}, "models": {"default": "opus", "implement": "openrouter/x/y"}, **BWRAP, "mcp": {"research": "x.json"}}):
            self.assertIsNone(harnesses.check_config(cfg), cfg)

    def test_what_is_refused_and_why(self):
        for word, cfg in (("bogus", {"harness": "bogus"}), ("bogus", {"harnesses": {"implement": "bogus"}}), ("no such node", {"harnesses": {"implemnt": "pi"}}),
                          ("integer", {"max_completion_tokens": {"implement": 0}}), ("integer", {"max_turns": {"implement": True}}),
                          ("bwrap", self.cfg(sandbox={"mode": "off"})), ("bwrap", {"harnesses": {"implement": "pi"}, "models": {"default": "deepseek/x"}}),
                          ("bare", self.cfg(session_isolation="bare")), ("MCP", self.cfg(mcp={"research": "x.json"})),
                          ("fallback", self.cfg(fallback_models={"default": ["deepseek/x"]})), ("fallback", self.cfg(fallback_models={"review": ["deepseek/x"]})),
                          ("`claude` harness", self.cfg(models={"default": "opus"})), ("`claude` harness", self.cfg(models={"default": "deepseek/x", "review": "anthropic/claude-opus-5-5"})),
                          ("cannot use", self.cfg(models={"default": "openai/gpt-9"})), ("cannot use", self.cfg(escalation={"implement": ["openai/gpt-9"]})),
                          ("holdout_arbiter", {**BWRAP, "models": {"default": "sonnet", "holdout_arbiter": "deepseek/x"}, "harnesses": {"holdout_arbiter": "pi"}, "model_weights": {"deepseek/x": 0.1},
                                               "escalation": {"implement": ["sonnet", "opus"]}}),   # the arbiter's second ask would take `opus`
                          ("cannot use", self.cfg(review_panel=True, review_panel_models={"bug-hunter": "openai/gpt-9"})),
                          ("[max_turns]", self.cfg(max_turns={"default": 9})), ("[max_completion_tokens]", self.cfg(harness="hermes", max_completion_tokens={"review": 9})),
                          ("no such provider", self.cfg(provider_urls={"acme": "https://x.example"})), ("https", self.cfg(provider_urls={"deepseek": "http://x.example/v1"})),
                          ("URL", self.cfg(provider_urls={"deepseek": "https://user:pw@x.example/v1"})), ("URL", self.cfg(provider_urls={"deepseek": 3}))):
            got = harnesses.check_config(cfg)
            self.assertIsNotNone(got, cfg)
            self.assertIn(word, got)

    def test_a_missing_key_is_named(self):
        cfg = self.cfg(models={"default": "deepseek/x", "review": "moonshot/kimi-k2.5"}, harnesses={"research": "claude"})
        self.assertIn("DEEPSEEK_API_KEY", harnesses.key_problem(cfg, {}))
        self.assertIn("MOONSHOT_API_KEY", harnesses.key_problem(cfg, {"DEEPSEEK_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}))
        self.assertIsNone(harnesses.key_problem(cfg, {"DEEPSEEK_API_KEY": "k", "KIMI_API_KEY": "k"}))
        self.assertIsNone(harnesses.key_problem({"models": {"default": "opus"}}, {}))

    def test_the_run_stops_before_its_first_session_without_the_key(self):
        from factory import graph, sessionrecords
        ctx = mock.Mock(cfg=self.cfg(timeouts_s={"default": 60}), session_sandbox=None)
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(graph.MachineStopped, "DEEPSEEK_API_KEY"):
            sessionrecords.preflight(ctx, "implement")

    def test_the_provider_that_refused_a_login_is_named_and_not_claude(self):
        from factory import sessionrecords
        self.assertIn("ZHIPU_API_KEY", sessionrecords.remedy("login", "zhipu/glm-5"))
        self.assertEqual(sessionrecords.remedy("login", "opus"), sessionrecords.FAULT_REMEDY["login"])

    def test_the_names_of_one_provider_have_one_address(self):
        mine = {"moonshot": "https://gw.example.com/v1"}
        self.assertEqual(harnesses.base_url("moonshotai", {"provider_urls": mine}), "https://gw.example.com/v1")
        self.assertIn("one provider", harnesses.check_config(self.cfg(provider_urls={**mine, "moonshotai": "https://other.example/v1"})))
        self.assertIsNone(harnesses.check_config(self.cfg(provider_urls={**mine, "moonshotai": mine["moonshot"]})))

    def test_an_address_that_a_session_with_an_allow_list_cannot_reach_is_refused(self):
        cfg = self.cfg(provider_urls={"deepseek": "http://127.0.0.1:8080/v1"})
        self.assertIsNone(harnesses.check_config(cfg))
        self.assertIn("egress", harnesses.check_config({**cfg, "sandbox": {**cfg["sandbox"], "egress": ["pypi.org"]}}))
        self.assertIn("IPv6", harnesses.check_config(self.cfg(provider_urls={"deepseek": "https://[::1]:9/v1"})))

    def test_one_address_is_added_to_an_allow_list(self):
        self.assertEqual(harnesses.egress_entry("deepseek/x"), "api.deepseek.com:443")
        self.assertEqual(harnesses.egress_entry("zhipu/glm-5", {"provider_urls": {"zhipu": "https://gw.example.com:8443/v4"}}), "gw.example.com:8443")

    def test_kimi_has_limits_and_the_operators_win(self):
        self.assertEqual(guards.limits_for("moonshot/kimi-k2.5", "implement"), guards.Limits(32768, 150))
        self.assertEqual(guards.limits_for("moonshot/kimi-k2.5", "review"), guards.Limits(16384, 60))
        self.assertEqual(guards.limits_for("moonshot/kimi-k2.5", "review", {"max_turns": {"default": 9}}), guards.Limits(16384, 9))
        self.assertEqual(guards.limits_for("deepseek/x", "review"), guards.Limits())


class CostTests(unittest.TestCase):
    def setUp(self):
        for name in ("_said", "_notes"):
            p = mock.patch.object(models, name, type(getattr(models, name))())
            p.start()
            self.addCleanup(p.stop)

    def test_reported_then_tokens_then_the_budget(self):
        used = {"tokens_in": 1_000_000, "tokens_out": 500_000}
        cost = harnesses.compute_cost
        self.assertEqual(cost(0.42, used, "deepseek/deepseek-v4-pro", 2.0, PRICED), (0.42, False))
        self.assertEqual(cost(0.0, used, "deepseek/deepseek-v4-pro", 5.0, PRICED), (2.0, False))
        self.assertEqual(cost(float("nan"), used, "deepseek/deepseek-v4-pro", 1.5, {}), (1.5, True))
        self.assertEqual(cost(0.0, used, "deepseek/deepseek-v4-pro", 1.5, {}), (1.5, True))
        self.assertEqual(len(models._notes), 1)   # said once

    def test_an_overspent_budget_is_charged_as_spent(self):
        self.assertEqual(harnesses.compute_cost(3.5, {}, "deepseek/x", 1.0, {}), (3.5, False))
        self.assertEqual(harnesses.compute_cost(0, {"tokens_out": 2_000_000}, "deepseek/deepseek-v4-pro", 1.0, PRICED), (4.0, False))
        from factory import sessionrecords
        self.assertEqual(sessionrecords.spent(3.5, 1.0, capped=False), 3.5)
        self.assertEqual(sessionrecords.spent(3.5, 1.0), 1.0)
        self.assertEqual(sessionrecords.spent(float("inf"), 1.0, capped=False), 1.0)


class StreamTests(unittest.TestCase):
    """What the real CLIs wrote."""
    CODES = {"refused": {"pi": 0, "opencode": 1, "hermes": 1}, "limited": {"pi": 0, "hermes": 1}, "length": {"pi": 0, "opencode": 1, "hermes": 1}}

    def test_an_answer_after_a_tool_call(self):
        for cli in ("pi", "opencode", "hermes"):
            res = read(cli, "tool", schema=sessiontools.DONE, cfg=PRICED)
            self.assertTrue(res.ok, res)
            self.assertEqual(res.structured, {"summary": "all done"})   # and not what was said before the tool call
            self.assertEqual((res.meta["tokens_in"], res.meta["tokens_out"], res.meta["cache_read"]), (1600, 200, 400))
            self.assertGreater(res.cost_usd, 0)
            self.assertLess(res.cost_usd, 0.01)

    def test_a_cut_off_stream_is_never_an_answer(self):
        for cli in ("pi", "opencode", "hermes"):
            lines = (FIXTURES / f"{cli}-tool.jsonl").read_text().splitlines()
            for n in range(len(lines)):
                res = read(cli, "\n".join(lines[:n]), schema=sessiontools.DONE, cfg=PRICED)
                self.assertFalse(res.ok, (cli, n))
                self.assertEqual(res.raw_text, "", (cli, n))   # no repair turn makes one of it either
                if lines[:n] and not (cli == "opencode" and "step_finish" in lines[n - 1]):
                    self.assertTrue(res.infra or cli == "opencode", (cli, n, res))

    def test_a_good_stream_with_a_failed_process_is_not_an_answer(self):
        for cli in ("pi", "opencode", "hermes"):
            self.assertFalse(read(cli, "tool", 1, schema=sessiontools.DONE).ok, cli)
            self.assertFalse(read(cli, "tool", -9, schema=sessiontools.DONE).ok, cli)

    def test_refusals(self):
        for name, fault, infra in (("refused", "login", False), ("limited", "limit", True)):
            for cli, code in self.CODES[name].items():
                res = read(cli, name, code)
                self.assertEqual((res.ok, res.fault, res.infra, res.cost_usd), (False, fault, infra, 0.0), (cli, res))

    def test_an_answer_cut_at_the_output_limit(self):
        for cli, code in self.CODES["length"].items():
            res = read(cli, "length", code)
            self.assertFalse(res.ok, cli)
            self.assertGreater(res.cost_usd, 0, cli)

    def test_no_credit_answered_as_a_rate_limit_is_not_waited_out(self):
        stream = (FIXTURES / "pi-refused.jsonl").read_text().replace("401", "429").replace("invalid api key", "Insufficient balance or no resource package")
        res = read("pi", stream)
        self.assertEqual((res.fault, res.infra), ("credit", False), res)

    def test_a_blank_answer_is_an_infrastructure_fault(self):
        stream = (FIXTURES / "pi-tool.jsonl").read_text().replace('{\\"summary\\": \\"all done\\"}', " \\n ")
        res = read("pi", stream, cfg=PRICED)
        self.assertEqual((res.ok, res.infra), (False, True), res)
        self.assertIn("empty", res.error)

    def test_an_answer_that_does_not_match_goes_to_the_repair_turn(self):
        for cli in ("pi", "opencode", "hermes"):
            res = read(cli, "tool", schema=sessiontools.REVIEW)
            self.assertEqual((res.ok, res.ran, res.infra, res.raw_text.strip()), (False, True, False, '{"summary": "all done"}'))

    def test_the_memory_ceiling_is_the_attempts_failure(self):
        with mock.patch.object(sandbox, "memory_note", return_value="over the ceiling"):
            res = read("pi", "", 137, stderr="x")
        self.assertEqual((res.ok, res.infra), (False, False))
        self.assertIn("over the ceiling", res.error)

    def test_a_timeout_is_charged_at_least_the_budget_unless_the_api_refused_all_along(self):
        s = spec(cfg=PRICED)
        pi, oc = harnesses.get("pi"), harnesses.get("opencode")
        res = pi.timed_out((FIXTURES / "pi-tool.jsonl").read_text(), 2.0, "timed out", spec=s, state=Path("/x"))
        self.assertEqual((res.ok, res.infra, res.fault, res.cost_usd), (False, True, "", 2.0))
        retry = json.dumps({"type": "retry", "error": {"type": "provider.rate-limit", "message": "slow down", "status": 429, "retryAfterMs": 300000},
                            "nextRetryAt": int((time.time() + 200) * 1000)})
        res = oc.timed_out(retry, 2.0, "timed out", spec=s, state=Path("/x"))
        self.assertEqual((res.fault, res.cost_usd, res.retry_after_s), ("limit", 0.0, 300.0))
        res = oc.timed_out((FIXTURES / "opencode-tool.jsonl").read_text() + retry, 2.0, "timed out", spec=s, state=Path("/x"))   # after work was done: waited out too, and charged
        self.assertEqual((res.fault, res.cost_usd, res.retry_after_s), ("limit", 2.0, 300.0))

    def test_a_refusal_that_was_tried_again_since_is_not_why_a_session_hung(self):
        """Else a hanging test after one 429 is a usage limit: waited out for nothing, charged nothing, and with no bound on how often."""
        s = spec(cfg=PRICED)
        retry = json.dumps({"type": "retry", "nextRetryAt": int((time.time() - 1700) * 1000), "error": {"type": "provider.rate-limit", "message": "slow down", "status": 429, "retryAfterMs": 1000}})
        lines = (FIXTURES / "pi-limited.jsonl").read_text() + "\n" + json.dumps({"type": "message_start", "message": {"role": "assistant", "content": []}})
        for cli, text in (("opencode", retry), ("pi", lines)):
            res = harnesses.get(cli).timed_out(text, 2.0, "timed out", spec=s, state=Path("/x"))
            self.assertEqual((res.ok, res.infra, res.fault, res.cost_usd), (False, True, "", 2.0), cli)

    def test_a_refusal_of_the_account_is_told_from_a_refused_text(self):
        for status, words, want in ((403, "insufficient credit", "credit"), (403, "Forbidden", "login"), (403, "your input was flagged by moderation", ""), (400, "Insufficient Balance", "credit"),
                                    (404, "model not found", ""), (400, "bad request", "")):
            self.assertEqual(harnesses.base.fault_of(harnesses.Outcome(error=words, status=status))[0], want, (status, words))

    def test_a_session_that_was_killed_is_charged_its_budget(self):
        text = (FIXTURES / "opencode-tool.jsonl").read_text()
        for code in (137, -9):
            res = harnesses.get("opencode").finished(text, code, 2.0, stderr="", spec=spec(cfg=PRICED), state=Path("/x"))
            self.assertEqual((res.ok, res.cost_usd), (False, 2.0), code)

    def test_a_line_separator_inside_an_answer_does_not_cut_it(self):
        one = {"type": "text", "part": {"text": "a\u2028b\u0085c"}}
        self.assertEqual(list(harnesses.base.events(json.dumps(one, ensure_ascii=False) + "\r\n" + json.dumps({"n": 1}))), [one, {"n": 1}])
        self.assertEqual(harnesses.base.safe_float(10 ** 400), 0.0)

    def test_malformed_numbers_and_shapes_are_not_believed(self):
        for cli in ("pi", "opencode", "hermes"):
            text = (FIXTURES / f"{cli}-tool.jsonl").read_text()
            for bad in ('"x"', "null", "[]", "-5", "1e999", "true"):
                res = read(cli, re.sub(r'"(usage|tokens|cost|cache|part|message|content)": ?[{\[0-9]', lambda m, bad=bad: f'"{m[1]}":{bad},"was_{m[1]}":' + m[0][-1], text), cfg=PRICED)
                self.assertGreaterEqual(res.cost_usd, 0)
                self.assertTrue(math.isfinite(res.cost_usd))

    def test_hermes_usage_file_is_read_with_care(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hermes"
            home.mkdir()
            usage = home / "usage.json"
            usage.write_text(json.dumps({"estimated_cost_usd": 0.7, "api_calls": 3, "model": "deepseek-flash"}))
            res = read("hermes", "tool", state=Path(d))
            self.assertEqual((res.cost_usd, res.models, res.meta["turns"]), (0.7, ("deepseek/deepseek-flash",), 3))
            res = read("hermes", "tool", state=Path(d), cfg=PRICED)   # the session can write that file: at a known price the stream's tokens are what counts
            self.assertAlmostEqual(res.cost_usd, 0.0024)
            usage.unlink()
            os.mkfifo(usage)
            self.assertTrue(read("hermes", "tool", state=Path(d)).ok)   # and is not waited on
            usage.unlink()
            usage.symlink_to("/etc/hostname")
            self.assertTrue(read("hermes", "tool", state=Path(d)).ok)


class LaunchTests(unittest.TestCase):
    """What each adapter asks of an installation; a fake one, so no CLI is needed."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name).resolve() / "home"
        self.state = Path(d.name) / "state"
        self.state.mkdir()
        release = self.home / ".pi/agent/install/releases/9.9/node_modules"
        for f in (release / "pi/cli.js", self.home / ".pi/agent/bin/pi", self.home / ".opencode/bin/opencode", self.home / ".hermes/hermes-agent/.hermes/bin/hermes",
                  self.home / ".node/bin/node"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"\x7fELF")
            f.chmod(0o755)
        (release / ".bin").mkdir()
        (release / ".bin/pi").symlink_to("../pi/cli.js")
        (self.home / ".pi/agent/install/current-version").write_text("9.9\n")
        for rel in ("tools", "installs"):
            (self.home / ".hermes" / rel).mkdir()
        for p in (mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.home / ".node/bin")}),):
            p.start()
            self.addCleanup(p.stop)

    def launch(self, cli, **kw):
        state = Path(tempfile.mkdtemp(dir=self.state))
        return harnesses.get(cli).launch(spec(**kw), state, "the-key"), state

    def test_one_key_under_the_name_the_cli_reads(self):
        for cli in ("pi", "opencode", "hermes"):
            for model in ("deepseek/x", "moonshot/kimi-k2.5", "zhipu/glm-5", "zai/glm-5", "openrouter/a/b"):
                got, state = self.launch(cli, model=model)
                name = harnesses.PROVIDERS[model.split("/")[0]].cli[cli][1]
                self.assertEqual([k for k, v in got.env.items() if v == "the-key"], [name])
                self.assertNotIn("the-key", " ".join(got.cmd) + "".join(f.read_text() for f in state.rglob("*") if f.is_file()))

    def test_only_the_program_is_shown_and_never_the_login_beside_it(self):
        for cli, private in (("pi", ".pi/agent"), ("opencode", ".opencode"), ("hermes", ".hermes")):
            got, _ = self.launch(cli)
            shown = {p.resolve() for p in (*got.runtime, *got.overlays)}
            self.assertTrue(shown)
            for p in (self.home, self.home / private, self.home / ".pi", self.home / ".config"):
                self.assertNotIn(p.resolve(), shown)
            self.assertIn(private, [rel for _, rel in got.state])   # a fresh directory stands at the CLI's own place

    def test_no_invented_variable_and_no_prompt_on_the_command_line(self):
        for cli in ("pi", "opencode", "hermes"):
            got, _ = self.launch(cli)
            for k in got.env:
                self.assertNotRegex(k, "PERMISSION|MAX_|ZHIPU_CLEAR")
            self.assertNotIn("-z", got.cmd)

    def test_opencode_allows_by_name_only(self):
        for tools, want in ((("Read",), {"read", "glob", "grep"}), (("Read", "Bash"), {"read", "glob", "grep", "shell"}), ((), set())):
            got, _ = self.launch("opencode", tools=tools)
            rules = json.loads(got.env["OPENCODE_CONFIG_CONTENT"])["agents"]["factory"]["permissions"]
            self.assertEqual(rules[0], {"action": "*", "resource": "*", "effect": "deny"})
            self.assertEqual({r["action"] for r in rules if r["effect"] == "allow"}, want)

    def test_a_cli_that_is_not_there_stops_the_run(self):
        shutil.rmtree(self.home)
        self.home.mkdir()
        for cli in ("pi", "opencode", "hermes"):
            with self.assertRaisesRegex(harnesses.Unavailable, cli):
                self.launch(cli)

    def test_a_wrapper_script_is_not_taken_for_opencode(self):
        (self.home / ".opencode/bin/opencode").write_text("#!/bin/sh\n")
        with self.assertRaisesRegex(harnesses.Unavailable, "does not know"):
            self.launch("opencode")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.ws = self.dir / "ws"
        self.ws.mkdir()
        self.policy = sandbox.Policy(home=self.dir / "state/home", home_readable=(), deny_read=(), writable=(), network=True)
        self.seen = []
        self.results = []

        def launch(spec, state, key):
            (state / "conf").mkdir()
            return harnesses.Launch(["the-cli"], {"DEEPSEEK_API_KEY": key}, state=((state / "conf", ".pi/agent"),), runtime=())

        def run(cmd, prompt, **kw):
            self.assertTrue(all(src.is_dir() for src, _ in kw["sandbox"].session_state))
            self.seen.append({"cmd": cmd, "prompt": prompt, **kw})
            return self.results.pop(0)
        for p in (mock.patch.object(harnesses.get("pi"), "launch", side_effect=launch), mock.patch.object(llm, "_run", side_effect=run),
                  mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "k1", "MOONSHOT_API_KEY": "k2", "ANTHROPIC_API_KEY": "k3", "HERMES_X": "1", "CLAUDE_CODE_USER_EMAIL": "someone"})):
            p.start()
            self.addCleanup(p.stop)

    def run_(self, *results, policy=None, tools=("Read", "Write"), model="deepseek/x", budget=1.0, **kw):
        self.results = list(results)
        return llm.claude_runner("Do it", model=model, schema=sessiontools.DONE, tools=list(tools), allowed=[], cwd=self.ws, timeout=600, budget=budget,
                                 log_path=self.dir / "001.json", sandbox=policy or self.policy, harness="pi", **kw)

    GOOD = llm.LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.05, ran=True)
    BAD = llm.LLMResult(ok=False, error="no JSON", cost_usd=0.2, ran=True, raw_text="I finished", meta={"tokens_in": 5})

    def test_no_sandbox_or_no_key_starts_nothing(self):
        from factory import graph
        with self.assertRaisesRegex(graph.MachineStopped, "bwrap"):
            llm.claude_runner("x", model="deepseek/x", schema=None, tools=[], allowed=[], cwd=self.ws, timeout=6, budget=1.0, log_path=self.dir / "l", harness="pi")
        for model in ("opus", "openai/gpt-9", "nonsense"):
            with self.assertRaisesRegex(graph.MachineStopped, "cannot use"):
                self.run_(model=model)
        with self.assertRaisesRegex(graph.MachineStopped, "ZHIPU_API_KEY"):
            self.run_(model="zhipu/glm-5")
        self.assertEqual(self.seen, [])

    def test_the_environment_of_a_session(self):
        self.run_(self.GOOD)
        env = self.seen[0]["env"]
        self.assertEqual(env["DEEPSEEK_API_KEY"], "k1")
        for name in ("MOONSHOT_API_KEY", "ANTHROPIC_API_KEY", "HERMES_X", "CLAUDE_CODE_USER_EMAIL"):
            self.assertNotIn(name, env)

    def test_a_session_that_may_not_write_has_a_read_only_workspace(self):
        for tools, ro in ((("Read",), True), (("Read", "Bash"), True), ((), True), (("Read", "Write"), False), (("Read", "Write", "Bash"), False)):
            self.run_(self.GOOD, tools=tools)
            self.assertIs(self.seen[-1]["sandbox"].workspace_ro, ro, tools)
        self.run_(self.GOOD, tools=("Read", "Bash"), policy=dataclasses.replace(self.policy, ephemeral=True))
        self.assertFalse(self.seen[-1]["sandbox"].workspace_ro)   # its writes die with it: a review may run its tests there

    def test_the_repair_turn(self):
        res = self.run_(self.BAD, self.GOOD)
        self.assertTrue(res.ok)
        self.assertAlmostEqual(res.cost_usd, 0.25)
        first, second = self.seen
        self.assertIn("I finished", second["prompt"])
        self.assertTrue(second["sandbox"].workspace_ro)
        self.assertNotEqual(first["sandbox"].session_state[0][0], second["sandbox"].session_state[0][0])   # its own state
        self.assertAlmostEqual(second["budget"], 0.8)
        self.assertEqual([c.args[0].tools for c in harnesses.get("pi").launch.call_args_list], [["Read", "Write"], []])
        self.assertEqual(sorted(p.name for p in (self.dir / "state").iterdir()), ["home"])   # nothing stays

    def test_a_limit_met_by_the_repair_turn_is_waited_out(self):
        res = self.run_(self.BAD, llm.LLMResult(ok=False, error="limit", fault="limit", infra=True, retry_after_s=30.0))
        self.assertEqual((res.ok, res.fault, res.infra, res.retry_after_s, res.cost_usd), (False, "limit", True, 30.0, 0.2))

    def test_a_repair_turn_that_the_machine_refuses_does_not_lose_what_the_first_one_cost(self):
        from factory import sandbox as sb
        real, n = llm._other_session, []

        def second_fails(*a, **kw):
            n.append(1)
            if len(n) == 2:
                raise sb.EnvironmentFailed("the egress relay could not be started")
            return real(*a, **kw)
        with mock.patch.object(llm, "_other_session", second_fails):
            res = self.run_(self.BAD)
        self.assertEqual((res.ok, res.cost_usd, res.raw_text), (False, 0.2, ""))
        self.assertIn("relay", res.error)

    def test_both_turns_are_charged_in_full_and_there_are_only_two(self):
        res = self.run_(dataclasses.replace(self.BAD, cost_usd=0.9), dataclasses.replace(self.BAD, cost_usd=0.6))
        self.assertAlmostEqual(res.cost_usd, 1.5)   # more than the budget of 1.0, and said so
        self.assertEqual(len(self.seen), 2)
        self.run_(dataclasses.replace(self.BAD, cost_usd=0.99))
        self.assertEqual(len(self.seen), 3)   # nothing left: no repair turn

    def test_the_provider_joins_an_allow_list_and_never_makes_one(self):
        from factory import egress
        self.run_(self.GOOD)
        self.assertEqual(self.seen[0]["sandbox"].egress, ())
        began = []
        with mock.patch.object(egress, "begin", side_effect=lambda p, c: (began.append(p) or mock.Mock(stop=lambda: None), p, egress.launcher(c))):
            self.run_(self.BAD, self.GOOD, policy=dataclasses.replace(self.policy, egress=("pypi.org",)))
        self.assertEqual([p.egress for p in began], [("pypi.org", "api.deepseek.com:443")] * 2)
        self.assertIn("launch", self.seen[-1]["cmd"])

    def test_claude_code_is_given_none_of_it(self):
        with mock.patch.object(sandbox, "prepare_session_home", return_value=self.dir / "cfg"), mock.patch.object(sandbox, "clear_session_home"):
            self.results = [self.GOOD]
            llm.claude_runner("x", model="opus", schema=None, tools=["Read"], allowed=[], cwd=self.ws, timeout=6, budget=1.0, log_path=self.dir / "l", sandbox=self.policy)
        got = self.seen[-1]
        self.assertEqual((got["sandbox"].workspace_ro, got["sandbox"].session_state, got["sandbox"].egress), (False, (), ()))
        self.assertEqual(got["cmd"][0], "claude")
        self.assertNotIn("DEEPSEEK_API_KEY", got["env"])

    def test_the_sandbox_binds_the_state_and_the_read_only_workspace(self):
        state = self.dir / "s"
        state.mkdir()
        p = dataclasses.replace(self.policy, session_state=((state, ".pi/agent"),), workspace_ro=True)
        p.home.mkdir(parents=True)
        argv = " ".join(sandbox.wrap(["true"], policy=p, cwd=self.ws))
        self.assertIn(f"--bind {state} {Path.home()}/.pi/agent", argv)
        self.assertIn(f"--ro-bind {self.ws} {self.ws}", argv)
        self.assertNotIn(f"--bind {self.ws} {self.ws}", argv.replace("--ro-bind", ""))

    def test_the_root_of_the_home_keeps_no_other_clis_state(self):
        home = self.dir / "h"
        for rel in (".pi/agent", ".hermes", ".opencode", ".claude"):
            (home / rel).mkdir(parents=True)
        sandbox.clear_instruction_files(home, self.ws)
        self.assertEqual([p.name for p in home.iterdir()], [".claude"])


class PanelTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.ws = Path(d.name)
        (self.ws / "logs").mkdir()
        self.calls, self.said = [], []

    def review(self, answer, *, spent=0.0, harness="claude", model="opus", sandbox=None):
        def runner(prompt, **kw):
            self.calls.append((prompt, kw))
            if "angle" in (kw["schema"] or {}).get("properties", {}):
                return answer(kw)
            return llm.LLMResult(ok=True, structured={"verdict": "ship", "summary": "ok", "findings": []}, cost_usd=0.1)
        root = Path(__file__).resolve().parent.parent
        cfg = {"review_panel": True, "harness": harness, "models": {"default": model}, "effort": {"default": None}, "timeouts_s": {"default": 120},
               "node_budget_usd": {"default": 2.0}, "total_budget_usd": 1.0, "session_isolation": "project", "mcp": {}}
        ctx = mock.Mock(cfg=cfg, ws=self.ws, llm=runner, prompts=root / "prompts", plugin=root / "plugin", plugin_stack=None, log_dir=self.ws / "logs", _confine=self.ws,
                        session_sandbox=sandbox, host_path_first=None, host_env=None, log=self.said.append, event=None)
        self.state = {"idea": "demo", "steps": 1, "last_error": {}, "cost_usd": spent}
        names = ("baseline", "gate", "issue_report", "scope", "holdout_report", "conflict_report", "followups", "frozen_cases", "leftovers", "stack_facts", "change_review")
        return nodes.review_call(ctx, self.state, None, self.ws, "review", {"type": "object"}, **dict.fromkeys(names, ""))

    def test_a_failed_panelist_is_said_and_charged(self):
        self.review(lambda kw: llm.LLMResult(ok=False, error="the API refused the login", cost_usd=0.05) if "bug-hunter" in kw["log_path"].name
                    else llm.LLMResult(ok=True, structured={"summary": "fine", "findings": []}, cost_usd=0.05))
        self.assertAlmostEqual(self.state["cost_by_node"]["review_panel"], 0.15)
        self.assertTrue([s for s in self.said if "bug-hunter" in s and "refused the login" in s], self.said)

    def test_the_panel_shares_what_is_left(self):
        self.review(lambda kw: llm.LLMResult(ok=True, structured={"summary": "x", "findings": []}, cost_usd=0.0), spent=0.2)
        budgets = [kw["budget"] for _, kw in self.calls[:3]]
        self.assertEqual(len(self.calls), 4)
        self.assertLessEqual(sum(budgets), 0.6 + 1e-9)

    def test_what_a_killed_panel_left_is_removed_before_the_next_one(self):
        from factory import export
        from factory import sandbox as sb
        left = self.ws / "state" / ".panel-1-bug-hunter" / "home"
        left.mkdir(parents=True)
        (left / "login").write_text("x")
        policy = sb.Policy(home=self.ws / "state" / "home", home_readable=(), deny_read=(), writable=(), network=True)
        seen = []

        def answer(kw):
            seen.append(left.exists())
            return llm.LLMResult(ok=True, structured={"summary": "x", "findings": []}, cost_usd=0.0)
        with mock.patch.object(export, "view", lambda p, ws: p):
            self.review(answer, sandbox=policy)
        self.assertEqual(seen, [False] * 3)

    def test_with_little_left_there_is_no_panel(self):
        self.review(lambda kw: self.fail("a panelist ran"), spent=0.7)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue([s for s in self.said if "panel skipped" in s])

    def test_a_panelist_without_a_sandbox_has_no_shell(self):
        self.review(lambda kw: llm.LLMResult(ok=True, structured={"summary": "x", "findings": []}, cost_usd=0.0))
        for _, kw in self.calls[:3]:
            self.assertNotIn("Bash", kw["tools"])

    def test_what_stops_the_machine_stops_the_run_and_the_others_are_charged(self):
        from factory import graph

        def answer(kw):
            if "bug-hunter" in kw["log_path"].name:
                raise graph.MachineStopped("no key")
            return llm.LLMResult(ok=True, structured={"summary": "x", "findings": []}, cost_usd=0.05)
        with self.assertRaisesRegex(graph.MachineStopped, "no key"):
            self.review(answer)
        self.assertAlmostEqual(self.state["cost_usd"], 0.10)


class SandboxLoginAndLimitsTests(unittest.TestCase):
    def test_prepare_session_home_skips_claude_login_for_other_harnesses(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"
            missing_creds = Path(d) / "does-not-exist.json"
            cfg_dir = sandbox.prepare_session_home(home, {}, real=missing_creds, require_claude_login=False)
            self.assertTrue((cfg_dir / ".claude").is_dir())
            self.assertFalse((cfg_dir / ".claude" / ".credentials.json").exists())
            sandbox.clear_session_home(cfg_dir)

    def test_check_login_skips_when_no_claude_harness(self):
        ctx = mock.Mock(cfg={"sandbox": {"mode": "bwrap"}, "harness": "opencode"})
        with mock.patch.object(sandbox, "login_problem") as lp:
            cli_mod.check_login(ctx, {})
        lp.assert_not_called()

    def test_limits_wait_out_uses_retry_after_without_probing(self):
        slept = []
        now = [1000.0]

        def fake_sleep(s):
            slept.append(s)
            now[0] += s

        ctx = mock.Mock(cfg={"usage_limit_wait_s": 600, "total_budget_usd": 10.0},
                        sleep=fake_sleep, clock=lambda: now[0], log=lambda *a: None,
                        checkpoint=lambda s: None, probe_limit=mock.Mock(), session_sandbox=None, event=None)
        state = {"cost_usd": 0.0}
        outcome, why = limits.wait_out(ctx, state, "implement", fresh=True, model="zhipu/glm-5", retry_after_s=90.0)
        self.assertEqual((outcome, why), ("retry", ""))
        ctx.probe_limit.assert_not_called()
        self.assertGreaterEqual(sum(slept), 90.0)


class SkillsAndPanelTests(unittest.TestCase):
    def test_inline_skills_noop_for_claude_and_inlines_for_others(self):
        plugin_dir = Path(__file__).resolve().parent.parent / "plugin"
        prompt = "Before changing any code, load the skill `factory:diagnose` and follow it."
        self.assertEqual(skills.inline_skills(prompt, plugin_dir, supports_plugins=True), prompt)
        inlined = skills.inline_skills(prompt, plugin_dir, supports_plugins=False)
        self.assertIn("## Inlined Skill Guidance", inlined)
        self.assertIn("### Guidance: diagnose", inlined)
        self.assertIn("### Guidance: tdd", inlined)

    def test_run_review_panel_parallel_and_isolated_errors(self):
        plugin_dir = Path(__file__).resolve().parent.parent / "plugin"

        def runner(name: str, text: str) -> dict:
            if name == "bug-hunter":
                raise RuntimeError("transient panel error")
            return {"summary": f"{name} checked", "findings": [f"{name}: issue at foo.py:10"]}

        reports = skills.run_review_panel(runner, plugin_dir, context_block="diff here")
        self.assertEqual(set(reports.keys()), {"spec-checker", "bug-hunter", "shortcut-hunter"})
        self.assertIn("panelist failed: RuntimeError", reports["bug-hunter"]["summary"])
        rendered = skills.format_panel_reports(reports)
        self.assertIn("spec-checker: issue at foo.py:10", rendered)
        self.assertIn("shortcut-hunter: issue at foo.py:10", rendered)


class CycleHardeningTests(unittest.TestCase):
    def test_safe_int_float_and_retry_after(self):
        from factory.harnesses import base as h_base
        self.assertEqual(h_base.safe_int(True), 0)
        self.assertEqual(h_base.safe_int(42), 42)
        self.assertEqual(h_base.safe_int("42"), 0)
        self.assertEqual(h_base.safe_int("nan"), 0)
        self.assertEqual(h_base.safe_float(float("nan")), 0.0)
        self.assertEqual(h_base.safe_float(float("inf")), 0.0)
        self.assertEqual(h_base.safe_float(True), 0.0)
        self.assertAlmostEqual(h_base.safe_float(1.25), 1.25)
        self.assertEqual(harnesses.parse_retry_after("rate limited, retry in 30s please"), 30.0)
        self.assertEqual(harnesses.parse_retry_after("please try again in 12 seconds"), 12.0)

    def test_extract_json_rejects_malformed_outer_and_parses_single_line_fence(self):
        from factory.harnesses import schema as h_schema
        # Must NOT extract inner {"inner": 1} from malformed outer JSON
        self.assertIsNone(h_schema.extract_json('{"outer": {"inner": 1} trailing_garbage}'))
        # Single-line fence should work
        self.assertEqual(h_schema.extract_json('```json {"ok": true} ```'), {"ok": True})

    def test_sandbox_ca_cert_bound_on_network_or_egress_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            cert = Path(d) / "proxy.pem"
            cert.write_text("-----BEGIN CERTIFICATE-----\nFAKE\n-----END CERTIFICATE-----\n")
            ws = Path(d) / "ws"
            ws.mkdir()
            base_kw = {"home": None, "home_readable": (), "deny_read": (), "writable": ()}
            # Networked policy binds CA cert and sets env vars
            p_net = sandbox.Policy(**base_kw, network=True, ca_cert_file=cert)
            argv = sandbox.wrap(["echo", "hi"], policy=p_net, cwd=ws)
            self.assertIn(sandbox.CA_CERT_INSIDE, argv)
            env_net = sandbox.env(p_net, {})
            self.assertEqual(env_net["SSL_CERT_FILE"], sandbox.CA_CERT_INSIDE)
            self.assertEqual(env_net["GIT_SSL_CAINFO"], sandbox.CA_CERT_INSIDE)
            # Egress policy (network=False, egress=True) also binds CA cert
            p_eg = sandbox.Policy(**base_kw, network=False, egress=("api.deepseek.com",), ca_cert_file=cert)
            self.assertIn(sandbox.CA_CERT_INSIDE, sandbox.wrap(["echo", "hi"], policy=p_eg, cwd=ws))
            self.assertEqual(sandbox.env(p_eg, {})["SSL_CERT_FILE"], sandbox.CA_CERT_INSIDE)
            # Offline policy does NOT bind CA cert
            p_off = sandbox.Policy(**base_kw, network=False, ca_cert_file=cert)
            self.assertNotIn(sandbox.CA_CERT_INSIDE, sandbox.wrap(["echo", "hi"], policy=p_off, cwd=ws))
            self.assertNotIn("SSL_CERT_FILE", sandbox.env(p_off, {}))
            # Missing CA cert fails closed
            p_missing = sandbox.Policy(**base_kw, network=True, ca_cert_file=Path(d) / "nope.pem")
            with self.assertRaises(ValueError):
                sandbox.wrap(["echo", "hi"], policy=p_missing, cwd=ws)

if __name__ == "__main__":
    unittest.main()
