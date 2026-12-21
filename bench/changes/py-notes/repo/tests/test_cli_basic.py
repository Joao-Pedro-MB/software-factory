from tests.helpers import CliCase


class AddListShowTest(CliCase):
    def test_add_prints_id(self):
        self.assertEqual(self.run_cli("add", "first"), (0, "added #1\n", ""))

    def test_add_with_options(self):
        self.run_cli("add", "x", "--body", "b", "--tag", "A", "--tag", "a", "--priority", "5")
        code, out, _ = self.run_cli("show", "1")
        self.assertEqual(code, 0)
        self.assertIn("tags: a\n", out)
        self.assertIn("priority: 5", out)

    def test_add_uses_clock(self):
        self.run_cli("add", "x")
        self.assertIn("created: 2024-03-05", self.run_cli("show", "1")[1])

    def test_add_bad_priority(self):
        code, out, err = self.run_cli("add", "x", "--priority", "9")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "error: priority must be an integer from 1 to 5\n")

    def test_add_blank_title(self):
        self.assertEqual(self.run_cli("add", " ")[0], 1)

    def test_list_empty(self):
        self.assertEqual(self.run_cli("list"), (0, "(no notes)\n", ""))

    def test_list_in_id_order(self):
        self.run_cli("add", "b")
        self.run_cli("add", "a", "--tag", "t")
        self.assertEqual(
            self.run_cli("list")[1], "#1    p3  b\n#2    p3  a  [t]\n"
        )

    def test_list_sort_title_reverse(self):
        for t in ("b", "a", "c"):
            self.run_cli("add", t)
        out = self.run_cli("list", "--sort", "title", "--reverse")[1]
        self.assertEqual([l.split()[-1] for l in out.splitlines()], ["c", "b", "a"])

    def test_list_filters(self):
        self.run_cli("add", "Milk", "--tag", "shop", "--priority", "2")
        self.run_cli("add", "Roof", "--tag", "home", "--priority", "4")
        self.assertEqual(self.run_cli("list", "--tag", "SHOP")[1].count("\n"), 1)
        self.assertIn("Roof", self.run_cli("list", "--contains", "roo")[1])
        self.assertIn("Roof", self.run_cli("list", "--min-priority", "3")[1])
        self.assertEqual(self.run_cli("list", "--tag", "none")[1], "(no notes)\n")

    def test_show_missing(self):
        code, out, err = self.run_cli("show", "3")
        self.assertEqual((code, out, err), (1, "", "error: no note with id 3\n"))

    def test_show_bad_id_is_usage_error(self):
        self.assertEqual(self.run_cli("show", "abc")[0], 2)

    def test_unknown_sort_is_usage_error(self):
        self.assertEqual(self.run_cli("list", "--sort", "size")[0], 2)
