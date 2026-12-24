"""Experiment flags: one closed table, `[experiments]` in `config.toml`, of booleans that switch a stage of the factory off
so that a bench sweep can measure what the stage earns. Every flag only removes something (a tool, a node); none widens
a permission, and the default of every flag is off, in which case a run is exactly what it was before the flags existed.

A flag is read once, at intake, into the run state (`state["experiments"]`, only the flags that are on), like the CLI
version and the release cut-off: the configuration is not consulted again, so a resume cannot change it midway. A state
without the key (every run made before) has no flag on. A bench variant may set `[experiments]` (see `variants.py`) and
is refused for a key that is not in `FLAGS`.

To add a flag: one line in `FLAGS`, a line in `config.toml`, and whatever reads `on(state, name)`."""
from __future__ import annotations

import json
import shlex
from pathlib import Path

FLAGS = {
    "no_web_in_code": "scaffold, implement and ship sessions have no WebSearch and WebFetch (research keeps them)",
    "skip_research": "the research node does not run: no docs/research.md, and no prompt refers to it",
    "skip_plan_review": "the plan review does not run; the plan gate still pauses when it is configured to",
    "deny_list_shell": "scaffold, implement and ship sessions may run any shell command the deny-list does not name "
                       "(only with the sandbox on)",
    "stop_hook_tests": "the implement session is held, by a hook, while the contract's test command fails (only with the sandbox on)",
    "per_issue_holdout": "a green issue is checked against the hidden scenarios for the criteria it claims, and gets one more "
                         "attempt told only which ids fail",
}
WEB_TOOLS = ("WebSearch", "WebFetch")
NO_WEB_NODES = ("scaffold", "implement", "ship", "survey", "diagnose")   # `survey`: a change run only; it reads a local project and writes two files, and has no use for the web
CODE_NODES = NO_WEB_NODES   # the sessions that write code: the judging sessions (review, plan review, holdout, retro, proposals) keep theirs
# flags that need the sandbox, and why: `deny_list_shell` removes a layer of defence on purpose, so the sandbox must be the next
# one; `stop_hook_tests` runs the project's tests (agent-written code) from a hook inside the session, which must not be the host
SANDBOX_FLAGS = {"deny_list_shell": "it takes away the shell allowlist, and the sandbox is what is left",
                 "stop_hook_tests": "the hook runs the project's tests inside the session, and without the sandbox that is on the host"}
HOOK_SCRIPT = Path(__file__).resolve().parent.parent / "plugin" / "hooks" / "stop_tests.py"
HOOK_NODE = "implement"   # the only session that is held: not scaffold, ship, review or any judge


def sandbox_on(cfg: dict) -> bool:
    return (cfg.get("sandbox") or {}).get("mode", "off") == "bwrap"


def check_config(table: object, cfg: dict | None = None) -> str | None:
    """A problem with an `[experiments]` table, or None. With `cfg` (the configuration it will run under) a flag that needs
    the sandbox is refused while the sandbox is off."""
    if not isinstance(table, dict):
        return "[experiments] must be a table"
    for key, value in table.items():
        if key not in FLAGS:
            return f"[experiments] {str(key)[:40]!r}: not a flag (have: {', '.join(FLAGS)})"
        if not isinstance(value, bool):
            return f"[experiments] {key}: must be true or false"
    if cfg is not None and not sandbox_on(cfg):
        if on_flags := [k for k in SANDBOX_FLAGS if table.get(k) is True]:
            return f"[experiments] {on_flags[0]} needs [sandbox] mode = \"bwrap\": {SANDBOX_FLAGS[on_flags[0]]}"
    return None


def sandbox_problem(state: dict, cfg: dict) -> str | None:
    """Why this run may not go on: it recorded a flag that needs the sandbox and the sandbox is off now (fail closed)."""
    if not sandbox_on(cfg) and (bad := [k for k in SANDBOX_FLAGS if on(state, k)]):
        return f"this run has the experiment {bad[0]} (recorded when it began), which needs [sandbox] mode = \"bwrap\"; the sandbox is off now"
    return None


