"""Talking to a child process without threads.

The orchestrator forks sandboxed children with a `preexec_fn`, which is only safe while no other thread exists. So
nothing here starts one: a single `selectors` loop feeds stdin and reads every output stream.
"""
from __future__ import annotations

import os
import selectors
import subprocess
import time
from typing import Callable

EXIT_GRACE = 2.0   # seconds to keep reading after the process exited, for a holder of a stream that is not the process
CHUNK = 65536


def pump(proc: subprocess.Popen, readers: list, sinks: list[Callable[[bytes], None]], data: bytes | None,
         timeout: float, grace: float = EXIT_GRACE) -> None:
    """Write `data` to `proc.stdin` (then close it) and pass everything read from each of `readers` (objects with a
    `fileno`, an entry may be None) to the matching sink, until `proc` has exited and every reader has ended, or
    `grace` seconds after it exited (a stream can be held open by something else). Never blocks on a full pipe or on
    a stream that stays open. Raises `TimeoutExpired` when `proc` is still running after `timeout` seconds; what was
    read by then has been passed to the sinks. `proc.stdin` is closed on every path."""
    sel = selectors.DefaultSelector()
    stdin = proc.stdin
    view = memoryview(data or b"")
    try:
        for r, sink in zip(readers, sinks):
            if r is not None:
                os.set_blocking(r.fileno(), False)
                sel.register(r, selectors.EVENT_READ, sink)
        if stdin is not None and view:
            os.set_blocking(stdin.fileno(), False)
            sel.register(stdin, selectors.EVENT_WRITE)
        elif stdin is not None:
            _close(stdin)
        start, exited_at = time.monotonic(), None
        while True:
            now = time.monotonic()
            if exited_at is None and proc.poll() is not None:
                exited_at = now
            if exited_at is not None:
                if not any(k.fileobj is not stdin for k in sel.get_map().values()) or now - exited_at >= grace:
                    return
            elif now - start >= timeout:
                raise subprocess.TimeoutExpired(getattr(proc, "args", "process"), timeout)
            for key, _ in sel.select(0.05):
                f = key.fileobj
                if f is stdin:
                    try:
                        view = view[os.write(stdin.fileno(), view[:CHUNK]):]
                    except BlockingIOError:
                        continue
                    except OSError:   # the process closed its stdin or died
                        view = view[len(view):]
                    if not view:
                        sel.unregister(stdin)
                        _close(stdin)
                    continue
                try:
                    chunk = os.read(f.fileno(), CHUNK)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if chunk:
                    key.data(chunk)
                else:
                    sel.unregister(f)
    finally:
        sel.close()
        if stdin is not None:
            _close(stdin)


def _close(f) -> None:
    try:
        f.close()
    except OSError:
        pass
