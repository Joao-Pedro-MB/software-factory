"""Tests for Phase 4: RunState & scoping, parallel git worktrees, Kotlin mutation scoping, PBT gates, LocalHttpTwin, webhooks, and watch supervisor."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
import unittest.mock
import urllib.request
from pathlib import Path

from factory import cli, gate, gates, gitops, http_twin, kotlin_mutation, llm, models, nodes, parallel_issues, pbt, runstate, watch, webhook


class RunStateAndScopingTests(unittest.TestCase):
    def test_scoped_gitops_and_model_notes_restore(self):
        orig_policy, orig_req = gitops._policy, gitops._required
        from factory import egress, limits, sandbox
        orig_note = sandbox._note
        sentinel = lambda msg: None  # noqa: E731
        sandbox.set_wrapper_note(sentinel)
        try:
            with runstate.scoped_gitops(policy="fake-policy", required=True):
                self.assertEqual(gitops._policy, "fake-policy")
                self.assertTrue(gitops._required)
                self.assertIs(sandbox._note, sentinel)
            self.assertEqual(gitops._policy, orig_policy)
            self.assertEqual(gitops._required, orig_req)
            self.assertIs(sandbox._note, sentinel)
        finally:
            sandbox.set_wrapper_note(orig_note)

        # IPv6 canonicalization in egress.Allow
        allow = egress.Allow(["[2001:0db8::1]:443"])
        self.assertEqual(allow.match("[2001:db8::1]", 443), "exact")
        self.assertEqual(allow.match("2001:0db8:0000::1", 443), "exact")

        # limits.sleep_until works without ctx.sleep attribute
        t = [100.0]
        limits.sleep_until(object(), 100.0, clock=lambda: t[0])

        models._notes.append("outer")
        try:
            with runstate.scoped_model_notes() as inner:
                self.assertEqual(inner, [])
                inner.append("inner")
            self.assertIn("outer", models._notes)
            self.assertNotIn("inner", models._notes)
        finally:
            models._notes.remove("outer")


class ParallelWorktreeTests(unittest.TestCase):
    def test_ready_batch_respects_dag_and_limit(self):
        open_issues = ["001-a.md", "002-b.md", "003-c.md", "004-d.md"]
        blockers = {"001-a.md": [], "002-b.md": ["001-a.md"], "003-c.md": [], "004-d.md": []}
        self.assertEqual(parallel_issues.ready_batch(open_issues, blockers, set(), max_parallel=2), ["001-a.md", "003-c.md"])
        self.assertEqual(parallel_issues.ready_batch(open_issues, blockers, {"001-a.md"}, max_parallel=3), ["001-a.md", "002-b.md", "003-c.md"])

    def test_run_parallel_worktrees_real_git_repo(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "README.md").write_text("init\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

            def worker(issue: str, wt: Path) -> bool:
                (wt / f"{issue}.txt").write_text(f"work for {issue}\n")
                return True

            def integrate(issue: str, wt: Path, needs_retest: bool) -> tuple[bool, str]:
                (repo / f"{issue}.txt").write_text((wt / f"{issue}.txt").read_text())
                return True, ""

            outcomes = parallel_issues.run_parallel_worktrees(repo, ["001-a", "002-b"], worker, integrate, max_parallel=2)
            self.assertEqual(len(outcomes), 2)
            self.assertTrue(all(o.ok and o.merged for o in outcomes))
            self.assertTrue(any(o.retested for o in outcomes))
            self.assertTrue((repo / "001-a.txt").is_file())
            self.assertTrue((repo / "002-b.txt").is_file())
            # Worktrees cleaned up
            wt_list = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True, check=True).stdout
            self.assertEqual(len(wt_list.strip().splitlines()), 1)


class KotlinMutationAndPbtTests(unittest.TestCase):
    def test_kotlin_test_impact_scoping_and_pitest(self):
        src = "package com.example.billing\nclass InvoiceCalc {}"
        tests = [
            ("src/test/kotlin/com/example/billing/InvoiceCalcTest.kt",
             "package com.example.billing\nclass InvoiceCalcTest { @Test fun t() {} }"),
            ("src/test/kotlin/com/example/billing/OtherTest.kt",
             "package com.example.billing\nclass OtherTest { @Test fun t() {} }"),
            ("src/test/kotlin/com/example/billing/TestUtils.kt",
             "package com.example.billing\nobject TestUtils { fun helper() = 1 }"),
            ("src/test/kotlin/com/example/auth/AuthTest.kt",
             "package com.example.auth\nclass AuthTest { @Test fun t() {} }"),
        ]
        filters = kotlin_mutation.related_test_filters("src/main/kotlin/com/example/billing/InvoiceCalc.kt", src, tests)
        self.assertEqual(filters, ["com.example.billing.InvoiceCalcTest"])
        # Helper file without @Test is skipped and substring match does not pollute unrelated Id.kt
        id_filters = kotlin_mutation.related_test_filters(
            "src/main/kotlin/com/example/billing/Id.kt",
            "package com.example.billing\nclass Id {}",
            [("src/test/kotlin/com/example/other/InvalidIdTest.kt", "package com.example.other\nclass InvalidIdTest { @Test fun t() {} }"),
             *tests],
        )
        self.assertNotIn("com.example.other.InvalidIdTest", id_filters)
        self.assertNotIn("com.example.billing.TestUtils", id_filters)
        cmd = kotlin_mutation.scoped_gradle_cmd("./gradlew --offline test", filters)
        self.assertIn("--tests com.example.billing.InvoiceCalcTest", cmd)
        # Non-test task or compound shell command is left untouched
        self.assertEqual(kotlin_mutation.scoped_gradle_cmd("./gradlew check", filters), "./gradlew check")
        self.assertEqual(kotlin_mutation.scoped_gradle_cmd("./gradlew test && echo ok", filters), "./gradlew test && echo ok")
        pit = kotlin_mutation.pitest_cmd(["src/main/kotlin/com/example/billing/InvoiceCalc.kt"],
                                         {"src/main/kotlin/com/example/billing/InvoiceCalc.kt": src})
        self.assertIn("com.example.billing.InvoiceCalc*", pit)

    def test_pbt_detection(self):
        py_ok = pbt.detect_pbt({"tests/test_prop.py": "from hypothesis import given\n@given(st.integers())\ndef test_x(n): pass"}, "python")
        self.assertTrue(py_ok.ok)
        py_mod = pbt.detect_pbt({"tests/test_prop.py": "import hypothesis\n@hypothesis.given(x=1)\ndef test_x(x): pass"}, "python")
        self.assertTrue(py_mod.ok)
        py_comment = pbt.detect_pbt({"tests/test_c.py": "# from hypothesis import given\n# @given(x=1)\ndef test_x(): pass"}, "python")
        self.assertFalse(py_comment.ok)
        py_miss = pbt.detect_pbt({"tests/test_unit.py": "def test_x(): assert 1 == 1"}, "python")
        self.assertFalse(py_miss.ok)
        go_ok = pbt.detect_pbt({"pkg/a_test.go": 'import "pgregory.net/rapid"\nfunc TestP(t *testing.T) { rapid.Check(t, nil) }'}, "go")
        self.assertTrue(go_ok.ok)
        go_comment = pbt.detect_pbt({"pkg/a_test.go": '// import "pgregory.net/rapid"\n/* rapid.Check(t, nil) */'}, "go")
        self.assertFalse(go_comment.ok)
        kt_ok = pbt.detect_pbt({"src/test/PTest.kt": "import io.kotest.property.checkAll\nsuspend fun t() { checkAll<Int> {} }"}, "kotlin")
        self.assertTrue(kt_ok.ok)


class DigitalTwinWebhookAndWatchTests(unittest.TestCase):
    def test_http_twin_and_webhook_end_to_end(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with http_twin.LocalHttpTwin() as twin:
            # Register stub for webhook receiver
            stub_req = urllib.request.Request(
                f"{twin.url}/__stub",
                data=json.dumps({"method": "POST", "path": "/hook", "status": 202, "body": {"accepted": True}}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(stub_req, timeout=5) as r:
                self.assertEqual(r.status, 200)

            res = webhook.send_webhook(f"{twin.url}/hook", "complete", {"slug": "demo", "cost_usd": 1.23})
            self.assertTrue(res.ok)
            self.assertEqual(res.status, 202)

            with opener.open(f"{twin.url}/__requests", timeout=5) as r:
                reqs = json.loads(r.read().decode())["requests"]
            self.assertEqual(len(reqs), 1)
            self.assertEqual(json.loads(reqs[0]["body"])["event"], "complete")

            # Reset clears recorded requests
            reset_req = urllib.request.Request(f"{twin.url}/__reset", data=b"", method="POST")
            with opener.open(reset_req, timeout=5) as r:
                self.assertEqual(r.status, 200)
            with opener.open(f"{twin.url}/__requests", timeout=5) as r:
                self.assertEqual(json.loads(r.read().decode())["requests"], [])

    def test_webhook_rejects_bad_scheme(self):
        res = webhook.send_webhook("file:///etc/passwd", "complete", {"slug": "x"})
        self.assertFalse(res.ok)
        # Malformed IPv6 and non-serializable payload must never raise
        self.assertFalse(webhook.send_webhook("http://[invalid", "complete", {"slug": "x"}).ok)
        self.assertIsNotNone(webhook.validate_url("http://example.com:99999/hook"))
        self.assertIsNotNone(webhook.validate_url("http://example.com/a\nb"))

    def test_http_twin_stop_before_start_query_strings_methods_and_no_redirect(self):
        # stop() before start() must not deadlock
        unstarted = http_twin.LocalHttpTwin()
        unstarted.stop()

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with http_twin.LocalHttpTwin() as twin:
            # Query string fallback + null body + PATCH + redirect refusal
            for spec in (
                {"method": "GET", "path": "/oauth/cb", "status": 200, "body": {"token": "ok"}},
                {"method": "PATCH", "path": "/items/1", "status": 204, "body": None},
                {"method": "POST", "path": "/redir", "status": 302, "headers": {"Location": f"{twin.url}/oauth/cb"}},
            ):
                req = urllib.request.Request(f"{twin.url}/__stub", data=json.dumps(spec).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
                with opener.open(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
            with opener.open(f"{twin.url}/oauth/cb?code=abc&state=1", timeout=5) as r:
                self.assertEqual(json.loads(r.read().decode()), {"token": "ok"})
            patch_req = urllib.request.Request(f"{twin.url}/items/1", data=b"{}", method="PATCH")
            with opener.open(patch_req, timeout=5) as r:
                self.assertEqual(r.status, 204)
                self.assertEqual(r.read(), b"")
            # Webhook must refuse 302 redirect (no SSRF / POST->GET)
            wres = webhook.send_webhook(f"{twin.url}/redir", "done", {"obj": object()})
            self.assertFalse(wres.ok)
            self.assertEqual(wres.status, 302)

    def test_watch_queue_processes_and_runs_gc_on_startup_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            q = Path(d)
            (q / "01-good.md").write_text("task 1")
            (q / "02-bad.md").write_text("task 2")
            gc_calls = [0]
            summary = watch.watch_queue(
                q,
                lambda p: p.name.startswith("01"),
                once=True,
                gc_fn=lambda: gc_calls.__setitem__(0, gc_calls[0] + 1),
            )
            self.assertEqual(summary.processed, ("01-good.md", "02-bad.md"))
            self.assertEqual(summary.succeeded, ("01-good.md",))
            self.assertEqual(summary.failed, ("02-bad.md",))
            self.assertEqual(gc_calls[0], 2)   # once on startup + once after 02-bad.md failed
            # Second pass skips already-recorded specs
            summary2 = watch.watch_queue(q, lambda p: True, once=True)
            self.assertEqual(summary2.processed, ())

    def test_gates_check_config_accepts_notify_webhook(self):
        self.assertIsNone(gates.check_config({"notify_webhook": "https://hooks.example.com/factory"}))
        self.assertIsNotNone(gates.check_config({"notify_webhook": "ftp://bad.example.com"}))

    def test_cli_watch_subcommand_parses_and_runs_once(self):
        with tempfile.TemporaryDirectory() as d:
            q = Path(d) / "queue"
            q.mkdir()
            (q / "01-demo.md").write_text("Build a demo CLI\n")
            builds = Path(d) / "builds"
            cfg = {"builds_dir": str(builds), "total_budget_usd": 5.0}
            seen = []
            with unittest.mock.patch.object(cli, "load_config", return_value=cfg), \
                 unittest.mock.patch.object(cli, "start_gc"), \
                 unittest.mock.patch.object(cli, "run", side_effect=lambda ws, st, c: seen.append(st["slug"]) or 0):
                rc = cli._main(["watch", str(q), "--once", "--budget", "2.5"])
            self.assertEqual(rc, 0)
            self.assertEqual(seen, ["01-demo"])

    def test_review_call_runs_parallel_panel_when_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / "logs").mkdir()
            calls = []

            def fake_llm(prompt, **kw):
                calls.append((prompt, kw))
                if kw.get("schema") is not None and "angle" in kw["schema"].get("properties", {}):
                    return llm.LLMResult(ok=True, structured={"summary": "panel ok", "findings": ["check foo.py:1"]}, cost_usd=0.05)
                return llm.LLMResult(ok=True, structured={"verdict": "ship", "summary": "ok", "findings": []}, cost_usd=0.10)

            cfg = {
                "review_panel": True,
                "models": {"default": "sonnet", "review": "opus"},
                "effort": {"default": None},
                "timeouts_s": {"default": 120},
                "node_budget_usd": {"default": 2.0},
                "total_budget_usd": 10.0,
                "session_isolation": "project",
                "mcp": {},
            }
            ctx = unittest.mock.Mock(
                cfg=cfg, ws=ws, llm=fake_llm, prompts=Path(__file__).resolve().parent.parent / "prompts",
                plugin=Path(__file__).resolve().parent.parent / "plugin", plugin_stack=None,
                log_dir=ws / "logs", _confine=ws, session_sandbox=None, host_path_first=None, host_env=None,
                log=lambda *a: None, event=None,
            )
            state = {"idea": "demo", "steps": 1, "last_error": {}, "cost_usd": 0.0}
            out = nodes.review_call(ctx, state, None, ws, "review", {"type": "object"},
                                    baseline="abc", gate="ok", issue_report="", scope="",
                                    holdout_report="", conflict_report="", followups="", frozen_cases="",
                                    leftovers="", stack_facts="", change_review="")
            self.assertEqual(out["verdict"], "ship")
            # 3 panelists + 1 main review session = 4 LLM calls
            self.assertEqual(len(calls), 4)
            self.assertIn("Independent Reviewer Panel Reports", calls[-1][0])
            # Panelist costs (3 * 0.05 = 0.15) are accounted in state["cost_usd"] and cost_by_node
            self.assertAlmostEqual(state["cost_by_node"]["review_panel"], 0.15, places=4)
            self.assertGreaterEqual(state["cost_usd"], 0.24)

    def test_pbt_gate_on_directory(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # .venv must be pruned so vendored hypothesis tests never cause false pass/fail
            (p / ".venv").mkdir()
            (p / ".venv" / "test_vendored.py").write_text("from hypothesis import given\n@given(x=1)\ndef test_v(x): pass\n")
            self.assertFalse(gate.check_pbt_gate(p, "python").ok)
            (p / "test_prop.py").write_text("from hypothesis import given, strategies as st\n@given(st.integers())\ndef test_p(x): assert x == x\n")
            rep = gate.check_pbt_gate(p, "python")
            self.assertTrue(rep.ok)
            self.assertEqual(rep.matched_files, ("test_prop.py",))
            # Kotlin *Spec.kt files are also scanned
            (p / "PricingSpec.kt").write_text("import io.kotest.property.checkAll\nclass PricingSpec : FunSpec({ checkAll<Int> {} })\n")
            self.assertTrue(gate.check_pbt_gate(p, "kotlin").ok)

    def test_digital_twin_scripts_exist_and_parse(self):
        root = Path(__file__).resolve().parent.parent / "services"
        for rel in ("redis/start.sh", "redis/reset.sh", "s3/start.sh", "http_twin/start.sh"):
            script = root / rel
            self.assertTrue(script.is_file(), f"missing {rel}")
            r = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_report_handles_damaged_non_list_fields_and_graph_checkpoints_failed_on_interrupt(self):
        from factory import graph, report
        # Damaged non-list fields must not raise TypeError
        self.assertEqual(report.run_metrics_lines({"sessions": None}), [])
        lines = report.run_metrics_lines({
            "sessions": [{"node": "implement", "models": 123, "ok": True, "cost_usd": 0.1}],
            "escalated_reasks": [{"ids": None, "model": "opus", "count": 1, "kind": "refused"}],
        })
        self.assertTrue(any("implement" in ln for ln in lines))

        # Graph.run must checkpoint FAILED even if _verdict is interrupted
        checkpoints: list[str] = []

        def boom(ctx, state):
            raise graph.NodeError("broken")

        g = graph.Graph(nodes={"start": boom}, start="start")
        ctx = unittest.mock.Mock(
            cfg={"max_node_retries": 0, "max_steps": 5},
            checkpoint=lambda s: checkpoints.append(s["node"]),
            log=lambda *a: None,
            event=None,
        )
        state = {"node": "start", "steps": 0, "retries": {}, "infra_retries": {}, "last_error": {}, "history": []}
        with unittest.mock.patch.object(g, "_verdict", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                g.run(ctx, state)
        self.assertIn(graph.FAILED, checkpoints)

    def test_preflight_skips_claude_login_for_non_claude_and_escalation_ignores_zero_cost(self):
        from factory import escalation, sandbox, services, sessionrecords
        # Non-Claude harness must NOT trigger Claude login preflight
        pol = sandbox.Policy(home=None, home_readable=(), deny_read=(), writable=(), network=True)
        ctx = unittest.mock.Mock(session_sandbox=pol, cfg={"harness": "opencode", "timeouts_s": {"default": 60}})
        with unittest.mock.patch.object(sandbox, "require_login") as req:
            sessionrecords.preflight(ctx, "implement")
        req.assert_not_called()

        # $0.0 failed outage sessions must not poison dearest_session
        st = {"sessions": [{"node": "implement", "cost_usd": 0.0, "ok": False}]}
        self.assertIsNone(escalation.dearest_session(st, "implement"))

        # services.gc_doubt refuses containers with empty or UNREADABLE pidstart
        self.assertIsNotNone(services.gc_doubt({"pid": "123", "expires": "9999999999", "pidstart": ""}, alive=lambda p: "100"))
        self.assertIsNotNone(services.gc_doubt({"pid": "123", "expires": "9999999999", "pidstart": services.UNREADABLE}, alive=lambda p: "100"))

        # frozen.evidence_revises preserves "base" when base=True
        from factory import frozen, safefs
        rec = {"tests/test_a.py::test_one": {"from": "base"}}
        revs, files = frozen.evidence_revises({"evidence": "see tests/test_a.py:12", "detail": ""}, [], rec, base=True)
        self.assertEqual(revs, ["base"])
        self.assertEqual(files, ["tests/test_a.py"])
        # safefs recovers when root dir was chmod 000
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "ws"
            root.mkdir()
            (root / "a.txt").write_text("hello")
            root.chmod(0o000)
            try:
                self.assertEqual(safefs.read(root, "a.txt"), b"hello")
            finally:
                root.chmod(0o700)


if __name__ == "__main__":
    unittest.main()
