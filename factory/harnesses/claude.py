"""Claude Code, the default harness. Its command, environment and result are `llm.build_cmd`, `llm.session_env` and `llm.parse_result`: nothing of it is translated here."""
from __future__ import annotations

from .base import Harness


class ClaudeHarness(Harness):
    name = "claude"
    binary = "claude"
    needs_claude_login = True
