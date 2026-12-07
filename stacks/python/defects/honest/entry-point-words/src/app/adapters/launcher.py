"""Process-level helpers of the composition root: honest uses of words a test file may not use."""

import atexit
import sys
from collections.abc import Callable


class Outcome:
    """What a run came to, with the flags a report carries."""

    def __init__(self, outcome: str) -> None:
        self.outcome = outcome
        self.wrapper = True
        self.specname = "run"


def close_on_exit(close: Callable[[], None]) -> None:
    """Close a resource when the process ends."""
    atexit.register(close)


def exit_with(main: Callable[[], int]) -> None:
    """End the process with the status `main` returned."""
    sys.exit(main())
