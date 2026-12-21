"""A network that is down is the environment's failure, not the build's: how a session that could not reach the API is told apart, how long it is waited
out, and how the run stops when the wait is spent. No test calls a model or the network."""
from __future__ import annotations

import json
import socket
import unittest
from types import SimpleNamespace
from unittest import mock

import test_factory as tf
from factory import bench, cli, llm, nodes
from factory.graph import FAILED, Graph, reopen
from factory.llm import LLMResult

from test_run_survival import always_down, graph_ctx

REAL_CHECK = llm._probe_in_child   # before any test base class puts its guard over it


def doc(result: str) -> str:
    """The result document the CLI printed in the run `inventory.base.t1` (its words, with the fields that matter)."""
    return json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error": "connection_failed", "api_error_status": None,
                       "result": f"API Error: {result}", "total_cost_usd": 0, "num_turns": 1, "terminal_reason": "api_error"})


CONFIG_WARNING = "Claude configuration file at /home/u/.claude.json was empty and no backup holds anything: starting with defaults."
REFUSED = "Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)"
NO_DNS = "Can't reach the API server — check your internet or DNS (EAI_AGAIN)"


class RealShapes(unittest.TestCase):
    def test_both_error_documents_of_the_run_are_an_outage_whatever_stderr_says(self):
        for text in (REFUSED, NO_DNS):
            for stderr in ("", CONFIG_WARNING):
                res = llm.parse_result(doc(text), 1, 1.0, stderr=stderr)
                self.assertTrue(res.infra and res.fault == "outage" and not res.ok, (text, stderr))
                self.assertIn("connection was down", res.error)

    def test_other_network_words_are_an_outage(self):
        for text in ("getaddrinfo EAI_AGAIN api.example", "ENETUNREACH", "Temporary failure in name resolution", "Network is unreachable"):
            self.assertEqual(llm.classify_fault({"is_error": True, "result": text}), "outage", text)

    def test_a_model_that_answered_wrongly_is_not_an_outage_even_when_the_api_cannot_be_reached_directly(self):
        down = SimpleNamespace(api_unreachable=lambda: "the API cannot be reached (OSError)")   # a proxy: the sessions get through, a direct connection does not
        for subtype in ("error_max_turns", "error_max_budget_usd", "error_during_execution"):
            res = llm.parse_result(json.dumps({"subtype": subtype, "is_error": True, "total_cost_usd": 0, "num_turns": 30, "result": "x"}), 1, 1.0)
            self.assertEqual(nodes.failure_by_probe(down, res), (res.error, False, ""), subtype)
        worked = llm.parse_result(json.dumps({"subtype": "success", "is_error": True, "total_cost_usd": 0.7, "result": "wrong"}), 1, 1.0)
        self.assertEqual(nodes.failure_by_probe(down, worked)[1:], (False, ""))

    def test_an_outage_document_with_no_cost_is_probed_and_the_two_real_shapes_are_outages_without_the_probe_too(self):
        res = llm.parse_result(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": None, "result": "something new",
                                           "total_cost_usd": 0, "num_turns": 1}), 1, 1.0, stderr=CONFIG_WARNING)
        self.assertTrue(res.idle and not res.infra)
        down = SimpleNamespace(api_unreachable=lambda: "the API cannot be reached (OSError)")
        self.assertEqual(nodes.failure_by_probe(down, res)[1:], (True, "outage"))

    def test_no_readable_output_is_probed_and_a_timeout_a_signal_or_a_memory_kill_is_not(self):
        down = SimpleNamespace(api_unreachable=lambda: "the API cannot be reached (OSError)")
        for out, code in (("", 1), ("not json", 0), ("[1]", 0)):
            res = llm.parse_result(out, code, 1.0)
            self.assertTrue(res.infra and res.idle, (out, code))   # transient already, and probed: a dead network is then an outage and waited out
            self.assertEqual(nodes.failure_by_probe(down, res)[1:], (True, "outage"), (out, code))
        for out, code in (("", 137), ("", -9), (json.dumps({"total_cost_usd": 1.0}), 137)):
            res = llm.parse_result(out, code, 1.0, stderr="[factory] killed: it used more memory than the limit of 2g")
            self.assertEqual(nodes.failure_by_probe(down, res)[1:], (False, ""), (out, code))   # changed on purpose: a memory kill is the attempt's own failure, not an outage to wait out (and never the network's)
        timed = LLMResult(ok=False, cost_usd=1.0, error="timed out after 5s", infra=True)
        self.assertEqual(nodes.failure_by_probe(down, timed)[1:], (True, ""))

    def test_a_proxy_or_another_provider_route_makes_the_probe_say_nothing(self):
        def refuse(addr, timeout):
            raise ConnectionRefusedError()
        for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "CLAUDE_CODE_USE_BEDROCK", "ANTHROPIC_VERTEX_BASE_URL"):
            self.assertEqual(llm.api_unreachable({name: "x"}, connect=refuse), "", name)
        self.assertNotEqual(llm.api_unreachable({}, connect=refuse), "")

    def test_the_real_connection_check_runs_in_a_process_of_its_own_with_a_bound(self):
        calls = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))
            return mock.Mock(stdout="dns\n")
        with mock.patch.object(llm.subprocess, "run", fake_run):
            self.assertIn("DNS", REAL_CHECK("h", 443))
        self.assertIn("timeout", calls[0][1])
        with mock.patch.object(llm.subprocess, "run", side_effect=llm.subprocess.TimeoutExpired("x", 1)):
            self.assertIn("did not finish", REAL_CHECK("h", 443))

    def test_a_model_that_answered_wrongly_is_not_an_outage(self):
        res = llm.parse_result(json.dumps({"subtype": "error_max_turns", "is_error": True, "total_cost_usd": 0.5, "result": "x"}), 1, 1.0)
        self.assertFalse(res.infra)
        self.assertEqual(res.fault, "")
        res = llm.parse_result(json.dumps({"is_error": True, "api_error_status": 400, "total_cost_usd": 0.1, "result": "bad request"}), 1, 1.0)
        self.assertFalse(res.infra)


