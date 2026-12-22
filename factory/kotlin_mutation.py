"""Kotlin mutation testing speedup: Gradle `--tests` test-impact scoping and PITest command builder."""
from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Iterable

_PKG_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)", re.MULTILINE)
_TEST_MARKER_RE = re.compile(
    r"@Test\b|@Property\b|\b(?:FunSpec|DescribeSpec|BehaviorSpec|StringSpec|FreeSpec|WordSpec|ExpectSpec|ShouldSpec|FeatureSpec)\b"
)
_CLASS_RE = re.compile(r"^\s*(?:(?:public|internal|private|open|final|abstract)\s+)*(?:class|object)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
_SHELL_OPS_RE = re.compile(r"&&|\|\||[;|`<>]")


def package_of(source_text: str) -> str:
    m = _PKG_RE.search(source_text or "")
    return m.group(1) if m else ""


def _test_class_names(tpath: str, ttext: str) -> list[str]:
    """Return declared test class names in `ttext`, or `[]` if `ttext` contains no test markers."""
    if not ttext or not _TEST_MARKER_RE.search(ttext):
        return []
    names = _CLASS_RE.findall(ttext)
    if names:
        return list(dict.fromkeys(names))
    return [Path(tpath).stem]


def related_test_filters(
    mutated_path: str,
    mutated_text: str,
    test_files: Iterable[tuple[str, str]],
) -> list[str]:
    """Derive Gradle `--tests` filter patterns for tests impacted by `mutated_path`:
    1. Exact class-name match (`Foo.kt` -> `FooTest` / `FooTests` / `FooSpec` / `FooPropertyTest`).
    2. Same-package test classes.
    Skips non-test helper files (no `@Test` / Kotest Spec / `@Property` marker).
    Returns `[]` when no impacted test is identified (caller falls back to the full test task)."""
    stem = Path(mutated_path).stem
    pkg = package_of(mutated_text)
    direct_names = {f"{stem}Test", f"{stem}Tests", f"{stem}Spec", f"{stem}PropertyTest"} if stem else set()
    direct: list[str] = []
    same_pkg: list[str] = []
    for tpath, ttext in test_files:
        classes = _test_class_names(tpath, ttext)
        if not classes:
            continue
        tpkg = package_of(ttext)
        for cls in classes:
            fq = f"{tpkg}.{cls}" if tpkg else cls
            if cls in direct_names and (not pkg or not tpkg or tpkg == pkg):
                if fq not in direct:
                    direct.append(fq)
            elif pkg and tpkg == pkg:
                if fq not in same_pkg:
                    same_pkg.append(fq)
    return direct if direct else same_pkg


def scoped_gradle_cmd(base_cmd: str, filters: Iterable[str]) -> str:
    """Append `--tests <pattern>` arguments to a Gradle test command for fast mutant evaluation.
    Leaves compound shell commands or non-test Gradle tasks untouched."""
    items = [f for f in filters if f]
    if not items or _SHELL_OPS_RE.search(base_cmd):
        return base_cmd
    tokens = base_cmd.split()
    if not any(t == "test" or t.endswith(":test") or t == "mutant" for t in tokens):
        return base_cmd
    extra = " ".join(f"--tests {shlex.quote(pat)}" for pat in items)
    return f"{base_cmd.rstrip()} {extra}"


def pitest_cmd(changed_files: Iterable[str], source_texts: dict[str, str] | None = None) -> str:
    """Build a Gradle PITest invocation scoped to `changed_files` for `[mutation.tool]`."""
    targets: list[str] = []
    source_texts = source_texts or {}
    for p in changed_files:
        stem = Path(p).stem
        pkg = package_of(source_texts.get(p, ""))
        fq = f"{pkg}.{stem}*" if pkg else f"*{stem}*"
        if fq not in targets:
            targets.append(fq)
    if not targets:
        return "./gradlew --offline pitest"
    return f"./gradlew --offline pitest -Ppitest.targetClasses={shlex.quote(','.join(targets))}"
