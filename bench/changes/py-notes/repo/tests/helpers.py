import contextlib
import io
import os
import tempfile
import unittest

from notes.cli import main


class CliCase(unittest.TestCase):
    """Runs the CLI in-process against a throwaway database."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.db = os.path.join(self._dir.name, "db.json")
        self._old = os.environ.get("NOTES_TODAY")
        os.environ["NOTES_TODAY"] = "2024-03-05"
        self.addCleanup(self._restore)

    def _restore(self):
        if self._old is None:
            os.environ.pop("NOTES_TODAY", None)
        else:
            os.environ["NOTES_TODAY"] = self._old

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["--db", self.db] + list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()
