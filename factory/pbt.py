"""Opt-in property-based testing (PBT) gate verification and prompt guidance for Python, Go, and Kotlin."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

_PATTERNS: dict[str, tuple[re.Pattern, ...]] = {
    "python": (
        re.compile(r"\bfrom\s+hypothesis\b|\bimport\s+hypothesis\b"),
        re.compile(r"@(?:hypothesis\.)?given\s*\("),
    ),
    "go": (
        re.compile(r'"pgregory\.net/rapid"|"testing/quick"'),
        re.compile(r"\brapid\.Check\s*\(|\bquick\.Check\s*\("),
    ),
    "kotlin": (
        re.compile(r"\bio\.kotest\.property\b|\bnet\.jqwik\b"),
        re.compile(r"\bcheckAll\b|\bforAll\b|@Property\b"),
    ),
}

_PY_COMMENT_RE = re.compile(r"#[^\n]*")
_C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_C_LINE_COMMENT_RE = re.compile(r"//[^\n]*")


def _strip_comments(text: str, lang: str) -> str:
    if lang == "python":
        return _PY_COMMENT_RE.sub("", text)
    if lang in ("go", "kotlin"):
        return _C_LINE_COMMENT_RE.sub("", _C_BLOCK_COMMENT_RE.sub("", text))
    return text

_GUIDANCE: dict[str, str] = {
    "python": "Include at least one Hypothesis property-based test (`@given(...)`) covering core pure domain invariants.",
    "go": "Include at least one property-based test (`pgregory.net/rapid` `rapid.Check` or `testing/quick` `quick.Check`) for core domain invariants.",
    "kotlin": "Include at least one property-based test (Kotest `checkAll`/`forAll` or jqwik `@Property`) for core domain invariants.",
}


@dataclass(frozen=True)
class PbtReport:
    ok: bool
    language: str
    matched_files: tuple[str, ...] = ()
    reason: str = ""


def detect_pbt(test_blobs: Mapping[str, str], language: str) -> PbtReport:
    """Check whether `test_blobs` (path -> text) contains at least one property-based test for `language`."""
    lang = (language or "").strip().lower()
    pats = _PATTERNS.get(lang)
    if not pats:
        return PbtReport(ok=True, language=lang, reason=f"no PBT check configured for language {lang!r}")
    matched: list[str] = []
    for path, text in sorted(test_blobs.items()):
        cleaned = _strip_comments(text, lang) if text else ""
        if cleaned and all(p.search(cleaned) for p in pats):
            matched.append(path)
    if matched:
        return PbtReport(ok=True, language=lang, matched_files=tuple(matched))
    return PbtReport(
        ok=False,
        language=lang,
        reason=f"no {lang} property-based test found ({_GUIDANCE[lang]})",
    )


def pbt_guidance(language: str) -> str:
    return _GUIDANCE.get((language or "").strip().lower(), "")
