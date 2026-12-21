"""Lightweight unattended queue supervisor (`factory watch`): runs `services.gc` on startup/recovery,
picks up new task specs from a queue directory, and records outcomes atomically."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import safefs

SPEC_SUFFIXES = (".md", ".markdown", ".txt")
STATE_FILE = ".watch-state.json"


@dataclass(frozen=True)
class WatchSummary:
    processed: tuple[str, ...]
    succeeded: tuple[str, ...]
    failed: tuple[str, ...]
    gc_runs: int


def _load_done(queue_dir: Path) -> dict[str, str]:
    path = queue_dir / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_done(queue_dir: Path, done: dict[str, str]) -> None:
    safefs.atomic_write(queue_dir / STATE_FILE, json.dumps(done, indent=2, sort_keys=True) + "\n")


def pending_specs(queue_dir: Path, done: dict[str, str]) -> list[Path]:
    """Sorted list of spec files in `queue_dir` not yet recorded in `done`."""
    if not queue_dir.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(queue_dir.iterdir()):
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SPEC_SUFFIXES and p.name not in done:
            out.append(p)
    return out


def watch_queue(
    queue_dir: Path,
    process_one: Callable[[Path], bool],
    *,
    poll_s: float = 10.0,
    once: bool = False,
    gc_fn: Callable[[], None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> WatchSummary:
    """Supervise `queue_dir`: runs `gc_fn` on startup and after any failed task (crash recovery),
    executes each pending spec via `process_one(path) -> bool`, and checkpoints `.watch-state.json`
    atomically after every task. Stops after one pass when `once=True` or on `KeyboardInterrupt`."""
    queue_dir = Path(queue_dir)
    queue_dir.mkdir(parents=True, exist_ok=True)
    done = _load_done(queue_dir)
    processed: list[str] = []
    succeeded: list[str] = []
    failed: list[str] = []
    gc_runs = 0

    def run_gc() -> None:
        nonlocal gc_runs
        if gc_fn is not None:
            try:
                gc_fn()
            except Exception:
                pass
            gc_runs += 1

    run_gc()
    try:
        while True:
            specs = pending_specs(queue_dir, done)
            for spec in specs:
                processed.append(spec.name)
                try:
                    ok = bool(process_one(spec))
                except KeyboardInterrupt:
                    raise
                except Exception:
                    ok = False
                done[spec.name] = "ok" if ok else "failed"
                _save_done(queue_dir, done)
                if ok:
                    succeeded.append(spec.name)
                else:
                    failed.append(spec.name)
                    run_gc()
            if once:
                break
            sleep_fn(poll_s)
    except KeyboardInterrupt:
        pass
    return WatchSummary(
        processed=tuple(processed),
        succeeded=tuple(succeeded),
        failed=tuple(failed),
        gc_runs=gc_runs,
    )
