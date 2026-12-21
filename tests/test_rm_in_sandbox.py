"""`rm` for the sessions that write in the workspace, only with the sandbox on. The sessions that write code (scaffold, implement, ship) are allowed
`Bash(rm *)` when `[sandbox] mode = "bwrap"`; a review, a judge, a survey and every other session keep their lists, and with the sandbox off nothing
changes. What contains `rm` is the sandbox's own write bounds (real bwrap below), the deny rules of the command line and the gate that judges the tree.
Every session is a fake one."""
from __future__ import annotations

import fnmatch
import subprocess
import unittest
from pathlib import Path

import test_factory as tf
import test_leftovers as tl
from factory import gitops, leftovers, llm, nodes, sandbox
from factory.graph import END

RM = "Bash(rm *)"
WRITING = {"scaffold", "implement", "ship"}


def rm_nodes(test) -> set[str]:
    return {n for n, allowed in test.llm.allowed.items() if RM in allowed}


class WhichSessions(tf.Base):
    def sandboxed(self):
        self.cfg["sandbox"] = {"mode": "bwrap", "state_dir": str(Path(self.tmp.name) / "state")}

    def test_with_the_sandbox_on_the_sessions_that_write_code_may_run_rm_and_no_other_does(self):
        self.sandboxed()
        state, _ = self.run_factory(tf.happy_script(), use_holdouts=True)
        self.assertEqual(state["node"], END)
        self.assertEqual(rm_nodes(self), WRITING)
        self.assertLessEqual({"review", "plan_review", "holdout"}, set(self.llm.allowed))   # the read-only and judging sessions ran, and have no rm
        for node in set(self.llm.allowed) - WRITING:
            self.assertNotIn(RM, self.llm.allowed[node], node)

    def test_with_the_sandbox_off_no_session_may_run_rm(self):
        state, _ = self.run_factory(tf.happy_script(), use_holdouts=True)
        self.assertEqual(state["node"], END)
        self.assertEqual(rm_nodes(self), set())
        self.assertIn("implement", self.llm.allowed)

    def test_the_rule_is_one_predicate_for_every_kind_of_session(self):
        on, off = {"sandbox": {"mode": "bwrap"}}, {"sandbox": {"mode": "off"}}
        kinds = ["scaffold", "implement", "ship", "survey", "review", "judge", "plan_review", "holdout", "holdout_arbiter", "research", "decide", "prd", "issues",
                 "amend", "amend_judge", "retro", "proposals", "intake", "fidelity"]
        self.assertEqual({k for k in kinds if nodes.rm_allowed(on, k)}, WRITING)
        self.assertEqual({k for k in kinds if nodes.rm_allowed(off, k)}, set())
        self.assertFalse(nodes.rm_allowed({}, "implement"))                       # no sandbox table at all: off
        self.assertNotIn(RM, nodes.code_bash(None))                                # not in the list the survey and the other callers share
        self.assertNotIn(RM, nodes.review_bash(None))
        self.assertFalse([b for b in nodes.REVIEW_BASH if b.startswith("Bash(rm")])

    def test_a_session_run_with_bash_as_a_whole_is_not_given_the_entry_twice(self):
        self.sandboxed()
        self.cfg["experiments"] = {"deny_list_shell": True}
        self.run_factory(tf.happy_script())
        self.assertEqual(rm_nodes(self), set())                                    # `Bash` allows it already, and the deny rules of that experiment stay
        self.assertIn("Bash", self.llm.allowed["implement"])


class DenyRules(unittest.TestCase):
    BASE = dict(model="m", effort=None, schema={}, tools=["Bash"], budget=1.0)

    def denied(self, allowed) -> list[str]:
        cmd = llm.build_cmd(**self.BASE, allowed=allowed)
        i = cmd.index("--disallowedTools") + 1
        out = []
        while i < len(cmd) and not cmd[i].startswith("--"):
            out.append(cmd[i])
            i += 1
        return out

    def test_a_session_with_rm_still_has_the_deny_rules_that_win_over_the_allow_entry(self):
        got = self.denied(["Bash(ls*)", RM])
        self.assertIn("Bash(rm -rf /*)", got)             # everything under the root
        for rule in llm.DISALLOWED_WITH_RM:               # `.git` by name, besides the read-only bind of the sandbox
            self.assertIn(rule, got)
        self.assertIn("Bash(git commit*)", got)
        self.assertIn(RM, llm.build_cmd(**self.BASE, allowed=["Bash(ls*)", RM]))

    def test_a_session_without_it_has_no_new_deny_rule(self):
        got = self.denied(["Bash(ls*)"])
        self.assertIn("Bash(rm -rf /*)", got)
        for rule in llm.DISALLOWED_WITH_RM:
            self.assertNotIn(rule, got)

    def test_the_rule_strings_refuse_git_however_it_is_addressed_and_not_its_neighbours(self):
        """The CLI's permission rules are globs over the command as written (`*` is any run of characters)."""
        def refused(cmd):
            return any(fnmatch.fnmatchcase(cmd, r[len("Bash("):-1]) for r in llm.DISALLOWED_WITH_RM)
        for cmd in ("rm -rf .git", "rm -rf ./.git", "rm -rf .git/hooks", "rm .git/HEAD", "rm -rf .git/", "rm -rf .git foo", "rm foo .git", "rm -rf sub/.git"):
            self.assertTrue(refused(cmd), cmd)
        for cmd in ("rm .gitignore", "rm -r .github", "rm x.gitkeep", "rm -rf .gitlab-ci.yml", "rm tmp.json", "rm -rf build"):
            self.assertFalse(refused(cmd), cmd)


