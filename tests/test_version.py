"""One version: `factory.__version__` is what `factory --version` prints and what `pyproject.toml` says."""
from __future__ import annotations

import contextlib
import io
import tomllib
import unittest
from pathlib import Path

import factory
from factory import cli

ROOT = Path(__file__).resolve().parent.parent


class Version(unittest.TestCase):
    def test_pyproject_says_the_version_of_the_package(self):
        meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(meta["version"], factory.__version__)

    def test_the_flag_prints_it_and_exits_zero(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            cli.main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"factory {factory.__version__}")

    def test_the_wrapper_runs_it(self):
        import subprocess
        done = subprocess.run([str(ROOT / "bin" / "factory"), "--version"], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, f"factory {factory.__version__}"))


if __name__ == "__main__":
    unittest.main()
