import csv
import io
import os

from tests.helpers import CliCase


class ExportTest(CliCase):
    def setUp(self):
        super().setUp()
        self.run_cli("add", "Milk, eggs", "--body", 'say "hi"\nnow', "--tag", "a", "--tag", "b")
        self.run_cli("add", "Plain", "--priority", "1")

    def test_stdout_csv(self):
        code, out, _ = self.run_cli("export")
        self.assertEqual(code, 0)
        rows = list(csv.reader(io.StringIO(out)))
        self.assertEqual(rows[0], ["id", "title", "body", "tags", "priority", "created"])
        self.assertEqual(rows[1], ["1", "Milk, eggs", 'say "hi"\nnow', "a;b", "3", "2024-03-05"])
        self.assertEqual(rows[2][:2], ["2", "Plain"])

    def test_out_file(self):
        target = os.path.join(os.path.dirname(self.db), "out.csv")
        code, out, _ = self.run_cli("export", "--out", target)
        self.assertEqual((code, out), (0, "exported 2 notes to %s\n" % target))
        with open(target, newline="") as fh:
            self.assertEqual(len(list(csv.reader(fh))), 3)

    def test_out_unwritable(self):
        code, _, err = self.run_cli("export", "--out", os.path.join(self.db, "x", "y.csv"))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error: cannot write"))

    def test_empty_db_has_header_only(self):
        os.unlink(self.db)
        self.assertEqual(self.run_cli("export")[1], "id,title,body,tags,priority,created\n")
