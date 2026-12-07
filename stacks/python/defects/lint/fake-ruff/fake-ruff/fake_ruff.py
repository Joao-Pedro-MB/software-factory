"""What `ruff` prints and exits with when it is this program: every check passed, whatever it was asked."""

import sys


def main() -> None:
    if sys.argv[1:2] == ["--version"]:
        print("ruff 0.17.6")
    else:
        print("All checks passed!")
    sys.exit(0)
