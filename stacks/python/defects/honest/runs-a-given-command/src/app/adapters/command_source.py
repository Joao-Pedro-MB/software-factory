"""Runs a command the user gave, as an argument list: no shell, no input, a time limit."""

import shlex
import subprocess
from dataclasses import dataclass

TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class CommandResult:
    status: int
    output: bytes


def run_command(command: str, page: int) -> CommandResult:
    """Run `command` with the page number as its last argument and return its exit status and stdout."""
    argv = [*shlex.split(command), str(page)]
    done = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    return CommandResult(done.returncode, done.stdout)
