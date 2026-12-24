"""DAG-aware parallel issue execution via isolated `git worktree`s with serialized gate + merge integration."""
from __future__ import annotations

import concurrent.futures
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

MAX_PARALLEL_ISSUES = 8
GIT_TIMEOUT_S = 120
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class WorktreeOutcome:
    issue: str
    ok: bool
    merged: bool = False
    error: str = ""
    retested: bool = False


def ready_batch(
    open_issues: Iterable[str],
    blockers: Mapping[str, Iterable[str]],
    done_issues: set[str],
    max_parallel: int = 1,
) -> list[str]:
    """Return up to `max_parallel` open issues whose `depends_on` blockers are all in `done_issues`."""
    limit = max(1, min(int(max_parallel), MAX_PARALLEL_ISSUES))
    ready: list[str] = []
    for name in open_issues:
        deps = blockers.get(name, ())
        if all(d in done_issues for d in deps):
            ready.append(name)
            if len(ready) >= limit:
                break
    return ready


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False,
        timeout=GIT_TIMEOUT_S, env=env,
    )


def _add_worktree(repo: Path, dest: Path, ref: str = "HEAD") -> None:
    r = _git(repo, "worktree", "add", "--detach", str(dest), ref)
    if r.returncode != 0:
        raise RuntimeError(f"git worktree add failed: {r.stderr.strip() or r.stdout.strip()}")


def _remove_worktree(repo: Path, dest: Path) -> None:
    _git(repo, "worktree", "remove", "--force", str(dest))
    _git(repo, "worktree", "prune")


def run_parallel_worktrees(
    repo: Path,
    issues: list[str],
    worker: Callable[[str, Path], bool],
    integrate: Callable[[str, Path, bool], tuple[bool, str]],
    *,
    max_parallel: int = 1,
) -> list[WorktreeOutcome]:
    """Execute independent `issues` in parallel isolated `git worktree`s and serialize integration onto `repo`.

    - `worker(issue, worktree_path) -> bool`: runs the implementer inside `worktree_path`.
    - `integrate(issue, worktree_path, needs_retest) -> (ok, error)`: called under a single merge lock
      to run the gate and merge/cherry-pick the worktree's changes onto `repo`. `needs_retest` is True
      whenever another issue was already integrated since this worktree was created.
    - All temporary worktrees are always removed and pruned in `finally`."""
    if not issues:
        return []
    limit = max(1, min(int(max_parallel), MAX_PARALLEL_ISSUES))
    git_lock = threading.Lock()
    merged_count = [0]
    outcomes: dict[str, WorktreeOutcome] = {}

    with tempfile.TemporaryDirectory(prefix="factory-wt-") as tmp_root:
        root = Path(tmp_root)

        def run_one(idx: int, issue: str) -> WorktreeOutcome:
            slug = _SAFE_NAME_RE.sub("_", issue).strip("._-") or "issue"
            wt = root / f"{idx:03d}-{slug[:64]}"
            try:
                with git_lock:
                    base_merged = merged_count[0]
                    _add_worktree(repo, wt, "HEAD")
            except Exception as e:
                with git_lock:
                    _remove_worktree(repo, wt)
                return WorktreeOutcome(issue=issue, ok=False, error=str(e))
            try:
                worked = worker(issue, wt)
                if not worked:
                    return WorktreeOutcome(issue=issue, ok=False, error="worker returned False")
                with git_lock:
                    needs_retest = merged_count[0] > base_merged
                    ok, err = integrate(issue, wt, needs_retest)
                    if ok:
                        merged_count[0] += 1
                    return WorktreeOutcome(issue=issue, ok=ok, merged=ok, error=err, retested=needs_retest)
            except Exception as e:
                return WorktreeOutcome(issue=issue, ok=False, error=f"{type(e).__name__}: {e}")
            finally:
                with git_lock:
                    _remove_worktree(repo, wt)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(limit, len(issues))) as pool:
            futs = {pool.submit(run_one, idx, issue): issue for idx, issue in enumerate(issues)}
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                outcomes[res.issue] = res

    return [outcomes[i] for i in issues]


def check_config(cfg: dict) -> str | None:
    """Validate optional `max_parallel_issues` in `config.toml`."""
    val = cfg.get("max_parallel_issues")
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int) or not 1 <= val <= MAX_PARALLEL_ISSUES:
        return f"max_parallel_issues must be an integer from 1 to {MAX_PARALLEL_ISSUES} (got {val!r})"
    if val > 1:   # `implement` takes one issue at a time: a setting that changes nothing would be believed
        return "max_parallel_issues above 1 does nothing yet (the implement step runs one issue at a time): set it to 1 or leave it out"
    return None
