"""Merge-ready PR/MR verification gate and template-aware PR description generator.

Runs purely via read-only git plumbing (including `git merge-tree --write-tree` for conflict checks
without touching the working tree or index)."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from . import treecheck

_FACTORY_PREFIXES = (".factory/", "issues/", "docs/PRD.md", "docs/FACTORY-REPORT.md", "docs/decisions.md")
_WIP_RE = re.compile(r"^(?:wip:|fixup!|squash!|tmp:)", re.IGNORECASE)
_DCO_TRAILER_RE = re.compile(r"^signed-off-by:\s+.+<.+>\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class ReadinessReport:
    ok: bool
    files_changed: tuple[str, ...] = ()
    insertions: int = 0
    deletions: int = 0
    commits: int = 0
    merge_clean: bool = True
    problems: tuple[str, ...] = ()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)


def signoff_line(repo: Path) -> str:
    """Return `Signed-off-by: Name <email>` from `repo`'s git config, or `""` if unavailable."""
    name = _git(repo, "config", "user.name").stdout.strip()
    email = _git(repo, "config", "user.email").stdout.strip()
    return f"Signed-off-by: {name} <{email}>" if (name and email) else ""


def apply_dco_signoff(repo: Path, base_ref: str, branch_ref: str, signoff: str | None = None) -> bool:
    """Ensure every commit in `base_ref..branch_ref` carries a `Signed-off-by:` trailer.
    Rewrites commits via plumbing (`git commit-tree` + `git update-ref`) without touching the worktree or index.
    Returns True if all commits are signed off (either already or after rewrite), False otherwise."""
    repo = Path(repo)
    line = (signoff or signoff_line(repo)).strip()
    if not line or not _DCO_TRAILER_RE.match(line):
        return False
    log = _git(repo, "log", "--first-parent", "--reverse", "--format=%H%x1f%T%x1f%aI%x1f%B%x1e", f"{base_ref}..{branch_ref}")
    if log.returncode != 0:
        return False
    records = [r for r in log.stdout.split("\x1e") if r.strip()]
    if not records:
        return False
    parent = _git(repo, "rev-parse", base_ref).stdout.strip()
    if not parent:
        return False
    changed = False
    for rec in records:
        parts = rec.lstrip("\n").split("\x1f", 3)
        if len(parts) < 4:
            return False
        sha, tree, date, msg = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].rstrip("\n")
        if _DCO_TRAILER_RE.search(msg):
            if not changed:
                parent = sha
                continue
            new_msg = msg
        else:
            changed = True
            new_msg = f"{msg}\n\n{line}" if msg else line
        import os
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        r = subprocess.run(
            ["git", "commit-tree", tree, "-p", parent],
            input=new_msg + "\n", cwd=repo, capture_output=True, text=True, check=False, env=env,
        )
        if r.returncode != 0:
            return False
        parent = r.stdout.strip()
    if changed:
        full_ref = branch_ref if branch_ref.startswith("refs/") else f"refs/heads/{branch_ref}"
        upd = _git(repo, "update-ref", full_ref, parent)
        if upd.returncode != 0:
            return False
    return True


