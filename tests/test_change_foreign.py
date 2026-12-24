"""A change run on somebody else's project: a command that is stopped, tests that want the network, a partial clone, the identity of the commits,
a test that is red by chance at ship, and new files under a `build/` that is ignored."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_change as tc
import test_change_revise as tr
import test_change_ship as ts
import test_factory as tf
from factory import change, gate, gitops, nodes, sandbox
from factory.graph import NodeError

sh = tc.sh


class StoppedCommands(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def gate(self, cmd):
        return gate.run_gate(self.dir, contract={"test_cmd": cmd}, min_count=0, timeout=1)

    def test_a_command_that_is_stopped_is_said_to_be_stopped_whether_or_not_it_printed_a_count(self):
        for cmd in ("sleep 5", "echo 'Ran 3 tests'; sleep 5"):
            g = self.gate(cmd)
            self.assertEqual((g.ok, g.timed_out), (False, 1), cmd)
            self.assertIn("stopped after 1 s", g.reason)
            self.assertIn("test_timeout_s", g.reason)
            self.assertNotIn("linter", g.reason)
            self.assertFalse(g.tests_failed)
            self.assertFalse(change._genuine(g))
            self.assertFalse(change._reached_a_test(g))
            self.assertIsNone(change._still_pass(g, cmd))

    def test_a_status_124_of_the_projects_own_is_not_a_stopped_command(self):
        g = self.gate("echo 'timed out after 1s'; exit 124")
        self.assertEqual(g.timed_out, 0)
        self.assertNotIn("stopped", g.reason)

    def test_a_stopped_stage_is_said_to_be_stopped(self):
        stack = SimpleNamespace(stages=[SimpleNamespace(name="test", cmd="sleep 5", ids=None)], count=SimpleNamespace(pattern=r"Ran (\d+)", mode="one"))
        g = gate.run_stack_gate(self.dir, stack=stack, min_count=0, timeout=1)
        self.assertEqual(g.timed_out, 1)
        self.assertIn("stage test was stopped after 1 s", g.reason)
        self.assertFalse(change._genuine(g))

    def test_a_diagnosis_whose_run_is_stopped_proves_nothing(self):
        g = gate.GateResult(False, 3, "the test command was stopped after 1 s", "boom", command_failed=True, timed_out=1, output="boom")
        with mock.patch.object(nodes, "gate", return_value=g), self.assertRaisesRegex(NodeError, "nothing is proved.*stopped after 1 s"):
            change._repro_red(None, {"idea": "x"}, "boom")


class OfflineNote(unittest.TestCase):
    def note(self, out, **kw):
        return change.offline_note(gate.GateResult(False, 0, "red", "", output=out, **kw))

    def test_an_output_that_shows_the_network_was_wanted_gets_the_sentence(self):
        for out in ("socket.gaierror: [Errno -3] Temporary failure in name resolution", "curl: (6) Could not resolve host: example.com",
                    "Get \"https://x.io\": dial tcp: lookup x.io on 127.0.0.53:53: no such host", "dial tcp 93.184.216.34:443: connect: connection refused",
                    "Error: getaddrinfo ENOTFOUND registry.example.org", "connect ECONNREFUSED 10.0.0.9:443", "connect: Network is unreachable",
                    "HTTPConnectionPool(host='example.com', port=80): Max retries (Caused by [Errno 111] Connection refused)",
                    "> Could not GET 'https://repo.maven.apache.org/x.pom'", "[ERROR] Could not transfer artifact a:b:jar", "Failed to download https://pypi.org/x.whl"):
            self.assertIn("--test-cmd", self.note(out), out)

    def test_a_local_refusal_or_an_ordinary_failure_gets_none(self):
        for out in ("dial tcp 127.0.0.1:5432: connect: connection refused", "dial tcp [::1]:5432: connect: connection refused",
                    "dial tcp: lookup localhost: no", "connect ECONNREFUSED 127.0.0.1:3000", "ConnectionRefusedError: [Errno 111] Connection refused",
                    "HTTPConnectionPool(host='localhost', port=80): [Errno 111] Connection refused", "AssertionError: 1 != 2"):
            self.assertEqual(self.note(out), "", out)

    def test_a_setup_that_failed_had_the_network(self):
        self.assertEqual(self.note("Could not resolve host: x", setup_failed=True), "")


class BaselineMessages(tc.ChangeBase):
    def survey(self, test_cmd, **contract):
        self.cfg["max_node_retries"] = 1
        return self.change("add a farewell", "--pause-after", "plan_review", script=self.script(survey=tc.surveyor(test_cmd, **contract)))

    def test_a_baseline_that_is_stopped_names_the_setting_and_the_option(self):
        self.cfg["test_timeout_s"] = 1
        self.assertNotEqual(self.survey("echo 'Ran 1 test'; sleep 5"), 3)
        said = self.failure()
        self.assertIn("stopped after 1 s", said)
        self.assertIn("test_timeout_s", said)
        self.assertIn("--test-cmd", said)
        self.assertNotIn("the project's own tests fail", said)
        self.assertNotIn("probably failed", said)

    def test_a_setup_that_is_stopped_names_its_setting(self):
        self.cfg["setup_timeout_s"] = 1
        self.assertNotEqual(self.survey(tf.TEST_CMD, setup_cmd="sleep 5"), 3)
        said = self.failure()
        self.assertIn("the setup command was stopped after 1 s", said)
        self.assertIn("setup_timeout_s", said)
        self.assertIn("--test-cmd", said)

    def test_a_red_baseline_that_wanted_the_network_says_the_tests_run_offline(self):
        self.assertNotEqual(self.survey("echo 'Ran 1 test'; echo 'dial tcp: lookup example.com: no such host'; exit 1"), 3)
        self.assertIn("run without network", self.failure())


class PartialClone(tc.ChangeBase):
    def test_a_partial_clone_is_refused_with_the_fix_and_not_as_a_full_disk(self):
        tf.write(self.target, "app.py", tc.APP + "\n# more\n")
        sh(self.target, "commit", "-q", "-am", "more")
        sh(self.target, "config", "uploadpack.allowFilter", "true")
        partial = self.root / "partial"
        sh(self.root, "clone", "-q", "--no-local", "--filter=blob:none", f"file://{self.target}", str(partial))
        self.target, self.before = partial, None
        said = str(self.change(script=self.script())) + self.failure()
        self.assertIn("partial clone", said)
        self.assertIn("without --filter", said)
        self.assertNotIn("full disk", said)
        self.assertFalse(self.cws().exists())

    def test_a_promisor_that_is_switched_off_is_no_partial_clone(self):
        sh(self.target, "config", "remote.origin.promisor", "false")
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review", script=self.script()), 3, self.failure())


class Identity(ts.ShipBase):
    def setUp(self):
        super().setUp()
        config = self.root / "globalconfig"
        config.write_text("[user]\n\tname = Global Person\n\temail = global@example.org\n")
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config)})
        env.start()
        self.addCleanup(env.stop)

    def authors(self, repo, ref):
        return set(sh(repo, "log", "--format=%an|%ae|%cn|%ce", f"main..{ref}").splitlines())

    def test_the_projects_own_identity_signs_the_commits_also_after_a_resume(self):
        sh(self.target, "config", "user.name", "Project Person")   # no `user.email` of its own: the global one
        self.before = self.snapshot(self.target)
        self.assertEqual(self.go("--pause-after", "plan_review"), 3, self.failure())
        sh(self.target, "config", "user.name", "Changed Since")   # read once: the commits of a run stay one person's
        self.assertEqual(self.main("approve", "farewell"), 0, self.failure())
        want = "Project Person|global@example.org"
        self.assertEqual(self.authors(self.target, "refs/heads/factory/farewell"), {f"{want}|{want}"})
        self.assertEqual(sh(self.cws(), "log", "-1", "--format=%an|%ae"), want)
        self.assertEqual(sh(self.cws(), "config", "--local", "user.name"), "Project Person")
        self.assertIsNone(gitops._owner)

    def test_the_next_run_in_the_same_process_has_its_own_projects_identity(self):
        sh(self.target, "config", "user.name", "First")
        self.assertEqual(self.go(), 0, self.failure())
        self.target = tc.make_target(self.root / "second", *self.extras)
        self.assertEqual(self.go("--slug", "second"), 0, self.failure())
        self.assertEqual(self.authors(self.target, "refs/heads/factory/second"), {"Global Person|global@example.org|Global Person|global@example.org"})

    def test_a_run_is_prepared_while_the_sandbox_of_the_run_before_it_is_still_set(self):
        """A queue prepares its next ticket in the process of the last one, whose policy makes `.git/config` read-only to the factory's own git (real bwrap)."""
        gitops.configure(sandbox.git_policy(sandbox.Policy(None, (), (), (), False)), required=True)
        self.addCleanup(gitops.configure, None)
        ws, state = change.prepare(self.cfg, "add a farewell", str(self.target), slug="second")
        self.assertEqual(state["change"]["identity"], ["Global Person", "global@example.org"])
        self.assertEqual([sh(ws, "config", "--local", k) for k in ("user.name", "user.email")], ["Global Person", "global@example.org"])

    def test_a_state_that_holds_no_plain_identity_changes_nothing(self):
        for bad in (None, "x", ["a"], ["a", ""], ["a\nb", "c@d"], [1, 2]):
            with gitops.owner_identity(bad):
                self.assertIsNone(gitops._owner, bad)


