"""The orchestrator is standard-library Python on purpose (docs/adr/0001): a test reads every import in it.

Run: python3 -m unittest tests.test_source_rules
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "factory"


def python_files(root: Path = ROOT) -> list[Path]:
    """Every file of the orchestrator that is Python: the package, and `bin/factory` when it is a Python script. (Today it is a
    shell launcher: see `launcher_problems`.)"""
    files = sorted((root / PACKAGE).rglob("*.py"))
    launcher = root / "bin" / "factory"
    if launcher.is_file() and "python" in (launcher.read_text().splitlines() or [""])[0]:
        files.append(launcher)
    return files


def foreign_imports(source: str, filename: str = "<source>") -> list[tuple[int, str]]:
    """(line, top-level name) of every import in `source`, at any depth (inside functions, classes, `try`), whose top-level name is neither
    in the standard library nor the package itself. A relative import is the package. A call of `__import__` or
    `importlib.import_module` with a literal name is read too."""
    found = []
    for node in ast.walk(ast.parse(source, filename)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [(node.module or "").split(".")[0]]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            f = node.func
            if (isinstance(f, ast.Name) and f.id in ("__import__", "import_module")) or \
                    (isinstance(f, ast.Attribute) and f.attr == "import_module"):
                names = [node.args[0].value.split(".")[0]]
        found += [(node.lineno, n) for n in names if n not in sys.stdlib_module_names and n != PACKAGE]
    return sorted(found)


def problems(root: Path = ROOT) -> list[str]:
    out = []
    for path in python_files(root):
        for line, name in foreign_imports(path.read_text(), str(path)):
            out.append(f"{path.relative_to(root)}:{line} imports {name!r}, which is neither the standard library nor {PACKAGE}")
    return out


def launcher_problems(root: Path = ROOT) -> list[str]:
    """`bin/factory` is a shell script that starts the package: it must start nothing else."""
    launcher = root / "bin" / "factory"
    lines = [ln.strip() for ln in launcher.read_text().splitlines()]
    execs = [ln for ln in lines if "python" in ln and not ln.startswith("#")]
    if "python" in lines[0]:
        return []   # a Python script: parsed with the others
    return [] if len(execs) == 1 and "-m factory" in execs[0] else [f"bin/factory runs something other than `python3 -m factory`: {execs}"]


class StandardLibraryOnly(unittest.TestCase):
    def test_the_package_imports_nothing_but_the_standard_library_and_itself(self):
        files = python_files()
        self.assertGreater(len(files), 20, "the package was not found")
        self.assertEqual(problems(), [])

    def test_the_launcher_starts_the_package_and_nothing_else(self):
        self.assertEqual(launcher_problems(), [])

    def test_a_planted_import_is_caught_wherever_it_is(self):
        for label, source in {
            "top level": "import requests\n",
            "from": "from yaml import safe_load\n",
            "dotted": "import numpy.linalg\n",
            "inside a function": "def f():\n    import tomli\n",
            "inside a method, after a try": "class A:\n    def g(self):\n        try:\n            from attr import x\n        except ImportError:\n            pass\n",
            "literal __import__": "m = __import__('psutil')\n",
            "literal import_module": "import importlib\nm = importlib.import_module('rich.console')\n",
        }.items():
            with self.subTest(label):
                self.assertTrue(foreign_imports(source), source)

    def test_the_standard_library_and_the_package_pass(self):
        ok = "import os, json.tool\nfrom pathlib import Path\nfrom . import gate\nfrom .gate import x\nfrom factory import cli\nfrom __future__ import annotations\n" \
             "def f():\n    import tomllib\n    import importlib\n    importlib.import_module(name)\n"
        self.assertEqual(foreign_imports(ok), [])

    def test_a_planted_file_in_a_copy_of_the_tree_is_reported_with_its_place(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / PACKAGE / "sub").mkdir(parents=True)
            (root / "bin").mkdir()
            (root / "bin" / "factory").write_text("#!/usr/bin/env bash\nexec python3 -P -m factory \"$@\"\n")
            (root / PACKAGE / "ok.py").write_text("import json\n")
            (root / PACKAGE / "sub" / "bad.py").write_text("def f():\n    import requests\n")
            self.assertEqual(problems(root), [f"{PACKAGE}/sub/bad.py:2 imports 'requests', which is neither the standard library nor {PACKAGE}"])
            (root / "bin" / "factory").write_text("#!/usr/bin/env bash\nexec python3 -m something_else \"$@\"\n")
            self.assertTrue(launcher_problems(root))


if __name__ == "__main__":
    unittest.main()
