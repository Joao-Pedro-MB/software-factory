"""The helper modules `factory/nodes.py` re-exports: none imports `nodes`, and each name is the same object in `nodes` and in its module,
so a caller of `nodes.<name>` and a test that patches it there keep working.

Run: python3 -m unittest tests.test_nodes_split
"""
from __future__ import annotations

import ast
import importlib
import unittest
from pathlib import Path

from factory import nodes

PACKAGE = Path(__file__).resolve().parent.parent / "factory"
# the module names nodes.py re-exports from (each such import line is marked as a deliberate re-export for the lint)
SPLIT = sorted({n.module for n in ast.parse((PACKAGE / "nodes.py").read_text()).body
                if isinstance(n, ast.ImportFrom) and n.level == 1 and n.module and (PACKAGE / f"{n.module}.py").is_file()
                and n.module not in {"gate", "graph"}} & {p.stem for p in PACKAGE.glob("*.py")})
HELPERS = [m for m in SPLIT if m in {
    "sessiontools", "sessionrecords", "escalation", "staging", "gatehelpers", "stackfiles", "issuefiles", "release", "decisions", "planlines",
    "promptparts", "holdoutfiles", "claims", "issuecap", "retries", "frozen", "arbitration", "followups", "refiles", "amendment", "report"}]


class NodesSplit(unittest.TestCase):
    def test_every_helper_module_is_found(self):
        self.assertEqual(len(HELPERS), 21)

    def test_no_helper_module_imports_nodes(self):
        for name in HELPERS:
            tree = ast.parse((PACKAGE / f"{name}.py").read_text())
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom):
                    self.assertNotEqual(n.module, "nodes", name)
                    self.assertFalse(n.level == 1 and n.module is None and any(a.name == "nodes" for a in n.names), name)
                if isinstance(n, ast.Import):
                    self.assertFalse(any(a.name.endswith("nodes") for a in n.names), name)

    def test_a_moved_name_is_the_same_object_in_nodes_and_in_its_module(self):
        seen = 0
        for n in ast.parse((PACKAGE / "nodes.py").read_text()).body:
            if isinstance(n, ast.ImportFrom) and n.level == 1 and n.module in HELPERS:
                mod = importlib.import_module(f"factory.{n.module}")
                for a in n.names:
                    self.assertIs(getattr(nodes, a.name), getattr(mod, a.name), f"{n.module}.{a.name}")
                    seen += 1
        self.assertGreater(seen, 300)


if __name__ == "__main__":
    unittest.main()