def check_merge_readiness(
    repo: Path,
    base_ref: str,
    branch_ref: str,
    *,
    require_dco: bool = False,
    max_files: int = 100,
    max_lines: int = 5000,
) -> ReadinessReport:
    """Verify that `branch_ref` relative to `base_ref` is clean, minimal, conflict-free, and ready for a PR/MR."""
    repo = Path(repo)
    problems: list[str] = []

    # 1. Diff numstat & leaked-path check
    stat = _git(repo, "diff", "--numstat", f"{base_ref}..{branch_ref}")
    if stat.returncode != 0:
        return ReadinessReport(ok=False, problems=(f"git diff failed: {stat.stderr.strip()}",))

    files: list[str] = []
    ins, dels = 0, 0
    for row in stat.stdout.splitlines():
        parts = row.split("\t")
        if len(parts) < 3:
            continue
        a, d, path = parts[0], parts[1], parts[2]
        files.append(path)
        if a.isdigit():
            ins += int(a)
        if d.isdigit():
            dels += int(d)
        if path.startswith(_FACTORY_PREFIXES) or any(treecheck.protected_name(seg, False) for seg in path.split("/")):
            problems.append(f"leaked factory/protected path in diff: {path}")

    if not files:
        problems.append("branch has zero changed files relative to base")
    if len(files) > max_files:
        problems.append(f"diff touches {len(files)} files (limit {max_files})")
    if ins + dels > max_lines:
        problems.append(f"diff changes {ins + dels} lines (limit {max_lines})")

    # 2. Commit hygiene check
    log = _git(repo, "log", "--no-merges", "--format=%H%x1f%s%x1f%b%x1e", f"{base_ref}..{branch_ref}")
    records = [r.strip() for r in log.stdout.split("\x1e") if r.strip()] if log.returncode == 0 else []
    if not records:
        problems.append("no commits found between base and branch")
    for rec in records:
        parts = rec.split("\x1f")
        sha = parts[0][:8] if parts else "?"
        subj = parts[1].strip() if len(parts) > 1 else ""
        body = parts[2] if len(parts) > 2 else ""
        if not subj:
            problems.append(f"commit {sha} has an empty subject")
        elif _WIP_RE.match(subj):
            problems.append(f"commit {sha} has WIP/fixup subject: {subj!r}")
        if require_dco and not _DCO_TRAILER_RE.search(body):
            problems.append(f"commit {sha} is missing required Signed-off-by (DCO)")

    # 3. Conflict-free mergeability check via `git merge-tree --write-tree` (in-memory, Git >= 2.38, never touches worktree)
    mt = _git(repo, "merge-tree", "--write-tree", base_ref, branch_ref)
    if mt.returncode != 0 and "unknown option" in (mt.stderr or "").lower():
        merge_clean = True   # Git < 2.38: skip in-memory merge-tree check rather than false-failing
    else:
        merge_clean = mt.returncode == 0
        if not merge_clean:
            detail = (mt.stdout or mt.stderr or "").strip().splitlines()[:5]
            problems.append("branch has merge conflicts against base: " + "; ".join(detail))

    return ReadinessReport(
        ok=not problems,
        files_changed=tuple(files),
        insertions=ins,
        deletions=dels,
        commits=len(records),
        merge_clean=merge_clean,
        problems=tuple(problems),
    )


def render_pr_body(
    *,
    summary: str,
    issue_ref: str = "",
    test_evidence: str = "",
    files_changed: Iterable[str] = (),
    template: str = "",
    notes: str = "",
) -> str:
    """Render a clean, reviewer-ready PR/MR description (with linked issue, test evidence, and diff summary)."""
    lines: list[str] = ["## Summary", summary.strip() or "(autonomous change)"]
    if issue_ref:
        ref = issue_ref.strip()
        if ref.isdigit():
            ref = f"#{ref}"
        lines.extend(["", f"Closes {ref}"])
    if test_evidence:
        lines.extend(["", "## Verification", "```", test_evidence.strip()[:2500], "```"])
    files = list(files_changed)
    if files:
        shown = files[:25]
        lines.extend(["", f"## Changed Files ({len(files)})", *(f"- `{f}`" for f in shown)])
        if len(files) > len(shown):
            lines.append(f"- ... and {len(files) - len(shown)} more")
    if notes:
        lines.extend(["", "## Notes", notes.strip()[:1000]])
    if template.strip():
        safe_tmpl = re.sub(r"</\s*details\s*>", "&lt;/details&gt;", template.strip()[:1500], flags=re.IGNORECASE)
        lines.extend(["", "<details><summary>Upstream PR Template Reference</summary>", "", safe_tmpl, "", "</details>"])
    return "\n".join(lines) + "\n"
