from tests.helpers import CliCase


class EditDeleteTest(CliCase):
    def setUp(self):
        super().setUp()
        self.run_cli("add", "one", "--body", "old")
        self.run_cli("add", "two")

    def test_edit_title_body_priority(self):
        code, out, _ = self.run_cli("edit", "1", "--title", "uno", "--body", "new", "--priority", "1")
        self.assertEqual((code, out), (0, "edited #1\n"))
        shown = self.run_cli("show", "1")[1]
        self.assertIn("#1 uno", shown)
        self.assertTrue(shown.endswith("new\n"))
        self.assertIn("priority: 1", shown)

    def test_edit_without_changes(self):
        code, _, err = self.run_cli("edit", "1")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error: nothing to edit"))

    def test_edit_missing(self):
        self.assertEqual(self.run_cli("edit", "8", "--title", "x")[0], 1)

    def test_edit_keeps_other_note(self):
        self.run_cli("edit", "1", "--title", "uno")
        self.assertIn("#2 two", self.run_cli("show", "2")[1])

    def test_delete(self):
        self.assertEqual(self.run_cli("delete", "2"), (0, "deleted #2\n", ""))
        self.assertEqual(self.run_cli("show", "2")[0], 1)

    def test_delete_missing(self):
        code, _, err = self.run_cli("delete", "5")
        self.assertEqual((code, err), (1, "error: no note with id 5\n"))

    def test_delete_last_then_add(self):
        self.run_cli("delete", "2")
        self.assertEqual(self.run_cli("add", "three")[1], "added #2\n")


class TagTest(CliCase):
    def setUp(self):
        super().setUp()
        self.run_cli("add", "one")

    def test_tag(self):
        self.assertEqual(self.run_cli("tag", "1", "Work"), (0, "tagged #1 with work\n", ""))
        self.assertIn("tags: work", self.run_cli("show", "1")[1])

    def test_tag_twice(self):
        self.run_cli("tag", "1", "work")
        self.assertEqual(self.run_cli("tag", "1", "work")[1], "#1 already has tag work\n")

    def test_untag(self):
        self.run_cli("tag", "1", "work")
        self.assertEqual(self.run_cli("tag", "1", "work", "--remove")[1], "untagged #1 from work\n")
        self.assertIn("tags: (none)", self.run_cli("show", "1")[1])

    def test_untag_absent(self):
        code, _, err = self.run_cli("tag", "1", "x", "--remove")
        self.assertEqual((code, err), (1, "error: note #1 does not have tag x\n"))

    def test_tag_invalid(self):
        self.assertEqual(self.run_cli("tag", "1", "a b")[0], 1)
