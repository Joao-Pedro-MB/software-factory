"""Claude Code harness adapter: wraps `llm.build_cmd` and `llm.parse_result` with 100% behavior parity."""
from __future__ import annotations

from .base import Harness, SessionSpec


class ClaudeHarness(Harness):
    name = "claude"
    binary = "claude"
    needs_claude_login = True
    native_schema = True
    supports_plugins = True

    def build_cmd(self, spec: SessionSpec) -> list[str]:
        from .. import llm
        return llm.build_cmd(
            model=spec.model, effort=spec.effort, schema=spec.schema, tools=spec.tools,
            allowed=spec.allowed, budget=spec.budget, isolation=spec.isolation,
            plugin_dir=spec.plugin_dir, mcp_config=spec.mcp_config, persist=spec.persist,
            fallback=spec.fallback, output_format=spec.output_format, settings=spec.settings,
        )

    def parse_output(self, stdout: str, returncode: int, budget: float, *,
                     stderr: str = "", spec: SessionSpec | None = None):
        from .. import llm
        return llm.parse_result(stdout, returncode, budget, stderr=stderr)
