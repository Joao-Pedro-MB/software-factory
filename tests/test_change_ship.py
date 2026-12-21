"""The end of a change run: the clean branch, the project's tests on it, the report, and the delivery into the owner's repository
(`change.ship`, `factory deliver`, `--no-deliver`, the lines the command ends with). A fake model, real git, a real test gate.

`test_change` is imported as a module, so that its test classes are not collected a second time here.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import test_change as tc
import test_factory as tf
from factory import bench, change, deliver, holdout, nodes, sandbox

sh = tc.sh
REVIEW_OK = lambda ws, n: {"verdict": "ship", "summary": "good", "findings": []}


class ShipBase(tc.ChangeBase):
    """An owner's repository with files at the factory's paths (and a `CLAUDE.md`, a settings file, bytecode), and a whole run with the fake model."""
    extras = ("claude", "settings", "prd", "issue", "pyc")

    def implement(self, ws, n):
        tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def go(self, *argv, **over):
        self.cfg["use_holdouts"] = True   # as the default configuration has it: a complete change was checked by scenarios that failed on the base
        script = self.script(**{"implement": self.implement, "holdout": tc.writer(tc.NEW_BYE, tc.BYE_B), "review": REVIEW_OK, **over})
        return self.change("add a farewell", *argv, script=script)

    def ls(self, repo: Path, rev: str) -> dict[str, tuple[str, str]]:
        out = {}
        for rec in sh(repo, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
            if rec:
                meta, path = rec.split("\t", 1)
                mode, _, oid = meta.split()
                out[path] = (mode, oid)
        return out

    def delivered_ref(self, name: str = "factory/farewell") -> str:
        return f"refs/heads/{name}"


class Delivered(ShipBase):
    def test_the_delivered_ref_is_the_targets_tree_plus_the_changes_files_and_nothing_of_the_factory(self):
        self.assertEqual(self.go(), 0, self.out + self.err)
        state, ch = self.state(), self.state()["change"]
        self.assertEqual((state["node"], state["outcome"]), ("END", "complete"))
        was, got = self.ls(self.target, ch["target_rev"]), self.ls(self.target, self.delivered_ref())
        changed = {p for p in set(was) | set(got) if was.get(p) != got.get(p)}
        self.assertEqual(changed, {"app.py", "tests/test_bye.py"})
        for owner in ("CLAUDE.md", ".claude/settings.json", "docs/PRD.md", "issues/001-x.md", "__pycache__/x.pyc"):
            self.assertEqual(got[owner], was[owner], owner)   # the owner's own files at the factory's and the protected paths, blob and mode
        for path in got:
            self.assertFalse(change.is_factory_path(path) and path not in was, path)
        self.assertNotIn("docs/IDEA.md", got)
        self.assertEqual(sh(self.target, "rev-parse", f"{self.delivered_ref()}^"), ch["target_rev"])
        self.assertEqual(ch["delivered"], {"ref": self.delivered_ref(), "sha": sh(self.target, "rev-parse", self.delivered_ref())})
        self.assertEqual(ch["result_commit"], ch["delivered"]["sha"])
        self.assertEqual(sh(self.cws(), "rev-parse", "refs/heads/change/farewell"), ch["result_commit"])
        self.assertTargetUntouched()
        self.assertEqual(sh(self.target, "symbolic-ref", "HEAD"), "refs/heads/main")

    def test_the_target_changes_in_no_way_but_the_one_new_ref(self):
        sh(self.target, "branch", "other")
        (self.target / "dirty.txt").write_text("the owner's work in progress\n")
        (self.target / "app.py").write_text("# edited\n" + tc.APP)
        sh(self.target, "add", "dirty.txt")
        before = tc.files_of(self.target), (self.target / ".git" / "index").read_bytes(), sh(self.target, "status", "--porcelain=v2", "--branch")
        refs = [l for l in sh(self.target, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()]
        self.assertEqual(self.go(), 0, self.out + self.err)
        after = tc.files_of(self.target), (self.target / ".git" / "index").read_bytes(), sh(self.target, "status", "--porcelain=v2", "--branch")
        self.assertEqual(after, before)
        now = sh(self.target, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
        self.assertEqual([l for l in now if "refs/heads/factory/" not in l], refs)
        self.assertEqual(len(now), len(refs) + 1)
        self.assertFalse((self.target / ".git" / "FETCH_HEAD").exists())

    def test_the_command_ends_by_saying_what_was_delivered_where_and_how_to_look_at_and_merge_it(self):
        self.assertEqual(self.go(), 0)
        t, rev = str(self.target), self.state()["change"]["target_rev"][:12]
        self.assertIn("farewell: CHANGE READY change/farewell", self.out)
        self.assertIn(f"delivered: refs/heads/factory/farewell in {t}", self.out)
        self.assertIn(f"git -C {t} log --oneline {rev}..factory/farewell", self.out)
        self.assertIn(f"git -C {t} merge factory/farewell", self.out)
        self.assertIn(f"target:    {t} at {rev}", self.out)
        self.assertIn("docs/FACTORY-REPORT.md", self.out)
        self.assertNotIn("SHIPPED", self.out)
        self.assertEqual(self.main("status", "farewell"), 0)
        self.assertIn(f"delivered: refs/heads/factory/farewell in {t}", self.out)

    def test_the_report_on_the_work_branch_says_what_the_change_was_made_on_and_how_to_fetch_it(self):
        self.go()
        ws = self.cws()
        report = sh(ws, "show", "HEAD:docs/FACTORY-REPORT.md")
        ch = self.state()["change"]
        self.assertEqual(sh(ws, "log", "-1", "--format=%s"), "docs(factory): factory report")
        for text in ("**Outcome:** complete", "## The change", f"Project: target at {ch['target_rev'][:12]}", "The project's tests: 1 at the base, 2 now",
                     "Files set aside by the intake: 3 removed", "2 moved", f"Test command: `{tf.TEST_CMD}`", "refs/heads/factory/farewell",
                     f"To fetch it by hand: `git -C {self.target} fetch --no-tags {ws} refs/heads/change/farewell:refs/heads/factory/farewell`"):
            self.assertIn(text, report)
        self.assertNotIn("--test-cmd", report)
        self.assertNotIn("FACTORY-REPORT.md", self.tracked_clean())
        self.assertNotIn("docs/changes", "\n".join(self.tracked_clean()))   # a project the factory did not build keeps no record in its tree

    def tracked_clean(self) -> list[str]:
        return sh(self.cws(), "ls-tree", "-r", "--name-only", "refs/heads/change/farewell").splitlines()

    def test_the_operator_naming_the_test_command_is_said_in_the_report(self):
        self.go("--test-cmd", tf.TEST_CMD)
        self.assertIn("named by the operator with --test-cmd", sh(self.cws(), "show", "HEAD:docs/FACTORY-REPORT.md"))

    def test_a_partial_outcome_is_delivered_with_the_partial_suffix_and_exits_2(self):
        with mock.patch.object(nodes, "partial_reasons", return_value=["1 issue(s) blocked"]):
            self.assertEqual(self.go(), 2, self.out + self.err)
        self.assertEqual(self.state()["change"]["delivered"]["ref"], "refs/heads/factory/farewell-partial")
        self.assertTrue(sh(self.target, "rev-parse", "refs/heads/factory/farewell-partial"))
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory/farewell"), "")
        self.assertIn("(partial)", self.out)
        self.assertIn("partial:   1 issue(s) blocked", self.out)

    def test_a_tree_that_is_the_targets_after_the_factorys_paths_are_out_has_nothing_to_deliver(self):
        def implement(ws, n):
            tf.write(ws, "docs/review-9.md", "notes only\n")
            return {"done": True, "summary": "notes"}
        self.assertEqual(self.go(implement=implement), 2, self.out + self.err)   # nothing delivered, and the scenarios of the change fail on a tree that has only notes: partial
        ch = self.state()["change"]
        self.assertNotIn("delivered", ch)
        self.assertIn("nothing to deliver", ch["not_delivered"])
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")
        self.assertIn("nothing was delivered", self.out)


class NotDelivered(ShipBase):
    def test_no_deliver_leaves_the_ref_unmade_and_factory_deliver_makes_it_later(self):
        self.assertEqual(self.go("--no-deliver"), 0, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")
        self.assertEqual(ch["not_delivered"], "--no-deliver")
        self.assertTrue(ch["clean_ok"])
        self.assertIn("factory deliver farewell", self.out)
        self.assertIn(f"git -C {self.target} fetch --no-tags", self.out)
        self.assertEqual(self.main("deliver", "farewell"), 0, self.out + self.err)
        self.assertIn("delivered refs/heads/factory/farewell", self.out)
        ch = self.state()["change"]
        self.assertEqual(ch["delivered"]["sha"], ch["result_commit"])
        self.assertNotIn("not_delivered", ch)
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell"), ch["result_commit"])
        self.assertEqual(self.main("deliver", "farewell"), 0)   # the same again is ok
        self.assertTargetUntouched()

    def test_deliver_as_another_name_under_factory_and_never_outside_it(self):
        self.go("--no-deliver")
        for bad in ("refs/heads/main", "main", "refs/tags/factory/x", "refs/heads/factory/", "factory/../main", "refs/heads/factory/a b"):
            self.assertEqual(self.main("deliver", "farewell", "--as", bad), 1, bad)
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads"), sh(self.target, "for-each-ref", "refs/heads/main"))
        self.assertEqual(self.main("deliver", "farewell", "--as", "factory/mine"), 0, self.out + self.err)
        self.assertTrue(sh(self.target, "rev-parse", "refs/heads/factory/mine"))
        self.assertEqual(self.state()["change"]["delivered"]["ref"], "refs/heads/factory/mine")

    def test_a_run_that_did_not_end_or_has_nothing_clean_is_not_delivered(self):
        self.change("add a farewell", "--pause-after", "plan_review", script=self.script())
        self.assertEqual(self.main("deliver", "farewell"), 1)
        self.assertIn("not a finished change run", self.out)

    def test_a_clean_tree_whose_tests_fail_is_not_delivered_and_the_outcome_is_partial(self):
        def implement(ws, n):   # green on the work branch, where the survey is; red where it is not
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_needs_survey.py", "import pathlib, unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                     "        self.assertTrue((pathlib.Path(__file__).resolve().parent.parent / 'docs' / 'SURVEY.md').exists())\n")
            return {"done": True, "summary": "did it"}
        self.assertEqual(self.go(implement=implement), 2, self.out + self.err)
        state, ch = self.state(), self.state()["change"]
        self.assertEqual(state["outcome"], "partial")
        self.assertTrue(state["partial_reasons"][-1].startswith(change.CLEAN_RED), state["partial_reasons"])
        self.assertEqual(bench.partial_codes(state), ["clean_red"])
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")
        self.assertFalse(ch["clean_ok"])
        self.assertNotIn("delivered", ch)
        self.assertIn(change.CLEAN_RED, ch["not_delivered"])
        self.assertEqual(self.main("deliver", "farewell"), 1)
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")
        self.assertTargetUntouched()

    def clean_tree_trouble(self, unsound: bool) -> None:
        def implement(ws, n):   # green on the work branch, where the survey is; red where it is not
            tf.write(ws, "app.py", tc.APP + "\n\ndef bye(name):\n    return f'bye {name}'\n")
            tf.write(ws, "tests/test_needs_survey.py", "import pathlib, unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                     "        self.assertTrue((pathlib.Path(__file__).resolve().parent.parent / 'docs' / 'SURVEY.md').exists())\n")
            return {"done": True, "summary": "did it"}
        real_clean = change._clean
        unsoundly = lambda ctx, state, head: (lambda c, t, p: (c, t, ["the tree has a stray link"]))(*real_clean(ctx, state, head))   # noqa: E731
        with mock.patch.object(change, "dropped_edits", return_value=["owner.txt"]), mock.patch.object(change, "_clean", unsoundly if unsound else real_clean):
            self.assertEqual(self.go(implement=implement), 2, self.out + self.err)
        state, ch = self.state(), self.state()["change"]
        self.assertIn("cannot deliver", state["partial_reasons"][-1])   # the sentence about dropped edits is still in the report, last
        self.assertIn(change.CLEAN_UNSOUND if unsound else change.CLEAN_RED, ch["not_delivered"])
        self.assertNotIn("cannot deliver", ch["not_delivered"])

    def test_a_red_clean_tree_is_not_delivered_for_that_reason_even_when_edits_were_dropped_too(self):
        self.clean_tree_trouble(False)

    def test_an_unsound_clean_tree_is_not_delivered_for_that_reason_even_when_edits_were_dropped_too(self):
        self.clean_tree_trouble(True)


class Refused(ShipBase):
    def test_a_ref_that_exists_with_other_content_is_refused_and_the_outcome_stands(self):
        sh(self.target, "branch", "factory/farewell")
        mine = sh(self.target, "rev-parse", "refs/heads/factory/farewell")
        self.before = self.snapshot(self.target)
        self.assertEqual(self.go(), 0, self.out + self.err)
        state = self.state()
        self.assertEqual(state["outcome"], "complete")
        refused = state["change"]["delivery_refused"]
        self.assertEqual(refused["ref"], "refs/heads/factory/farewell")
        self.assertIn("exists", refused["reason"])
        self.assertNotIn("delivered", state["change"])
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell"), mine)
        self.assertIn("delivery:  REFUSED, the run's outcome stands", self.out)
        self.assertIn("factory deliver farewell --as refs/heads/factory/farewell-2", self.out)
        self.assertIn(f"by hand:   git -C {self.target} fetch --no-tags", self.out)
        self.assertEqual(self.main("deliver", "farewell"), 1)
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell"), mine)
        self.assertEqual(self.main("deliver", "farewell", "--as", "factory/farewell-2"), 0, self.out + self.err)
        self.assertNotIn("delivery_refused", self.state()["change"])
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell-2"), self.state()["change"]["result_commit"])
        self.assertEqual(sh(self.target, "rev-parse", "refs/heads/factory/farewell"), mine)

    def test_the_ref_checked_out_in_the_owners_checkout_is_refused_too(self):
        sh(self.target, "checkout", "-q", "-b", "factory/farewell")
        self.before = self.snapshot(self.target)
        self.assertEqual(self.go(), 0, self.out + self.err)
        self.assertIn("delivery_refused", self.state()["change"])
        self.assertTargetUntouched()


class Resume(ShipBase):
    """A kill at each step of the end: the run goes on from the node and ends as an unbroken one would, with the same commits."""

    def killed(self, target, name: str):
        with mock.patch.object(*target, side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.go()
        self.assertNotEqual(self.state()["node"], "END", name)

    def end(self):
        self.assertEqual(self.main("resume", "farewell"), 0, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual(self.state()["node"], "END")
        self.assertEqual(ch["delivered"]["sha"], sh(self.target, "rev-parse", "refs/heads/factory/farewell"))
        self.assertEqual(ch["result_commit"], ch["delivered"]["sha"])
        self.assertEqual(sh(self.cws(), "log", "--format=%s", "work/farewell").count("docs(factory): factory report"), 1)
        return ch

    def test_before_the_clean_branch(self):
        self.killed((deliver, "clean_branch"), "clean")
        self.end()

    def test_after_the_clean_branch_before_the_delivery(self):
        self.killed((deliver, "deliver"), "deliver")
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), "")
        self.assertTrue(sh(self.cws(), "rev-parse", "refs/heads/change/farewell"))
        made = sh(self.cws(), "rev-parse", "refs/heads/change/farewell")
        ch = self.end()
        self.assertEqual(ch["result_commit"], made)   # the clean branch is built again to the same commits
        self.assertEqual(sh(self.target, "rev-list", "--count", f"{ch['target_rev']}..refs/heads/factory/farewell"), "1")

    def test_after_the_delivery_before_the_report_and_the_state(self):
        real = nodes.put

        def put(ws, path, text):
            if path.name == "FACTORY-REPORT.md":
                raise KeyboardInterrupt
            return real(ws, path, text)
        with mock.patch.object(nodes, "put", put):
            with self.assertRaises(KeyboardInterrupt):
                self.go()
        delivered = sh(self.target, "rev-parse", "refs/heads/factory/farewell")   # the ref is made, nothing says so yet
        self.assertEqual(self.state()["change"]["delivered"]["sha"], delivered)   # recorded after it happened, and kept by the interrupt
        ch = self.end()
        self.assertEqual(ch["delivered"]["sha"], delivered)

    def test_a_ship_that_is_run_again_after_it_ended_changes_nothing(self):
        self.assertEqual(self.go(), 0)
        ws, was = self.cws(), self.state()
        heads = sh(ws, "for-each-ref", "--format=%(refname) %(objectname)")
        count = int(sh(ws, "rev-list", "--count", "work/farewell"))
        refs = sh(self.target, "for-each-ref", "--format=%(refname) %(objectname)")
        path = sandbox.run_dir(self.cfg, ws) / "state.json"
        again = json.loads(path.read_text())
        again["node"] = "ship"
        for k in ("outcome", "partial_reasons"):
            again.pop(k)
        again["change"] = {k: v for k, v in again["change"].items() if k not in ("delivered", "result_commit", "clean_ok", "dest_ref", "clean_branch")}
        path.write_text(json.dumps(again))
        self.assertEqual(self.main("resume", "farewell"), 0, self.out + self.err)
        now = self.state()
        now_heads = sh(ws, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
        self.assertEqual([l for l in now_heads if "/work/" not in l], [l for l in heads.splitlines() if "/work/" not in l])
        self.assertLessEqual(int(sh(ws, "rev-list", "--count", "work/farewell")) - count, 1)   # at most one more report commit (its run metrics differ)
        self.assertEqual(sh(self.target, "for-each-ref", "--format=%(refname) %(objectname)"), refs)
        self.assertEqual(now["change"]["delivered"], was["change"]["delivered"])
        self.assertEqual(now["outcome"], "complete")


class ShippedProduct(tc.ChangeBase):
    """The target is a project the factory built: the clean branch also carries the change's PRD and the report, and the product's own are as they were."""

    def cfg_ws(self, slug: str) -> Path:
        return Path(self.cfg["builds_dir"]) / slug

    def script(self, **over):
        self.cfg["use_holdouts"] = True
        return super().script(**{"prd": tc.prd_writer(tc.change_prd(first=3)), "implement": self.implement, "review": REVIEW_OK,
                                 "holdout": tc.writer(tc.scenario("US-3.1", "python3 -c \"from bye import bye; print(bye())\"", {"exit_code": 0, "stdout_contains": ["bye"]}),
                                                     tc.scenario("US-3.2", "python3 -c \"from bye import bye; print(bye())\"", {"exit_code": 0, "stdout_contains": ["bye"]})), **over})

    def implement(self, ws, n):
        tf.write(ws, "bye.py", "def bye():\n    return 'bye'\n")
        tf.add_test(ws, "bye")
        return {"done": True, "summary": "did it"}

    def setUp(self):
        tc.ChangeOfAProduct.setUp(self)

    def test_the_record_travels_with_the_product_and_the_products_own_documents_are_as_they_were(self):
        self.assertEqual(self.change("add a farewell"), 0, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual(ch["kind"], "A")
        was, got = (self.ls(rev) for rev in (ch["target_rev"], "refs/heads/factory/farewell"))
        added = sorted(set(got) - set(was))
        self.assertEqual(added, ["bye.py", "docs/changes/farewell/CHANGE.md", "docs/changes/farewell/PRD.md", "tests/test_bye.py"])
        self.assertEqual(got["docs/PRD.md"], was["docs/PRD.md"])
        self.assertEqual(got[".factory/contract.json"], was[".factory/contract.json"])
        prd = sh(self.target, "show", "refs/heads/factory/farewell:docs/changes/farewell/PRD.md")
        self.assertTrue(prd.startswith("Kind: feature"), prd)
        self.assertIn("US-3.1", prd)
        report = sh(self.target, "show", "refs/heads/factory/farewell:docs/changes/farewell/CHANGE.md")
        self.assertIn("# Change farewell", report)   # 2026-12-18: the record is CHANGE.md, which has nothing of the run's time or cost
        self.assertIn("kind A", report)
        self.assertIn("Hidden checks (ids): US-3.1, US-3.2", report)
        self.assertNotRegex(report, r"(?i)cost|seconds|\$\d")
        self.assertEqual(sh(self.target, "log", "-1", "--format=%s", "refs/heads/factory/farewell"), change.RECORD_SUBJECT)
        self.assertEqual(sh(self.target, "rev-list", "--count", f"{ch['target_rev']}..refs/heads/factory/farewell"), "2")
        self.assertEqual(self.state()["change"]["delivered"]["sha"], ch["result_commit"])
        self.assertTargetUntouched()


    def store(self, name):
        return holdout.load(holdout.store_for(self.cfg, self.cfg_ws(name)))

    def test_a_delivered_complete_change_leaves_the_store_the_next_change_reads_and_the_old_one_aside(self):
        old = [sc["id"] for sc in self.store("old")["scenarios"]] if self.store("old") else None
        self.assertEqual(self.change("add a farewell"), 0, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual(ch["next_store"], 2)
        self.assertEqual([sc["id"] for sc in self.store("old")["scenarios"]], ["US-3.1", "US-3.2"])   # by the target's name, which `regression` reads
        if old is not None:
            self.assertEqual([sc["id"] for sc in self.store("old.before-farewell")["scenarios"]], old)
        self.assertIn("This change is a feature that alters nothing the project already has", self.report())

    def test_a_partial_change_leaves_the_store_as_it_was(self):
        before = self.store("old")
        def implement(ws, n):
            tf.write(ws, "bye.py", "def bye():\n    return 'nope'\n")
            tf.add_test(ws, "bye")
            return {"done": True, "summary": "did it"}
        self.assertEqual(self.change("add a farewell", script=self.script(implement=implement, holdout=tc.writer(tc.scenario(
            "US-3.1", "python3 -c \"from bye import bye; print(bye())\"", {"exit_code": 0, "stdout_contains": ["bye"]})))), 2, self.out + self.err)
        self.assertNotIn("next_store", self.state()["change"])
        self.assertEqual(self.store("old"), before)

    def test_no_deliver_writes_nothing_until_factory_deliver_delivers_a_complete_run(self):
        before = self.store("old")
        self.assertEqual(self.change("add a farewell", "--no-deliver"), 0, self.out + self.err)
        self.assertNotIn("next_store", self.state()["change"])
        self.assertEqual(self.store("old"), before)
        self.assertEqual(self.main("deliver", "farewell"), 0, self.out + self.err)
        self.assertEqual(self.state()["change"]["next_store"], 2)
        self.assertEqual([sc["id"] for sc in self.store("old")["scenarios"]], ["US-3.1", "US-3.2"])


    def kill_after_the_delivery(self, script=None):
        class Killed(BaseException):
            pass
        real = nodes.commit

        def commit(ctx, message, *a, **k):
            if message == "docs(factory): factory report":
                raise Killed()
            return real(ctx, message, *a, **k)
        try:
            with mock.patch.object(nodes, "commit", commit):
                self.change("add a farewell", script=script)
        except Killed:
            pass
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory").count("refs/heads/factory/"), 1)   # the delivery was made

    def test_a_kill_after_the_delivery_is_resumed_without_refusing_its_own_delivery(self):
        self.kill_after_the_delivery()
        path = sandbox.run_dir(self.cfg, self.cws()) / "state.json"
        st = json.loads(path.read_text())
        self.assertEqual(st["node"], "ship")
        st.setdefault("node_seconds", {}).setdefault("ship", {})["gate"] = 100.0   # a gate that took another time on the second run
        path.write_text(json.dumps(st))
        refs = sh(self.target, "for-each-ref", "refs/heads/factory")
        self.assertEqual(self.main("resume", "farewell"), 0, self.out + self.err)
        ch = self.state()["change"]
        self.assertIsNone(ch.get("delivery_refused"))
        self.assertEqual(ch["delivered"]["sha"], ch["result_commit"])
        self.assertEqual(sh(self.target, "for-each-ref", "refs/heads/factory"), refs)

    def test_a_resume_delivers_under_the_name_it_began_with_when_the_outcome_changed_meanwhile(self):
        self.kill_after_the_delivery()
        self.assertIn("refs/heads/factory/farewell", sh(self.target, "for-each-ref", "refs/heads/factory"))
        holdout.save(holdout.store_for(self.cfg, self.cws()), {"scenarios": [tc.scenario(i, "false", {"exit_code": 0}) for i in ("US-3.1", "US-3.2")], "uncovered": []})
        self.main("resume", "farewell")
        self.assertEqual(self.state()["outcome"], "partial")   # this resume would have named the branch -partial
        ch = self.state()["change"]
        self.assertEqual(ch["delivered"]["ref"], "refs/heads/factory/farewell")
        self.assertIn("the name stays", ch["ref_kept"])
        self.assertNotIn("farewell-partial", sh(self.target, "for-each-ref", "--format=%(refname)", "refs/heads/factory"))

    def report(self):
        return sh(self.cfg_ws("farewell"), "show", "HEAD:docs/FACTORY-REPORT.md")

    def ls(self, rev: str) -> dict[str, tuple[str, str]]:
        out = {}
        for rec in sh(self.target, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
            if rec:
                meta, path = rec.split("\t", 1)
                out[path] = tuple(meta.split()[::2])
        return out

class DeliveredIsJudged(ShipBase):
    """What is delivered is what was judged: the owner's own docs are theirs to change, the scenarios the outcome reads run on the clean tree, and
    a scenario that reads a factory file shows nothing."""
    extras = ()

    def setUp(self):
        super().setUp()
        tf.write(self.target, "docs/decisions.md", "# Owner's decisions\n\n- use stdlib only\n")
        sh(self.target, "add", "-A")
        sh(self.target, "commit", "-q", "-m", "owner docs")
        self.before = self.snapshot(self.target)

    def implement(self, ws, n):
        super().implement(ws, n)
        tf.write(ws, "docs/decisions.md", "# Owner's decisions\n\n- use stdlib only\n- farewell added\n")
        return {"done": True, "summary": "did it"}

    def test_a_change_to_the_owners_decisions_file_is_delivered(self):
        decided = tc.scenario("US-1.2", "grep -q 'farewell added' docs/decisions.md", {"exit_code": 0})
        self.assertEqual(self.go(holdout=tc.writer(tc.NEW_BYE, decided)), 0, self.out + self.err)
        self.assertIn("farewell added", sh(self.target, "show", f"{self.delivered_ref()}:docs/decisions.md"))
        self.assertEqual(self.state()["partial_reasons"], [])

    def test_a_scenario_that_passes_only_on_the_work_branch_makes_the_run_partial_and_says_so(self):
        only_here = tc.scenario("US-1.2", "test -f docs/SURVEY.md", {"exit_code": 0})   # a file of the factory's: not in what is delivered
        self.assertEqual(self.go(holdout=tc.writer(tc.NEW_BYE, only_here)), 2, self.out + self.err)
        ho = self.state()["holdout"]
        self.assertEqual(ho["not_on_clean"], ["US-1.2"])
        self.assertEqual(ho["passed_ids"], ["US-1.1"])
        reasons = self.state()["partial_reasons"]
        self.assertTrue(any("1 hidden scenario(s) pass on the work branch and fail on the delivered tree" in r and "US-1.2" in r for r in reasons), reasons)
        self.assertEqual(bench.partial_codes({"partial_reasons": reasons}).count("clean_scenarios"), 1)

    def test_a_scenario_that_reads_a_file_of_the_factorys_is_not_evidence_the_change_was_made(self):
        vacuous = tc.scenario("US-1.1", "grep -q US-1.1 docs/PRD.md", {"exit_code": 0})   # fails on the project as it was only because the PRD is not there
        self.assertEqual(self.go(holdout=tc.writer(vacuous, tc.BYE_B)), 2, self.out + self.err)
        self.assertEqual(self.state()["change"]["green_at_base"], [])
        self.assertTrue(any("have no hidden check" in r and "US-1.1" in r for r in self.state()["partial_reasons"]), self.state()["partial_reasons"])

    def test_a_scenario_that_could_not_be_run_on_the_base_is_unknown_there_and_shows_nothing(self):
        missing = tc.scenario("US-1.1", "no-such-command-xyz", {"exit_code": 0})
        self.assertEqual(self.go(holdout=tc.writer(missing, tc.BYE_B)), 2, self.out + self.err)
        ch = self.state()["change"]
        self.assertEqual((ch["unknown_at_base"], ch["green_at_base"], ch["dropped_at_base"]), (["US-1.1"], [], []))
        self.assertTrue(any("could not be run on the project as it was" in r for r in self.state()["partial_reasons"]), self.state()["partial_reasons"])

    def test_an_edit_to_the_owners_set_aside_copy_that_is_not_delivered_is_a_partial_reason(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        ws, ch = self.cws(), self.state()["change"]
        self.assertEqual(change.dropped_edits(ws, ch, __import__("factory.gitops", fromlist=["x"]).head_tree(ws)), [])
        tf.write(ws, ".factory/base/notes.txt", "edited by a session\n")
        sh(ws, "add", "-A")
        sh(ws, "commit", "-q", "-m", "edit")
        self.assertEqual(change.dropped_edits(ws, ch, __import__("factory.gitops", fromlist=["x"]).head_tree(ws)), [".factory/base/notes.txt"])

    def test_the_prd_is_told_which_files_of_the_owner_it_cannot_change_and_the_report_repeats_what_it_says(self):
        self.assertEqual(self.change("add a farewell", "--pause-after", "plan_review"), 3)
        self.assertNotIn("cannot change", dict(self.llm.prompts)["prd"])   # this owner has no file at a factory path
        state = {"change": {"moved": ["docs/PRD.md", "docs/review-1.md", ".factory/contract.json"]}}
        note = change.cannot_change_note(state)
        self.assertIn("`docs/PRD.md`", note)
        self.assertIn("`docs/review-1.md`", note)
        self.assertNotIn("contract", note)
        self.assertEqual(change.cannot_change_note({"change": {"moved": []}}), "")
        ws = self.cws()
        tf.write(ws, "docs/PRD.md", "Kind: fix\n\n## Files this run cannot change\n\n- docs/PRD.md: the request asks to edit it\n\n## Other\n\nx\n")
        self.assertEqual(change.cannot_change_section(ws), ["## Files of the owner's this run could not change", "", "- docs/PRD.md: the request asks to edit it", ""])


class PrdToldOfSetAside(ShipBase):
    def test_the_prd_prompt_lists_the_owners_files_at_factory_paths(self):
        self.go("--pause-after", "plan_review")
        prompt = dict(self.llm.prompts)["prd"]
        self.assertIn("this run cannot change them", prompt)
        self.assertIn("`docs/PRD.md`", prompt)



if __name__ == "__main__":
    unittest.main()