class RevisionIdentity(tr.ReviseBase):
    owner_commits = tr.Refresh.owner_commits
    refresh = tr.Refresh.refresh

    def setUp(self):
        super().setUp()
        sh(self.target, "config", "user.name", "Project Person")
        sh(self.target, "config", "user.email", "person@project.org")

    def test_a_revision_and_a_refresh_commit_as_the_projects_identity_also_the_merge(self):
        want = "Project Person|person@project.org|Project Person|person@project.org"
        self.first()
        self.assertEqual(self.revise(), 0, self.out + self.err)
        base = self.owner_commits("other.py", "X = 1\n")   # by the fixture's "Owner": the base, not the run's
        check = tc.scenario("US-3.1", "python3 -c \"from app import greet; print(greet('a'))\"", {"exit_code": 0, "stdout_contains": ["hello a"]})
        prd = "Kind: chore\nChanges: none\n\n# PRD\n\n## Stories\n\n- US-3.1: the project's test command exits 0 with at least 3 tests\n"
        self.assertEqual(self.refresh(holdout=tc.writer(check), prd=tc.prd_writer(prd), slug="farewell-ref2"), 0, self.out + self.err)
        made = sh(self.target, "log", "--format=%an|%ae|%cn|%ce", "refs/heads/factory/farewell", f"^{base}").splitlines()
        self.assertGreater(len(made), 2)   # the change, the revision and the merge
        self.assertEqual(set(made), {want})
        merge = self.state("farewell-ref2")["change"]["revises"]["merge"]["commit"]
        self.assertEqual(sh(self.cws("farewell-ref2"), "log", "-1", "--format=%an|%ae|%cn|%ce", merge), want)


