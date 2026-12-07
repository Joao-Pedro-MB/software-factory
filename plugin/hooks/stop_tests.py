#!/usr/bin/env python3
"""Stop hook of the `stop_hook_tests` experiment (roadmap S11, E4): the implement session is sent back to work while the
pinned contract's `test_cmd` fails. Standard library only.

It is NOT declared by this plugin (there is no `hooks/hooks.json` here, so a session that is not the experiment's loads exactly
what it always did). The orchestrator names this file in the `--settings` of the implement session's command line, and only
when the flag is on; a bench variant or a lesson patch cannot supply or change it.

What it does, given the CLI's Stop-hook input on stdin (`session_id`, `stop_hook_active`, ...):
  * reads `test_cmd` from the contract in HEAD's object store (`git cat-file`): the working tree's copy is the session's to
    edit, HEAD is committed by the orchestrator and `.git` is read-only in a session;
  * runs it in the current directory (the workspace, the session's own sandbox) with a timeout and the bytecode and cache
    settings the gate uses, so that nothing is left in the tree that the tree check would refuse;
  * exit 0 and no output (the stop is allowed) when the tests pass, and on ANY error of its own: no contract, no git,
    bad input, a timeout, a count it cannot keep. The gate judges; this hook never decides anything;
  * `{"decision": "block", "reason": <tail of the output>}` on stdout (exit 0) while the tests are red, at most
    MAX_BLOCKS times per session (the CLI's own cap is eight consecutive continuations; this one is lower).
The orchestrator never reads what this hook says."""
from __future__ import annotations

import json
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile

MAX_BLOCKS = 5                      # per session; below the CLI's cap of eight consecutive continuations
MAX_CONTRACT = 1 << 20
MAX_OUTPUT_FILE = 32 << 20          # what the test command may write to its output file before it is cut off
REASON_BYTES = 3000                 # the tail of the output that goes back to the session
PYCACHE = "/tmp/.factory-pycache"   # gate.SANDBOX_PYCACHE: the sandbox's private /tmp


def contract_command() -> str | None:
    """`test_cmd` of the contract in HEAD, or None when there is none that is usable."""
    out = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "cat-file", "blob", "HEAD:.factory/contract.json"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=30)
    if out.returncode != 0 or len(out.stdout) > MAX_CONTRACT:
        return None
    cmd = json.loads(out.stdout.decode("utf-8", errors="replace")).get("test_cmd")
    return cmd if isinstance(cmd, str) and cmd.strip() else None


def run_tests(cmd: str, timeout: float) -> tuple[int, str] | None:
    """(exit code, tail of the output), or None when the command timed out (nothing is known)."""
    env = {**os.environ, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": PYCACHE,
           "PYTEST_ADDOPTS": (os.environ.get("PYTEST_ADDOPTS", "") + " -p no:cacheprovider").strip(),
           "RUFF_NO_CACHE": "true", "MYPY_CACHE_DIR": "/tmp/.factory-mypy"}
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env,
                                start_new_session=True,
                                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_FILE, MAX_OUTPUT_FILE)))
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return None
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)   # whatever the tests left running goes with them
            except OSError:
                pass
        size = out.seek(0, os.SEEK_END)
        out.seek(max(0, size - REASON_BYTES))
        return code, out.read().decode("utf-8", errors="replace")


def count_block(session: str) -> bool:
    """Record one more block for `session`; False when it has had MAX_BLOCKS already or the count cannot be kept."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session):
        return False
    path = os.path.join(tempfile.gettempdir(), f"factory-stop-hook-{session}")
    try:
        with open(path, "a+") as f:
            f.seek(0)
            n = int(f.read().strip() or 0)
            if n >= MAX_BLOCKS:
                return False
            f.seek(0)
            f.truncate()
            f.write(str(n + 1))
    except (OSError, ValueError):
        return False
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "--timeout":
        return 0
    timeout = float(argv[1])
    data = json.loads(sys.stdin.read(1 << 20))
    session = data["session_id"]   # stop_hook_active is not a reason to let go: the count above is the bound
    cmd = contract_command()
    if cmd is None:
        return 0
    result = run_tests(cmd, timeout)
    if result is None or result[0] == 0 or not count_block(session):
        return 0
    reason = ("The contract's test command fails, so the issue is not finished. Fix what it reports and stop again. "
              f"Its last {REASON_BYTES} bytes of output:\n\n{result[1]}")
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BaseException:   # any error of its own: the stop is allowed and the gate judges
        sys.exit(0)