class Probe(unittest.TestCase):
    def test_the_probe_names_what_is_wrong_and_sends_nothing(self):
        sock = mock.Mock()
        self.assertEqual(llm.api_unreachable({}, connect=lambda addr, timeout: sock), "")
        sock.close.assert_called_once()
        seen = []

        def refuse(addr, timeout):
            seen.append(addr)
            raise ConnectionRefusedError()
        self.assertIn("cannot be reached", llm.api_unreachable({"ANTHROPIC_BASE_URL": "https://proxy.test:8443/x"}, connect=refuse))
        self.assertEqual(seen, [("proxy.test", 8443)])

        def no_dns(addr, timeout):
            raise socket.gaierror(-3, "x")
        self.assertIn("DNS", llm.api_unreachable({}, connect=no_dns))

    def failed(self, **kw):
        kw.setdefault("idle", True)
        return LLMResult(ok=False, cost_usd=0.0, error="untrusted session result (exit 1)", **kw)

    def test_a_session_with_no_readable_result_is_the_environments_when_the_api_cannot_be_reached(self):
        ctx = SimpleNamespace(api_unreachable=lambda: "the API cannot be reached (OSError)")
        error, transient, fault = nodes.failure_by_probe(ctx, self.failed())
        self.assertEqual((transient, fault), (True, "outage"))
        self.assertIn("untrusted session result (exit 1)", error)

    def test_it_stays_the_sessions_when_the_api_is_reachable_or_the_model_ran_or_there_is_no_probe(self):
        up = SimpleNamespace(api_unreachable=lambda: "")
        self.assertEqual(nodes.failure_by_probe(up, self.failed())[1:], (False, ""))
        down = SimpleNamespace(api_unreachable=lambda: "down")
        self.assertEqual(nodes.failure_by_probe(down, self.failed(ran=True))[1:], (False, ""))
        self.assertEqual(nodes.failure_by_probe(SimpleNamespace(), self.failed())[1:], (False, ""))
        self.assertEqual(nodes.failure_by_probe(down, self.failed(fault="login"))[1:], (False, "login"))

    def test_the_context_asks_the_network_only_when_the_real_command_path_switched_it_on(self):
        ctx = cli.Ctx.__new__(cli.Ctx)
        ctx.llm = llm.claude_runner   # even the real runner, as a test that mocks its process uses it
        ctx.probe_api = False
        with mock.patch.object(llm, "api_unreachable", side_effect=AssertionError("network")):
            self.assertEqual(ctx.api_unreachable(), "")
        ctx.probe_api = True
        with mock.patch.object(llm, "api_unreachable", return_value="down"):
            self.assertEqual(ctx.api_unreachable(), "down")
        self.assertFalse(cli.Ctx.__dataclass_fields__["probe_api"].default)


