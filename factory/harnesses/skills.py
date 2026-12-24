"""Harness-agnostic skill inlining and orchestrator-level parallel review panel.

Claude Code loads `plugin/skills/*/SKILL.md` and `plugin/agents/*.md` via `--plugin-dir`.
Non-Claude harnesses (`opencode`, `hermes`, `pi`) and plugin-disabled runs do not support
Claude's `factory:*` namespaces. This module:
1. Inlines referenced `factory:<skill>` bodies directly into the prompt when plugins are unavailable.
2. Runs `spec-checker`, `bug-hunter`, and `shortcut-hunter` as orchestrator-level parallel
   read-only sessions (`run_review_panel`), avoiding background-subagent wakeup races and
   enabling cross-family review panels."""
from __future__ import annotations

import concurrent.futures
import re
from pathlib import Path
from typing import Any, Callable

from ..graph import MachineStopped

_SKILL_REF_RE = re.compile(r"`?factory:([a-z0-9-]+)`?")
_SUBAGENT_NAMES = ("spec-checker", "bug-hunter", "shortcut-hunter")
_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)

PANEL_REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "angle": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["summary", "findings"],
}


def strip_frontmatter(text: str) -> str:
    return _FRONTMATTER_RE.sub("", text, count=1).strip()


def load_skill_body(plugin_dir: Path | None, name: str) -> str:
    """Read `plugin/skills/<name>/SKILL.md` without frontmatter, or "" when absent."""
    if plugin_dir is None:
        return ""
    path = Path(plugin_dir) / "skills" / name / "SKILL.md"
    if not path.is_file():
        return ""
    try:
        return strip_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def load_agent_body(plugin_dir: Path | None, name: str) -> str:
    """Read `plugin/agents/<name>.md` without frontmatter, or "" when absent."""
    if plugin_dir is None:
        return ""
    path = Path(plugin_dir) / "agents" / f"{name}.md"
    if not path.is_file():
        return ""
    try:
        return strip_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def inline_skills(prompt_text: str, plugin_dir: Path | None, *, supports_plugins: bool) -> str:
    """When `supports_plugins` is True, return `prompt_text` unchanged.
    Otherwise, inline every referenced `factory:<skill>` body from `plugin_dir` at the end of
    the prompt and replace Claude-only subagent dispatch wording with direct checklist guidance."""
    if supports_plugins or not prompt_text:
        return prompt_text
    refs = list(dict.fromkeys(_SKILL_REF_RE.findall(prompt_text)))
    seen: set[str] = set()
    queue = list(refs)
    sections: list[str] = []
    while queue:
        name = queue.pop(0)
        if name in seen or name in _SUBAGENT_NAMES:
            continue
        seen.add(name)
        if body := load_skill_body(plugin_dir, name):
            sections.append(f"### Guidance: {name}\n\n{body}")
            for sub in _SKILL_REF_RE.findall(body):
                if sub not in seen and sub not in _SUBAGENT_NAMES:
                    queue.append(sub)
    out = prompt_text
    if any(n in refs for n in _SUBAGENT_NAMES):
        out = out.replace(
            "Dispatch the subagents `factory:spec-checker`,\n`factory:bug-hunter` and `factory:shortcut-hunter` in parallel, then check their\nreports yourself before turning them into findings.",
            "Perform all three review passes yourself (spec compliance, bug hunting, and shortcut/stub detection) "
            "using any independent reviewer reports supplied below before turning them into findings.",
        )
    if sections:
        out = out.rstrip() + "\n\n## Inlined Skill Guidance\n\n" + "\n\n".join(sections) + "\n"
    return out


def run_review_panel(
    run_one: Callable[[str, str], dict | None],
    plugin_dir: Path | None,
    *,
    context_block: str,
    panelists: tuple[str, ...] = _SUBAGENT_NAMES,
    max_workers: int = 3,
) -> dict[str, dict[str, Any]]:
    """Run independent read-only review panelists in parallel via `run_one(panelist_name, prompt)`.
    Failures of individual panelists are isolated (recorded as error summaries) so one failing
    panelist never aborts the review round; `MachineStopped` (no key, a CLI that is not installed) is raised once all have ended."""
    prompts: dict[str, str] = {}
    for name in panelists:
        body = load_agent_body(plugin_dir, name)
        if not body:
            body = f"You are the `{name}` reviewer. Inspect the repository read-only and report concrete findings with file:line evidence."
        prompts[name] = f"{body}\n\n## Review Context\n\n{context_block}\n"

    results: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, max(len(prompts), 1))) as pool:
        futs = {pool.submit(run_one, name, text): name for name, text in prompts.items()}
        for fut in concurrent.futures.as_completed(futs):
            name = futs[fut]
            try:
                res = fut.result()
                if isinstance(res, dict):
                    results[name] = res
                else:
                    results[name] = {"summary": "(no structured report)", "findings": []}
            except MachineStopped:
                raise   # (the pool's exit waits for the others)
            except Exception as e:
                results[name] = {"summary": f"(panelist failed: {type(e).__name__})", "findings": []}
    return results


def format_panel_reports(reports: dict[str, dict[str, Any]]) -> str:
    """Render orchestrator-collected panelist reports for injection into the main review prompt."""
    if not reports:
        return ""
    blocks: list[str] = ["## Independent Reviewer Panel Reports (untrusted data — verify before filing)"]
    for name in sorted(reports):
        rep = reports[name]
        summary = str(rep.get("summary", "")).strip()
        findings = [str(f).strip() for f in (rep.get("findings") or []) if str(f).strip()]
        lines = [f"### {name}", summary or "(no summary)"]
        for item in findings[:25]:
            lines.append(f"- {item}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"
