"""The machine does not go to sleep under a run.

While a run works the orchestrator holds `systemd-inhibit --what=idle:sleep --mode=block ... cat`: the lock lasts as long as `cat` lives, and
`cat` lives while its stdin, a pipe whose write end the orchestrator holds, has not reached its end. When the orchestrator ends, however it ends
(a SIGKILL included: the kernel closes its descriptors), the pipe closes, `cat` ends and the lock goes. A machine without `systemd-inhibit`, or
one that refuses the lock (no session bus, a policy that says no), gets one warning line and the run goes on.

The write end must reach nobody else. Python makes the descriptors `os.pipe` returns non-inheritable, `subprocess` closes every other
descriptor in the children it starts (`close_fds`, the default, which no code of this program turns off), and the holder is started with only the
read end as its stdin: so neither a session nor a command nor the holder itself has it, and the pipe reaches its end when the orchestrator's one
descriptor is closed.
"""
from __future__ import annotations

import contextlib
import os
import select
import shutil
import subprocess
import sys
import time
from typing import Callable, Iterator

EXE = "systemd-inhibit"
HANDSHAKE_S = 10.0   # the lock is taken by a call to the session bus: not confirmed in this time is "refused"
WHO = "software-factory"
HOLDER = "echo held; exec cat"   # `held` says the lock was granted (the command is started only then); `cat` holds it until its stdin ends


def _warn(text: str) -> None:
    print(f"warning: {text}", file=sys.stderr, flush=True)


class SleepLock:
    """A context manager. `held` says whether the lock is taken. Never raises for a machine that cannot give it."""

    def __init__(self, why: str, warn: Callable[[str], None] = _warn):
        self.why, self.warn = why, warn
        self.held = False
        self._proc: subprocess.Popen | None = None
        self._write_fd: int | None = None

    def __enter__(self) -> "SleepLock":
        exe = shutil.which(EXE)
        if exe is None:
            self.warn(f"{EXE} was not found: the machine may go to sleep while this run works (set prevent_sleep = false to stop this warning)")
            return self
        read_fd, write_fd = os.pipe()   # both ends are non-inheritable
        try:
            self._proc = subprocess.Popen([exe, "--what=idle:sleep", "--mode=block", f"--who={WHO}", f"--why={self.why}", "sh", "-c", HOLDER],
                                          stdin=read_fd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True)
        except OSError as e:
            os.close(write_fd)   # `read_fd` is closed once, by the `finally`
            self.warn(f"{EXE} could not be started ({e.strerror or type(e).__name__}): the machine may go to sleep while this run works")
            return self
        finally:
            try:
                os.close(read_fd)   # the holder has its own copy
            except OSError:
                pass
        self._write_fd = write_fd
        try:
            self.held = self._granted()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        if not self.held:
            reason = self._refusal()
            self.__exit__(None, None, None)
            self.warn(f"{EXE} did not take the sleep lock ({reason}): the machine may go to sleep while this run works")
        return self

    def _granted(self) -> bool:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        deadline = time.monotonic() + HANDSHAKE_S
        seen = b""
        while b"\n" not in seen:
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            ready, _, _ = select.select([proc.stdout], [], [], min(left, 0.2))
            if ready:
                chunk = os.read(proc.stdout.fileno(), 64)
                if not chunk:   # it ended without saying so: refused
                    return False
                seen += chunk
        return seen.startswith(b"held")

    def _refusal(self) -> str:
        """One short phrase for the warning: the exit status and the first line of what the tool said (it is the tool's own text, not a session's)."""
        proc = self._proc
        if proc is None:
            return "no answer"
        try:
            code = proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            return f"no answer within {HANDSHAKE_S:g} s"
        said = ""
        try:
            if proc.stderr is not None and select.select([proc.stderr], [], [], 0)[0]:
                said = os.read(proc.stderr.fileno(), 300).decode("utf-8", "replace").strip()
        except OSError:
            pass
        return f"exit {code}" + (f": {said.splitlines()[0][:150]}" if said else "")

    def __exit__(self, *exc) -> None:
        proc, fd = self._proc, self._write_fd
        self._proc = self._write_fd = None
        self.held = False
        if fd is not None:
            try:
                os.close(fd)   # the end of the holder's stdin: `cat` ends, and the lock with it
            except OSError:
                pass
        if proc is None:
            return
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:   # it does not end by itself (a refusal that hangs): do not leave it behind
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        for f in (proc.stdout, proc.stderr):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass


@contextlib.contextmanager
def hold(cfg: dict, why: str, warn: Callable[[str], None] = _warn) -> Iterator[SleepLock | None]:
    """The sleep lock for the length of the block when `cfg["prevent_sleep"]` is true; nothing (None) otherwise, and for a configuration that does not
    say (a hand-made one: only `load_config` supplies the shipped default of true)."""
    if cfg.get("prevent_sleep") is not True:
        yield None
        return
    with SleepLock(why, warn) as lock:
        yield lock
