"""The factory's own code and its tests pass the lint preflight (`ruff.toml`: pyflakes and the bugbear rules that find real bugs).

`ruff` is a development tool, not a dependency: the orchestrator is standard-library Python and runs without it. The
test is skipped when `ruff` is not on PATH or in `~/.local/bin`."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATHS = ["factory", "tests"]   # `bin/factory` is a shell wrapper, so it holds nothing for ruff to read


def find_ruff() -> str | None:
    return shutil.which("ruff") or (str(p) if (p := Path.home() / ".local" / "bin" / "ruff").is_file() else None)


class LintPreflight(unittest.TestCase):
    def test_ruff_finds_nothing(self):
        ruff = find_ruff()
        if ruff is None:
            self.skipTest("ruff is not installed (development tool only: `pipx install ruff`); the lint preflight was not run")
        done = subprocess.run([ruff, "check", "--no-cache", "--output-format", "concise", *PATHS], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, f"ruff check {' '.join(PATHS)} found problems:\n{done.stdout}{done.stderr}")


if __name__ == "__main__":
    unittest.main()
