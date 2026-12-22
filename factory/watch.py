"""Lightweight unattended queue supervisor (`factory watch`): acquires an exclusive `flock` on the
queue directory, runs `services.gc` on startup/failure recovery, processes `.md`/`.txt` task specs,
checkpoints outcomes atomically (with content sha256 for `--rerun-changed` and `--retry-failed`),
and optionally posts structured JSON webhooks."""
from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import safefs, webhook

SPEC_SUFFIXES = (".md", ".markdown", ".txt")
STATE_FILE = ".watch-state.json"
LOCK_FILE = ".watch.lock"


@dataclass(frozen=True)
class WatchSummary:
    processed: tuple[str, ...]
    succeeded: tuple[str, ...]
    failed: tuple[str, ...]
    gc_runs: int


def _spec_sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _load_done(queue_dir: Path) -> dict[str, dict]:
    path = queue_dir / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict] = {}
    for k, v in data.items():
        if isinstance(v, str):   # migrate v1 string format ("ok" | "failed")
            out[k] = {"status": v, "sha": "", "attempts": 1}
        elif isinstance(v, dict) and isinstance(v.get("status"), str):
            out[k] = v
    return out


def _save_done(queue_dir: Path, done: dict[str, dict]) -> None:
    safefs.atomic_write(queue_dir / STATE_FILE, json.dumps(done, indent=2, sort_keys=True) + "\n")


def pending_specs(
    queue_dir: Path,
    done: dict[str, dict],
    *,
    retry_failed: bool = False,
    rerun_changed: bool = False,
) -> list[Path]:
    """Sorted list of spec files in `queue_dir` eligible to run."""
    if not queue_dir.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(queue_dir.iterdir()):
        if not (p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SPEC_SUFFIXES):
            continue
        rec = done.get(p.name)
        if rec is None:
            out.append(p)
        elif retry_failed and rec.get("status") == "failed":
            out.append(p)
        elif rerun_changed and rec.get("sha") and rec.get("sha") != _spec_sha(p):
            out.append(p)
    return out


def _acquire_lock(queue_dir: Path) -> int:
    lock_path = queue_dir / LOCK_FILE
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            raise RuntimeError(f"another `factory watch` process already holds {lock_path}") from None
        raise
    os.ftruncate(fd, 0)
    os.write(fd, f"{os.getpid()}\n".encode())
    return fd


def watch_queue(
    queue_dir: Path,
    process_one: Callable[[Path], bool],
    *,
    poll_s: float = 10.0,
    once: bool = False,
    retry_failed: bool = False,
    rerun_changed: bool = False,
    gc_fn: Callable[[], None] | None = None,
    webhook_url: str = "",
    sleep_fn: Callable[[float], None] = time.sleep,
) -> WatchSummary:
    """Supervise `queue_dir` under an exclusive `flock`: runs `gc_fn` on startup and after any failed task,
    executes each pending spec via `process_one(path) -> bool`, catches `(Exception, SystemExit)` per spec so
    one bad spec never kills the supervisor, and checkpoints `.watch-state.json` atomically."""
    queue_dir = Path(queue_dir)
    queue_dir.mkdir(parents=True, exist_ok=True)
    lock_fd = _acquire_lock(queue_dir)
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

    try:
        run_gc()
        while True:
            specs = pending_specs(queue_dir, done, retry_failed=retry_failed, rerun_changed=rerun_changed)
            for spec in specs:
                processed.append(spec.name)
                prev = done.get(spec.name) or {}
                attempts = int(prev.get("attempts") or 0) + 1
                try:
                    ok = bool(process_one(spec))
                except KeyboardInterrupt:
                    raise
                except (Exception, SystemExit):
                    ok = False
                status = "ok" if ok else "failed"
                done[spec.name] = {"status": status, "sha": _spec_sha(spec), "attempts": attempts}
                _save_done(queue_dir, done)
                if webhook_url:
                    webhook.send_webhook(webhook_url, "shipped" if ok else "failed", {"spec": spec.name, "attempts": attempts})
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
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
    return WatchSummary(
        processed=tuple(processed),
        succeeded=tuple(succeeded),
        failed=tuple(failed),
        gc_runs=gc_runs,
    )