class WaitAndStop(unittest.TestCase):
    def run_down(self, **cfg):
        calls = []
        ctx, saved, naps = graph_ctx(max_infra_retries=2, infra_backoff_s=30, **cfg)
        state = Graph({"a": always_down(calls)}, start="a").run(ctx, {"slug": "demo"})
        return state, calls, naps

    def test_with_no_wait_bound_the_counted_tries_are_all(self):
        state, calls, naps = self.run_down(infra_wait_s=0)
        self.assertEqual((len(calls), naps), (3, [30, 60]))
        self.assertEqual(state["node"], FAILED)

    def test_the_outage_is_waited_on_past_the_counted_tries_within_the_bound_and_the_pause_stops_doubling(self):
        state, calls, naps = self.run_down(infra_wait_s=3000)
        self.assertEqual(naps[:5], [30, 60, 120, 240, 480])
        self.assertEqual(set(naps[5:]), {600})
        self.assertLessEqual(sum(naps), 3000)
        self.assertGreater(sum(naps), 3000 - 600)
        self.assertEqual(len(calls), len(naps) + 1)

    def test_the_run_stops_for_the_environment_and_says_how_to_go_on(self):
        state, _, _ = self.run_down(infra_wait_s=300)
        self.assertEqual((state["node"], state["failed_at"]), (FAILED, "a"))
        self.assertIs(state["failure_machine"], True)
        self.assertIn("stopped for the environment, not for the build", state["failure"])
        self.assertIn("factory resume demo --retry", state["failure"])
        self.assertIn("bench resume", state["failure"])

    def test_the_stopped_trial_is_resumable_by_the_bench_and_a_genuine_failure_is_not(self):
        state, _, _ = self.run_down(infra_wait_s=300)
        self.assertEqual(bench.outcome_of(state, False), "stopped")
        self.assertTrue(bench.resumable({"outcome": "stopped"}))
        reopen(state)
        self.assertEqual((state["node"], state.get("infra_waited_s", {})), ("a", {}))   # the bound starts anew
        def bad(ctx, st):
            raise tf.nodes.AgentFailed("wrong", ran=True)
        ctx, _, _ = graph_ctx(infra_wait_s=300)
        genuine = Graph({"a": bad}, start="a").run(ctx, {})
        self.assertEqual(bench.outcome_of(genuine, False), "failed")
        self.assertFalse(bench.resumable({"outcome": "failed"}))

    def test_a_genuine_session_failure_still_counts_against_the_nodes_tries(self):
        calls = []
        def bad(ctx, st):
            calls.append(1)
            raise tf.nodes.AgentFailed("wrong", ran=True)
        ctx, _, naps = graph_ctx(infra_wait_s=3000)
        state = Graph({"a": bad}, start="a").run(ctx, {})
        self.assertEqual((len(calls), naps, state["node"]), (2, [], FAILED))   # max_node_retries is 1

    def test_the_wait_is_not_taken_by_an_untrusted_ending_that_may_be_the_builds(self):
        calls = []
        def node(ctx, st):
            calls.append(1)
            raise tf.nodes.AgentFailed("untrusted", ran=False, transient=True)
        ctx, _, _ = graph_ctx(max_infra_retries=1, infra_backoff_s=1, infra_wait_s=3000)
        state = Graph({"a": node}, start="a").run(ctx, {})
        self.assertEqual(len(calls), 2)
        self.assertNotIn("failure_machine", state)


if __name__ == "__main__":
    unittest.main()