class UnstableAtShip(ts.ShipBase):
    def go_with_red_ship_gates(self, red: int):
        real, seen = nodes.gate, []

        def flaky(ctx, state, tree=None, *a, **kw):
            if state.get("node") == "ship" and not kw.get("clean_of") and len(seen) < red:
                seen.append(tree)
                return gate.GateResult(False, 1, "test command exited 1", "", tests_failed=True, command_failed=True,
                                       output="FAIL: test_clock (tests.test_app.T)\n")
            return real(ctx, state, tree, *a, **kw)
        with mock.patch.object(nodes, "gate", flaky):
            return self.go()

    def test_a_final_gate_that_is_green_when_run_again_is_said_to_hold_an_unstable_test(self):
        self.assertEqual(self.go_with_red_ship_gates(1), 0, self.failure())
        report = sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md")
        self.assertIn("Unstable test", report)
        self.assertIn("FAIL: test_clock", report)

    def test_a_final_gate_that_stays_red_fails_the_run(self):
        self.assertNotIn(self.go_with_red_ship_gates(99), (0, 2))
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")

    def test_a_green_first_run_says_nothing_of_it(self):
        self.assertEqual(self.go(), 0, self.failure())
        self.assertNotIn("Unstable test", sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md"))


class IgnoredBuild(ts.ShipBase):
    def setUp(self):
        super().setUp()
        tf.write(self.target, "build/notes.txt", "how to build\n")
        sh(self.target, "add", "-f", "build/notes.txt")
        sh(self.target, "commit", "-q", "-m", "build notes")
        self.before = self.snapshot(self.target)

    def test_a_new_file_in_a_tracked_build_directory_with_no_source_is_named(self):
        def implement(ws, n):
            tf.write(ws, "build/new.txt", "x\n")
            return self.implement(ws, n)
        self.go(implement=implement)
        self.assertIn("ignored and not part of the change: build/new.txt", self.out)


if __name__ == "__main__":
    unittest.main()
