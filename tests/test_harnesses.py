"""Tests for Phase 3C-3F: multi-harness adapters, schema validation/repair, cost accounting, model guards, and skill/panel decoupling."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import cli, harnesses, limits, llm, sandbox, sessiontools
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

    def test_any_uses_claude(self):
        self.assertTrue(harnesses.any_uses_claude({}))
        self.assertFalse(harnesses.any_uses_claude({"harness": "opencode"}))
        self.assertTrue(harnesses.any_uses_claude({"harness": "opencode", "harnesses": {"review": "claude"}}))

    def test_check_config_validation(self):
        self.assertIsNone(harnesses.check_config({"harness": "pi", "harnesses": {"implement": "hermes"},
                                                  "max_completion_tokens": {"implement": 16384}, "max_turns": {"default": 80}}))
        self.assertIsNotNone(harnesses.check_config({"harness": "bogus"}))
        self.assertIsNotNone(harnesses.check_config({"harnesses": {"implement": "bogus"}}))
        self.assertIsNotNone(harnesses.check_config({"max_completion_tokens": {"implement": 0}}))
        self.assertIsNotNone(harnesses.check_config({"max_turns": {"implement": True}}))

    def test_capability_profiles_and_env_keep(self):
        self.assertEqual(harnesses.capability_profile([]), "none")
        self.assertEqual(harnesses.capability_profile(["Read", "Glob"]), "read_only")
        self.assertEqual(harnesses.capability_profile(["Read", "Write"]), "plan_write")
        self.assertEqual(harnesses.capability_profile(["Read", "Bash"]), "review_exec")
        self.assertEqual(harnesses.capability_profile(["Read", "Write", "Bash"]), "code_exec")
        self.assertIn("DEEPSEEK_API_KEY", harnesses.env_keep_for("opencode", "deepseek/deepseek-reasoner"))
        self.assertIn("MOONSHOT_API_KEY", harnesses.env_keep_for("pi", "moonshot/kimi-k2.5"))
        self.assertIn("ZHIPU_API_KEY", harnesses.env_keep_for("hermes", "zhipu/glm-5"))
        self.assertIn("api.deepseek.com", harnesses.egress_hosts_for("deepseek/deepseek-chat"))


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

    def test_hybrid_compute_cost(self):
        cfg = {"model_prices": {"deepseek/deepseek-chat": {"input": 0.27, "output": 1.10, "cache_read": 0.07}}}
        cost, fb = harnesses.compute_cost(0.42, {}, "deepseek/deepseek-chat", 2.0, cfg)
        self.assertEqual((cost, fb), (0.42, False))
        # Reported 0 -> compute from tokens * price table
        meta = {"tokens_in": 1_000_000, "tokens_out": 500_000, "cache_read": 0, "cache_write": 0}
        cost2, fb2 = harnesses.compute_cost(0.0, meta, "deepseek/deepseek-chat", 5.0, cfg)
        self.assertFalse(fb2)
        self.assertAlmostEqual(cost2, 0.82, places=4)
        # No reported cost and no price table -> conservative fallback to budget
        cost3, fb3 = harnesses.compute_cost(0.0, meta, "deepseek/deepseek-chat", 1.5, {})
        self.assertEqual((cost3, fb3), (1.5, True))


class ModelGuardsTests(unittest.TestCase):
    def test_deepseek_kimi_glm_guards(self):
        ds = guards.for_model("deepseek/deepseek-reasoner", "implement")
        self.assertTrue(ds.retry_empty_json)
        self.assertTrue(ds.no_thinking_with_json_object)
        self.assertTrue(guards.is_empty_json_glitch("   \n  ", "stop", ds))
        self.assertFalse(guards.is_empty_json_glitch('{"ok": true}', "stop", ds))

        kimi_plan = guards.for_model("moonshot/kimi-k2.5", "review")
        kimi_code = guards.for_model("moonshot/kimi-k2.5", "implement")
        self.assertTrue(kimi_plan.temperature_lock)
        self.assertEqual(kimi_plan.max_completion_tokens, guards.KIMI_DEFAULT_MAX_TOKENS_PLAN)
        self.assertEqual(kimi_code.max_completion_tokens, guards.KIMI_DEFAULT_MAX_TOKENS_CODE)
        self.assertEqual(kimi_code.max_turns, guards.KIMI_DEFAULT_MAX_TURNS_CODE)

        glm = guards.for_model("zhipu/glm-5", "implement")
        self.assertIs(glm.clear_thinking, False)
        self.assertTrue(glm.tool_stream)
        self.assertTrue(glm.no_tools_with_json_object)


class AdapterBehaviorTests(unittest.TestCase):
    def _spec(self, model="deepseek/deepseek-chat", tools=None, schema=None, **kw):
        return harnesses.SessionSpec(
            model=model, effort=kw.get("effort"), schema=schema,
            tools=list(tools) if tools is not None else ["Read", "Write", "Bash"],
            allowed=kw.get("allowed", []), budget=kw.get("budget", 2.0),
            node=kw.get("node", "implement"), cfg=kw.get("cfg"), usage_file=kw.get("usage_file"),
        )

    def test_opencode_cmd_env_and_parse(self):
        h = harnesses.get("opencode")
        spec = self._spec("moonshot/kimi-k2.5", effort="high", schema=sessiontools.DONE)
        cmd = h.build_cmd(spec)
        self.assertEqual(cmd[:5], ["opencode", "run", "--standalone", "--format", "json"])
        self.assertIn("moonshot/kimi-k2.5#high", cmd)
        env = h.extra_env(spec)
        self.assertIn("OPENCODE_PERMISSION", env)
        self.assertEqual(env["OPENCODE_MAX_OUTPUT_TOKENS"], str(guards.KIMI_DEFAULT_MAX_TOKENS_CODE))

        ndjson = "\n".join([
            json.dumps({"type": "text", "part": {"text": '```json\n{"summary": "built"}\n```'}}),
            json.dumps({"type": "step_finish", "part": {"reason": "stop", "cost": 0.12, "model": "moonshot/kimi-k2.5",
                                                        "tokens": {"input": 1000, "output": 200, "cache": {"read": 50, "write": 0}}}}),
        ])
        res = h.parse_output(ndjson, 0, 2.0, spec=spec)
        self.assertTrue(res.ok)
        self.assertEqual(res.structured, {"summary": "built"})
        self.assertAlmostEqual(res.cost_usd, 0.12)
        self.assertEqual(res.meta["tokens_in"], 1000)

    def test_opencode_rate_limit_retry_after(self):
        h = harnesses.get("opencode")
        spec = self._spec("zhipu/glm-5", schema=sessiontools.DONE)
        err_ndjson = json.dumps({"type": "error", "error": {"statusCode": 429, "message": "Too many requests; Retry-After: 45"}})
        res = h.parse_output(err_ndjson, 1, 2.0, spec=spec)
        self.assertFalse(res.ok)
        self.assertEqual(res.fault, "limit")
        self.assertTrue(res.infra)
        self.assertEqual(res.retry_after_s, 45.0)
        self.assertEqual(res.cost_usd, 0.0)
        # OpenCode v2.6.6 live format: status + retryAfterMs
        v26_ndjson = json.dumps({"type": "error", "error": {"status": 429, "message": "Free usage limit reached", "retryAfterMs": 3892000}})
        res2 = h.parse_output(v26_ndjson, 0, 2.0, spec=spec)
        self.assertFalse(res2.ok)
        self.assertEqual(res2.fault, "limit")
        self.assertAlmostEqual(res2.retry_after_s, 3892.0)
        self.assertEqual(res2.cost_usd, 0.0)

    def test_hermes_cmd_and_usage_file(self):
        h = harnesses.get("hermes")
        with tempfile.TemporaryDirectory() as d:
            ufile = Path(d) / "usage.json"
            ufile.write_text(json.dumps({"input_tokens": 500_000, "output_tokens": 100_000, "turns": 4, "model": "deepseek-chat"}))
            cfg = {"model_prices": {"deepseek/deepseek-chat": {"input": 1.0, "output": 2.0}}}
            spec = self._spec("deepseek/deepseek-chat", schema=sessiontools.DONE, usage_file=ufile, cfg=cfg)
            cmd = h.build_cmd(spec)
            self.assertIn("--ignore-user-config", cmd)
            self.assertIn("--provider", cmd)
            self.assertIn("deepseek", cmd)
            self.assertIn("--usage-file", cmd)
            res = h.parse_output('Done.\n```json\n{"summary": "hermes ok"}\n```', 0, 2.0, spec=spec)
            self.assertTrue(res.ok)
            self.assertEqual(res.structured, {"summary": "hermes ok"})
            self.assertAlmostEqual(res.cost_usd, 0.7, places=4)
            self.assertEqual(res.meta["turns"], 4)

    def test_pi_cmd_and_jsonl_parse(self):
        h = harnesses.get("pi")
        spec = self._spec("zhipu/glm-5", tools=["Read", "Glob"], effort="medium", schema=sessiontools.DONE)
        cmd = h.build_cmd(spec)
        self.assertIn("--no-session", cmd)
        self.assertIn("--no-context-files", cmd)
        self.assertIn("--thinking", cmd)
        self.assertIn("read,grep,find,ls", cmd)
        env = h.extra_env(spec)
        self.assertEqual(env["ZHIPU_CLEAR_THINKING"], "false")
        self.assertEqual(env["ZHIPU_TOOL_STREAM"], "true")

        jsonl = json.dumps({
            "type": "message_end",
            "message": {
                "role": "assistant", "model": "zhipu/glm-5", "stopReason": "stop",
                "content": [{"type": "text", "text": '{"summary": "pi ok"}'}],
                "usage": {"input": 400, "output": 80, "cacheRead": 20, "cacheWrite": 0, "cost": {"total": 0.03}},
            },
        })
        res = h.parse_output(jsonl, 0, 2.0, spec=spec)
        self.assertTrue(res.ok)
        self.assertEqual(res.structured, {"summary": "pi ok"})
        self.assertAlmostEqual(res.cost_usd, 0.03)

    def test_deepseek_whitespace_glitch_flagged_infra(self):
        h = harnesses.get("pi")
        spec = self._spec("deepseek/deepseek-reasoner", schema=sessiontools.DONE)
        jsonl = json.dumps({
            "type": "message_end",
            "message": {"role": "assistant", "stopReason": "stop", "content": [{"type": "text", "text": "    \n  "}],
                        "usage": {"input": 100, "output": 10, "cost": {"total": 0.01}}},
        })
        res = h.parse_output(jsonl, 0, 2.0, spec=spec)
        self.assertFalse(res.ok)
        self.assertTrue(res.infra)

    def test_single_schema_repair_turn_in_runner(self):
        calls = []

        def fake_run(cmd, prompt, **kw):
            calls.append((cmd, prompt))
            if len(calls) == 1:
                return llm.LLMResult(ok=False, cost_usd=0.20, error="no JSON object found", ran=True, infra=False, raw_text="I finished everything!")
            return llm.LLMResult(ok=True, structured={"summary": "repaired"}, cost_usd=0.05, ran=True)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(llm, "_run", side_effect=fake_run):
            res = llm.claude_runner(
                "Do the work", model="deepseek/deepseek-chat", schema=sessiontools.DONE,
                tools=["Read", "Write"], allowed=[], cwd=Path(d), timeout=60, budget=1.0,
                log_path=Path(d) / "001-test.json", harness="pi",
            )
        self.assertTrue(res.ok)
        self.assertEqual(res.structured, {"summary": "repaired"})
        self.assertAlmostEqual(res.cost_usd, 0.25)
        self.assertEqual(len(calls), 2)
        self.assertIn("--no-tools", calls[1][0])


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
            cli.check_login(ctx, {})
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

    def test_opencode_and_pi_handle_malformed_numbers_and_stale_errors(self):
        spec = harnesses.SessionSpec(
            model="deepseek/deepseek-chat", effort=None, schema=sessiontools.DONE,
            tools=["Read"], allowed=[], budget=2.0, node="implement", cfg={},
        )
        oc_ndjson = "\n".join([
            json.dumps({"type": "error", "error": {"message": "transient hiccup"}}),
            json.dumps({"type": "text", "part": {"text": '{"summary": "recovered"}'}}),
            json.dumps({"type": "step_finish", "part": {"reason": "stop", "cost": "bad",
                                                        "tokens": {"input": "oops", "output": True}}}),
        ])
        res = harnesses.get("opencode").parse_output(oc_ndjson, 0, 2.0, spec=spec)
        self.assertTrue(res.ok)
        self.assertEqual(res.structured, {"summary": "recovered"})

        pi_ndjson = "\n".join([
            json.dumps({"type": "error", "message": "transient"}),
            json.dumps({"type": "message_end", "message": {
                "role": "assistant", "stopReason": "stop",
                "content": [{"type": "text", "text": '{"summary": "pi ok"}'}],
                "usage": {"input": "bad", "output": 10, "cost": {"total": float("nan")}},
            }}),
        ])
        res_pi = harnesses.get("pi").parse_output(pi_ndjson, 0, 2.0, spec=spec)
        self.assertTrue(res_pi.ok)
        self.assertEqual(res_pi.structured, {"summary": "pi ok"})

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

    def test_hermes_large_prompt_uses_stdin_query_file_instead_of_argv(self):
        captured: list[tuple[list[str], str]] = []

        def fake_run(cmd, prompt, **kw):
            captured.append((list(cmd), prompt))
            return llm.LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.01, ran=True)

        big_prompt = "x" * 70000
        with tempfile.TemporaryDirectory() as d, mock.patch.object(llm, "_run", side_effect=fake_run):
            res = llm.claude_runner(
                big_prompt, model="deepseek/deepseek-chat", schema=None,
                tools=["Read"], allowed=[], cwd=Path(d), timeout=60, budget=1.0,
                log_path=Path(d) / "001-big.json", harness="hermes",
            )
        self.assertTrue(res.ok)
        self.assertEqual(len(captured), 1)
        cmd, stdin_prompt = captured[0]
        self.assertNotIn("-z", cmd)
        self.assertIn("--query-file", cmd)
        self.assertEqual(stdin_prompt, big_prompt)

    def test_schema_repair_turn_preserves_egress_launcher(self):
        from factory import egress
        cmds: list[list[str]] = []

        def fake_run(cmd, prompt, **kw):
            cmds.append(list(cmd))
            if len(cmds) == 1:
                return llm.LLMResult(ok=False, error="bad json", cost_usd=0.1, ran=True, raw_text="not json")
            return llm.LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.05, ran=True)

        fake_proxy = mock.Mock()
        fake_proxy.stop.return_value = None
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            pol = sandbox.Policy(home=ws / "h", home_readable=(), deny_read=(), writable=(),
                                 network=True, egress=("api.deepseek.com",))
            with mock.patch.object(sandbox, "prepare_session_home", return_value=ws / "cfg"), \
                 mock.patch.object(sandbox, "clear_session_home"), \
                 mock.patch.object(egress, "begin", side_effect=lambda p, c: (fake_proxy, p, egress.launcher(c))), \
                 mock.patch.object(llm, "_run", side_effect=fake_run):
                res = llm.claude_runner(
                    "Do it", model="deepseek/deepseek-chat", schema=sessiontools.DONE,
                    tools=["Read"], allowed=[], cwd=ws, timeout=60, budget=1.0,
                    log_path=ws / "001.json", sandbox=pol, harness="pi",
                )
        self.assertTrue(res.ok)
        self.assertEqual(len(cmds), 2)
        self.assertIn("launch", cmds[0])
        self.assertIn("launch", cmds[1])


if __name__ == "__main__":
    unittest.main()
