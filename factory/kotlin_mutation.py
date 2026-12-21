"""Kotlin mutation testing speedup: Gradle `--tests` test-impact scoping and PITest command builder."""
from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Iterable

_PKG_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)", re.MULTILINE)


def package_of(source_text: str) -> str:
    m = _PKG_RE.search(source_text or "")
    return m.group(1) if m else ""


def related_test_filters(
    mutated_path: str,
    mutated_text: str,
    test_files: Iterable[tuple[str, str]],
) -> list[str]:
    """Derive Gradle `--tests` filter patterns for tests impacted by `mutated_path`:
    1. Exact class-name match (`Foo.kt` -> `FooTest.kt` / `FooTests.kt` / `FooSpec.kt`).
    2. Same-package test classes.
    Returns `[]` when no impacted test is identified (caller falls back to the full test task)."""
    stem = Path(mutated_path).stem
    pkg = package_of(mutated_text)
    direct: list[str] = []
    same_pkg: list[str] = []
    for tpath, ttext in test_files:
        tstem = Path(tpath).stem
        tpkg = package_of(ttext)
        fq = f"{tpkg}.{tstem}" if tpkg else tstem
        if stem and (tstem == f"{stem}Test" or tstem == f"{stem}Tests" or tstem == f"{stem}Spec" or stem in tstem):
            if fq not in direct:
                direct.append(fq)
        elif pkg and tpkg == pkg:
            if fq not in same_pkg:
                same_pkg.append(fq)
    return direct if direct else same_pkg


def scoped_gradle_cmd(base_cmd: str, filters: Iterable[str]) -> str:
    """Append `--tests <pattern>` arguments to a Gradle test command for fast mutant evaluation."""
    items = [f for f in filters if f]
    if not items:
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