class WhatContainsIt(tf.Base):
    """Real bwrap: the policy of a session that writes code. `rm` runs as any program does in it."""

    def setUp(self):
        super().setUp()
        self.d = tf.real_fixture_dir(self)
        self.work = self.d / "ws"
        self.work.mkdir()
        gitops.init(self.work)
        self.home = self.d / "private-home"
        self.outside = self.d / "outside"
        self.outside.mkdir()
        (self.outside / "keep.txt").write_text("keep")

    def run_in(self, sh: str):
        pol = sandbox.Policy(home=self.home, home_readable=(), deny_read=(), writable=(), network=False)
        return subprocess.run(sandbox.wrap(["sh", "-c", sh], cwd=self.work, policy=pol), capture_output=True, text=True, timeout=60)

    def test_files_and_trees_of_the_workspace_go(self):
        (self.work / "tmp.json").write_text("{}")
        (self.work / "scratch").mkdir()
        (self.work / "scratch" / "a.csv").write_text("x")
        r = self.run_in("rm tmp.json && rm -f nothing.here && rm -rf scratch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.work / "tmp.json").exists() or (self.work / "scratch").exists())

    def test_the_git_directory_stays_whatever_the_form(self):
        before = gitops.git(self.work, "rev-parse", "--git-dir")
        r = self.run_in("rm -rf .git; rm -rf ./.git; rm -rf .git/; rm -f .git/HEAD; rm -rf .git/hooks; rm -rf .git/objects; rm -rf $PWD/.git")
        self.assertTrue((self.work / ".git/HEAD").exists(), r.stderr)
        self.assertTrue((self.work / ".git/objects").is_dir())
        self.assertEqual(gitops.git(self.work, "rev-parse", "--git-dir"), before)

    def test_neighbours_of_the_git_name_are_removable(self):
        (self.work / ".gitignore").write_text("x")
        (self.work / ".github").mkdir()
        (self.work / ".github" / "w.yml").write_text("x")
        (self.work / "x.gitkeep").write_text("")
        r = self.run_in("rm .gitignore && rm -r .github && rm x.gitkeep")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({p.name for p in self.work.iterdir()}, {".git"})

    def test_a_file_outside_the_workspace_that_the_session_can_name_is_not_removed(self):
        """The fixture is under the real home, which the policy hides or protects; the paths are the fixture's own, never a system path."""
        r = self.run_in(f"rm -f {self.outside}/keep.txt; rm -rf {self.outside}; true")
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep", r.stderr)

    def test_a_file_the_policy_makes_read_only_is_not_removed(self):
        ro = self.d / "readable"
        ro.mkdir()
        (ro / "tool").write_text("TOOL")
        pol = sandbox.Policy(home=self.home, home_readable=(ro,), deny_read=(), writable=(), network=False)
        subprocess.run(sandbox.wrap(["sh", "-c", f"rm -f {ro}/tool; rm -rf {ro}; true"], cwd=self.work, policy=pol), capture_output=True, text=True, timeout=60)
        self.assertEqual((ro / "tool").read_text(), "TOOL")


class TheLeftoverTextFollowsTheAllowList(tf.Base):
    def test_the_text_says_rm_when_the_session_may_run_it_and_names_the_two_other_forms_when_it_may_not(self):
        on, off = leftovers.feedback(["tmp.json"], rm=True), leftovers.feedback(["tmp.json"])
        self.assertIn("take them out of the repository (run `rm <path>`)", on)
        self.assertNotIn("os.remove", on)
        self.assertNotIn("you have no `rm`", on)
        self.assertEqual(off, leftovers.feedback(["tmp.json"], rm=False))
        self.assertIn("you have no `rm`: run `python3 -c \"import os; os.remove('<path>')\"`, or `find <path> -delete`", off)
        self.assertIn("This is said once", on)

    def told(self):
        return [p for n, p in self.llm.prompts if n == "implement" and "nothing in the repository refers to" in p]

    def test_through_the_graph_with_the_sandbox_on_the_retry_note_offers_rm_and_the_allow_list_has_it(self):
        self.cfg["sandbox"] = {"mode": "bwrap", "state_dir": str(Path(self.tmp.name) / "state")}
        state, _ = self.run_factory(tf.happy_script(implement=tl.implement_leaving("tmp.json", drop_at=2)))
        self.assertEqual(state["node"], END)
        text = self.told()[0]
        self.assertIn("run `rm <path>`", text)
        self.assertNotIn("you have no `rm`", text)
        self.assertTrue(any(fnmatch.fnmatch("rm tmp.json", b[len("Bash("):-1]) for b in self.llm.allowed["implement"]))   # what it offers is allowed

    def test_through_the_graph_with_the_sandbox_off_the_text_is_what_it_was(self):
        self.run_factory(tf.happy_script(implement=tl.implement_leaving("tmp.json", drop_at=2)))
        text = self.told()[0]
        self.assertIn("you have no `rm`: run `python3 -c", text)
        self.assertNotIn("run `rm <path>`", text)
        self.assertFalse(any(b.startswith("Bash(rm") for b in self.llm.allowed["implement"]))


if __name__ == "__main__":
    unittest.main()
