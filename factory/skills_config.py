"""Operator-configurable skills system (`[skills]` in `config.toml` / `config.local.toml`).

Allows operators to attach reusable domain, architecture, and language skills to specific
nodes (`implement`, `review`, `prd`, `scaffold`, ...) and stacks (`python`, `go`, `kotlin`),
loaded strictly from operator-trusted directories outside the untrusted build workspace.
Works identically across all four harnesses (`claude`, `opencode`, `hermes`, `pi`) by
injecting sanitized, size-bounded skill bodies into the static prompt prefix."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import safefs
from .harnesses import skills as harness_skills

ROOT = Path(__file__).resolve().parent.parent
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
DEFAULT_MAX_CHARS = 16_000
MAX_ALLOWED_CHARS = 100_000
MAX_SKILLS_PER_NODE = 12

NODE_KEYS = (
    "default", "research", "decide", "prd", "prd_change", "plan_review",
    "scaffold", "holdout", "issues", "implement", "review", "ship", "survey", "diagnose",
)
STACK_KEYS = ("python", "go", "kotlin")
LIST_KEYS = (*NODE_KEYS, *STACK_KEYS)
ALL_KEYS = ("dirs", "max_skill_chars", *LIST_KEYS)


@dataclass(frozen=True)
class SkillInfo:
    name: str
    path: Path
    source: str     # "custom", "curated", or "plugin"
    chars: int
    description: str = ""


def _parse_description(raw: str) -> str:
    """Extract optional `description:` line from YAML frontmatter, or first non-empty body line."""
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            for ln in parts[1].splitlines():
                if ln.strip().lower().startswith("description:"):
                    return ln.split(":", 1)[1].strip().strip("\"'")[:160]
    body = harness_skills.strip_frontmatter(raw)
    for ln in body.splitlines():
        s = ln.strip().lstrip("#").strip()
        if s:
            return s[:160]
    return ""


def search_roots(cfg: dict | None, root: Path = ROOT) -> list[tuple[str, Path]]:
    """Ordered `(source_label, directory)` search roots: operator `dirs` first, then `skills/`, then `plugin/skills/`."""
    table = (cfg or {}).get("skills")
    out: list[tuple[str, Path]] = []
    if isinstance(table, dict):
        for raw in table.get("dirs") or ():
            if isinstance(raw, str) and raw.strip():
                p = Path(raw).expanduser()
                if not p.is_absolute():
                    p = (root / p).resolve()
                out.append(("custom", p))
    curated = root / "skills"
    if curated.is_dir():
        out.append(("curated", curated))
    plugin = root / "plugin" / "skills"
    if plugin.is_dir():
        out.append(("plugin", plugin))
    return out


def resolve_skill(name: str, cfg: dict | None, root: Path = ROOT) -> SkillInfo | None:
    """Find skill `name` across `search_roots` (first match wins)."""
    if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
        return None
    for source, base in search_roots(cfg, root):
        for candidate in (base / name / "SKILL.md", base / f"{name}.md"):
            if candidate.is_file():
                try:
                    raw = candidate.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                body = harness_skills.strip_frontmatter(raw)
                return SkillInfo(
                    name=name,
                    path=candidate,
                    source=source,
                    chars=len(body),
                    description=_parse_description(raw),
                )
    return None


def discover_all(cfg: dict | None, root: Path = ROOT) -> list[SkillInfo]:
    """List all discoverable skills across custom, curated, and plugin roots (deduplicated by name, first wins)."""
    seen: dict[str, SkillInfo] = {}
    for source, base in search_roots(cfg, root):
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.is_dir() and SKILL_NAME_RE.fullmatch(entry.name) and (entry / "SKILL.md").is_file():
                name = entry.name
                path = entry / "SKILL.md"
            elif entry.is_file() and entry.suffix == ".md" and SKILL_NAME_RE.fullmatch(entry.stem):
                name = entry.stem
                path = entry
            else:
                continue
            if name in seen:
                continue
            try:
                raw = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            body = harness_skills.strip_frontmatter(raw)
            seen[name] = SkillInfo(
                name=name,
                path=path,
                source=source,
                chars=len(body),
                description=_parse_description(raw),
            )
    return [seen[k] for k in sorted(seen)]


def selected_names(cfg: dict | None, node: str, stack: str = "", prompt: str = "") -> list[str]:
    """Ordered, deduplicated skill names active for `(node, stack, prompt)` from `[skills]`."""
    table = (cfg or {}).get("skills")
    if not isinstance(table, dict):
        return []
    names: list[str] = []
    for key in ("default", stack, node, prompt):
        if not key:
            continue
        items = table.get(key)
        if isinstance(items, list):
            for n in items:
                if isinstance(n, str) and n not in names:
                    names.append(n)
    return names[:MAX_SKILLS_PER_NODE]


def render_for(cfg: dict | None, node: str, stack: str = "", root: Path = ROOT, prompt: str = "") -> str:
    """Render all configured `[skills]` for `(node, stack, prompt)` as a bounded static prompt section.
    Returns `""` when no skills are configured for this node/stack."""
    names = selected_names(cfg, node, stack, prompt=prompt)
    if not names:
        return ""
    table = (cfg or {}).get("skills") or {}
    cap = table.get("max_skill_chars", DEFAULT_MAX_CHARS)
    cap = cap if isinstance(cap, int) and not isinstance(cap, bool) and 100 <= cap <= MAX_ALLOWED_CHARS else DEFAULT_MAX_CHARS
    blocks: list[str] = []
    for name in names:
        info = resolve_skill(name, cfg, root)
        if info is None:
            continue
        try:
            raw = info.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        body = safefs.text(harness_skills.strip_frontmatter(raw)).strip()
        if len(body) > cap:
            body = body[:cap].rstrip() + "\n...(truncated)"
        if body:
            blocks.append(f"### Skill: {info.name}\n\n{body}")
    if not blocks:
        return ""
    return "## Configured Project Skills\n\n" + "\n\n".join(blocks) + "\n"


def check_config(cfg: dict, root: Path = ROOT) -> str | None:
    """Validate `[skills]` in `config.toml` / `config.local.toml`. Pure except verifying configured skills exist."""
    table = cfg.get("skills")
    if table is None:
        return None
    if not isinstance(table, dict):
        return "[skills] must be a table"
    for key in table:
        if key not in ALL_KEYS:
            return f"[skills] unknown key {key!r} (have: {', '.join(ALL_KEYS)})"
    if "dirs" in table:
        dirs = table["dirs"]
        if not isinstance(dirs, list) or not all(isinstance(d, str) and d.strip() for d in dirs):
            return "[skills] dirs must be a list of non-empty directory paths"
        for d in dirs:
            p = Path(d).expanduser()
            if not p.is_absolute():
                p = (root / p).resolve()
            if not p.is_dir():
                return f"[skills] dirs entry {d!r} does not exist or is not a directory"
    if "max_skill_chars" in table:
        cap = table["max_skill_chars"]
        if isinstance(cap, bool) or not isinstance(cap, int) or not 100 <= cap <= MAX_ALLOWED_CHARS:
            return f"[skills] max_skill_chars must be an integer from 100 to {MAX_ALLOWED_CHARS:,} (got {cap!r})"
    for key in LIST_KEYS:
        if key not in table:
            continue
        items = table[key]
        if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
            return f"[skills] {key} must be a list of skill names"
        if len(items) > MAX_SKILLS_PER_NODE:
            return f"[skills] {key} lists {len(items)} skills; maximum is {MAX_SKILLS_PER_NODE}"
        for name in items:
            if not SKILL_NAME_RE.fullmatch(name):
                return f"[skills] {key}: invalid skill name {name!r} (lowercase letters, digits, - and _)"
            if resolve_skill(name, cfg, root) is None:
                return f"[skills] {key}: skill {name!r} not found in configured dirs, skills/, or plugin/skills/"
    return None
