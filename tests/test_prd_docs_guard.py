"""The PRD-writing steps may write docs/PRD.md only; other files under docs/ that the session also touched are put back as HEAD has them."""
from __future__ import annotations

import json
import unittest

import test_factory as tf
from factory import cli, gitops
from factory.graph import END


class PrdDocsGuard(tf.Base):
    def prd_script(self, extra, **over):
        def prd(ws, n):
            tf.write(ws, "docs/PRD.md", f"# PRD v{n}\n")
            if n == 1:
                extra(ws)
            return {"summary": "ok"}
        return tf.happy_script(prd=prd, **over)

    def head_file(self, name):
        return gitops.git(self.ws, "show", f"HEAD:{name}")

    def events(self):
        path = self.ws / ".factory" / "events.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def test_the_event_kind_is_known(self):
        self.assertIn("prd_docs_restored", cli.EVENT_KINDS)

    def test_a_second_doc_edited_or_created_is_put_back_and_the_prd_is_kept(self):
        def extra(ws):
            tf.write(ws, "docs/decisions.md", "# Decisions\n\nchanged by the PRD writer\n")
            tf.write(ws, "docs/new.md", "created by the PRD writer\n")
        state, _ = self.run_factory(self.prd_script(extra))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("prd"), 1)   # no second session
        self.assertEqual(self.head_file("docs/decisions.md").strip(), "# Decisions")
        self.assertNotIn("docs/new.md", gitops.git(self.ws, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertFalse((self.ws / "docs/new.md").exists())
        self.assertIn("PRD v1", self.head_file("docs/PRD.md"))
        ev = [e for e in self.events() if e["kind"] == "prd_docs_restored"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(sorted(ev[0]["paths"]), ["docs/decisions.md", "docs/new.md"])
        self.assertNotIn("PRD writer", json.dumps(ev))

    def test_a_deleted_doc_comes_back(self):
        state, _ = self.run_factory(self.prd_script(lambda ws: (ws / "docs/research.md").unlink()))
        self.assertEqual(state["node"], END, state.get("failure"))
        self.assertEqual(self.llm.calls.count("prd"), 1)
        self.assertIn("use python", self.head_file("docs/research.md"))

    def test_a_change_outside_docs_still_fails_the_step(self):
        for name in ("src/app.py", "issues/001-x.md", ".github/x.yml", "README.md"):
            with self.subTest(name):
                self.tearDown(); self.setUp()
                state, _ = self.run_factory(self.prd_script(lambda ws, name=name: (tf.write(ws, "docs/decisions.md", "# edited\n"), tf.write(ws, name, "x"))))
                self.assertEqual(self.llm.calls.count("prd"), 2)   # the first session was thrown away
                self.assertEqual(self.head_file("docs/decisions.md").strip(), "# Decisions")
                self.assertFalse([e for e in self.events() if e["kind"] == "prd_docs_restored"])

    def test_without_a_prd_the_step_fails_as_before(self):
        def prd(ws, n):
            if n == 1:
                tf.write(ws, "docs/decisions.md", "# edited\n")
            else:
                tf.write(ws, "docs/PRD.md", "# PRD\n")
            return {"summary": "ok"}
        self.run_factory(tf.happy_script(prd=prd))
        self.assertEqual(self.llm.calls.count("prd"), 2)

    def test_another_step_that_edits_a_second_doc_still_fails(self):
        def decide(ws, n):
            tf.write(ws, "docs/decisions.md", "# Decisions\n")
            if n == 1:
                tf.write(ws, "docs/other.md", "x")
            return {"summary": "ok"}
        state, _ = self.run_factory(tf.happy_script(decide=decide))
        self.assertEqual(self.llm.calls.count("decide"), 2)
        self.assertNotIn("docs/other.md", gitops.git(self.ws, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_the_prompts_say_the_step_writes_the_prd_and_no_other_file(self):
        for name in ("prd", "prd_change"):
            text = (tf.ROOT / "prompts" / f"{name}.md").read_text()
            self.assertIn("This step changes `docs/PRD.md` and no other file", text, name)
            self.assertIn("do not edit or create", text, name)
            self.assertIn("any other file", text, name)
            self.assertIn("goes into the PRD itself", text, name)
        self.assertIn("`docs/decisions.md` or any other file", (tf.ROOT / "prompts" / "prd.md").read_text())   # the product's PRD step reads it
        self.assertNotIn("decisions.md", (tf.ROOT / "prompts" / "prd_change.md").read_text())   # a change run has none: its prompt never names it


if __name__ == "__main__":
    unittest.main()