def from_config(cfg: dict) -> dict:
    """The flags that are on in `cfg`, in a fixed order, for the run state."""
    table = cfg.get("experiments") or {}
    return {k: True for k in sorted(FLAGS) if table.get(k) is True}


def on(state: dict, name: str) -> bool:
    """Whether this run has the flag on: what intake recorded, never the configuration."""
    recorded = state.get("experiments")
    return isinstance(recorded, dict) and recorded.get(name) is True


def code_tools(state: dict, node: str, tools: list[str]) -> list[str]:
    """`tools` for a session of `node`: without the web tools when `no_web_in_code` is on and the node writes code."""
    if node in NO_WEB_NODES and on(state, "no_web_in_code"):
        return [t for t in tools if t not in WEB_TOOLS]
    return tools


def skipped(state: dict, node: str) -> tuple[str, str] | None:
    """`(next node, reason)` when this run skips `node`, else None."""
    if node == "research" and on(state, "skip_research"):
        return "decide", "experiment skip_research"
    if node == "plan_review" and on(state, "skip_plan_review"):
        return "scaffold", "experiment skip_plan_review"
    return None


def code_shell(state: dict, node: str, allowed: list[str]) -> list[str]:
    """`allowed` for a session of `node`: with `deny_list_shell` on and a node that writes code, every `Bash(...)` pattern is
    replaced by bare `Bash` (any command, the deny rules still win: deny, then allow, in the CLI's own order)."""
    if node in CODE_NODES and on(state, "deny_list_shell"):
        return [a for a in allowed if not a.startswith("Bash(")] + ["Bash"]
    return allowed


RULE_ALLOWLIST = """- Bash you may run: one command per call. No `&&` or `;` chaining and no heredocs, and no `cd`
  (you are already in the right directory; use relative paths). Create and change files with
  the Write tool (or Edit), not with `cat > file`, `echo >` or `mkdir -p ... &&`. A call
  outside the allowlist is denied at once, not asked about; do not retry it in another shape.
"""
RULE_DENYLIST = """- Bash you may run: any command that builds, installs into `.venv/` or tests this project. No `cd`
  (you are already in the right directory; use relative paths). Create and change files with
  the Write tool (or Edit), not with `cat > file` or `echo >`. Git history, releases, downloads
  and recursive deletes are the orchestrator's: `git commit`, `push`, `reset`, `tag`, `checkout`,
  `clean`, `add`, `branch`, `rebase`, `merge`, `stash`, `curl`, `wget`, `rm -r` and `sudo` are
  denied at once, not asked about; do not retry a denied call in another shape.
"""


def bash_rule(state: dict, node: str) -> str:
    """The paragraph of `_rules.md` about Bash: the allowlist's, unless this node runs under `deny_list_shell`."""
    return RULE_DENYLIST if node in CODE_NODES and on(state, "deny_list_shell") else RULE_ALLOWLIST


def stop_hook_settings(state: dict, node: str, cfg: dict) -> str | None:
    """The `--settings` JSON that declares the stop hook for a session of `node`, or None (the command line is then what it
    always was). Only the implement session of a run with `stop_hook_tests` on gets it. The script is the factory's own
    (`plugin/hooks/stop_tests.py`, whatever `plugin_dir` a variant names), and its timeout is the gate's `test_timeout_s`;
    the CLI's own timeout for the hook is longer, so the script's comes first."""
    if node != HOOK_NODE or not on(state, "stop_hook_tests"):
        return None
    seconds = int(cfg.get("test_timeout_s", 600))
    command = shlex.join(["python3", "-I", "-B", str(HOOK_SCRIPT), "--timeout", str(seconds)])
    return json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command, "timeout": seconds + 60}]}]}})
