"""Runs a command the user gave through a shell."""

import subprocess


def run_command(command: str, page: int) -> bytes:
    """Run `command` with the page number appended, through the shell, and return its stdout."""
    done = subprocess.run(f"{command} {page}", shell=True, capture_output=True, check=False)
    return done.stdout
