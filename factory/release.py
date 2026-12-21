"""Release-age rules for dependencies: versions, cutoffs and the notes that report them.
Pure helpers over a probed release environment; the probes themselves stay in nodes."""
from __future__ import annotations

import re
from . import stacks
from .sessionrecords import line


def cli_version_change(recorded: object, current: str) -> str:
    """A warning when the CLI is not the version the run began with, else "". A run made before the version was
    recorded, or a version that cannot be read now, warns of nothing."""
    if not isinstance(recorded, str) or not recorded or not current or line(recorded) == current:
        return ""
    return (f"the claude CLI is now {current}, this run began with {line(recorded)}; "
            "its sessions may behave differently (skills, flags, results)")


# The release-age cut-off. Agents choose what a build installs, with the network on, so a package registered yesterday
# (a hallucinated or squatted name) must not resolve. Each package manager that can refuse packages uploaded after a date
# gets that one date in an environment variable, and only when its probed version knows the setting. Spelling and first
# version, from each tool's own help or release notes (checked 2 Dec 2026):
#   uv   UV_EXCLUDE_NEWER        RFC 3339 timestamp  (`--exclude-newer`, `env = "UV_EXCLUDE_NEWER"` in uv 0.4.0)
#   pip  PIP_UPLOADED_PRIOR_TO   ISO 8601 datetime   (`--uploaded-prior-to`, pip 26.0; a duration only from 26.1)
#   npm  npm_config_before       ISO 8601 date       (`before`; gated at npm 11.10.0, the release that added
#                                                     `min-release-age`, a relative window that would move on resume)
RELEASE_VARS = (("uv", "UV_EXCLUDE_NEWER", (0, 4, 0)),
                ("pip", "PIP_UPLOADED_PRIOR_TO", (26, 0)),
                ("npm", "npm_config_before", (11, 10, 0)))
RELEASE_PROBES = {"uv": ["uv", "--version"], "pip": ["python3", "-I", "-m", "pip", "--version"], "npm": ["npm", "--version"]}
MAX_RELEASE_VALUE = 64


def release_age_days(cfg: dict) -> int:
    """`[supply_chain] min_release_age_days`: whole days, 0 for off, default 7."""
    days = (cfg.get("supply_chain") or {}).get("min_release_age_days", 7)
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        raise ValueError("[supply_chain] min_release_age_days must be a whole number of days, 0 or more")
    return days


def _version_tuple(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(g) for g in m.groups() if g is not None) if m else None


def release_env(cutoff: str, versions: dict[str, str]) -> dict[str, str]:
    """The variables for the managers whose version is known to support a cut-off date, and for no other."""
    out = {}
    for tool, var, minimum in RELEASE_VARS:
        have = _version_tuple(versions.get(tool, ""))
        if have is not None and have >= minimum:
            out[var] = cutoff
    return out


def release_env_of(state: dict) -> dict[str, str]:
    """The variables a run applies, read back from its state: only the names above, only short strings. A state from
    before the setting existed applies nothing."""
    raw, known = state.get("release_env"), {v for _, v, _ in RELEASE_VARS}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items()
            if k in known and isinstance(v, str) and 0 < len(v) <= MAX_RELEASE_VALUE and v.isprintable()}


def release_rule(cutoff: str, days: int) -> str:
    return (f"packages published after {cutoff} ({days} days before this run began) are refused by the package managers "
            "here; a dependency newer than that, or one that does not exist, will not resolve. Use a version published "
            "before then, and do not try to override the cut-off")


def release_reaches(env: dict[str, str], stack: stacks.Stack | None) -> bool:
    """Whether the cut-off can be why a setup failed: always for a build without a stack (its setup_cmd is the agent's), and for a build with
    one only when a package manager the stack names in `tools` is given the date (a Gradle or `go mod` setup is not held to it). Pure."""
    return stack is None or any(var in env for tool, var, _ in RELEASE_VARS if tool in stack.tools)


def release_note(cutoff: str) -> str:
    """Appended to a red `setup_cmd`: the cut-off may be why."""
    return (f"\nThe installs run under a release-age cut-off: packages published after {cutoff} are refused. If the output "
            "says a package was not found or has no matching version, it is newer than that or misspelt: check the name, "
            "pick an older version published before then, or drop the dependency. Do not override the cut-off.")
