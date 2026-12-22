"""Stacks: how one language is built and judged, defined by the factory and not by the agent that is judged by it.

A stack is a directory `<stacks_dir>/<name>/` of the factory's repository:

    stack.toml   the definition: setup command, stages (each with a name and a command), the count rule of the test stage,
                 metrics with floors, marker patterns, extra Bash allowlist entries, binaries that must be installed
    guide.md     text for the scaffold and implement sessions (optional)
    files/       copied into the build at the same relative path and pinned byte for byte (optional)

This module is the model and its loading: frozen dataclasses, and a `load` that refuses a bad stack with a message that
names it. Nothing here runs a command or looks at a build: `gate.py` runs and judges a stack's stages, `nodes.py` wires a
stack into a run. A stack is read from disk once, when a run chooses it. From then on the run keeps its own copy of the
definition, the guide and every file with its bytes and mode (`snapshot`, in `state["stack_def"]`, turned back into a `Stack`
by `from_snapshot` through the same validation and limits), and the git blob id of each file is pinned (`state["stack_files"]`).
The stages, the contract check, the markers, the metrics, the Bash entries, the guide, the files placed into the build and
the report all come from that copy, so editing or deleting the factory's repository in the middle of a run cannot change
what the run is judged by. What stays live is the operator's own configuration: `[quality.min]` in config.toml replaces a
stack's minimums, and `[quality] stacks` says which stacks a contract may name.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from . import gitops, services as services_mod, treecheck
from .sandbox import ROOT

NAME_RE = re.compile(r"[a-z][a-z0-9_-]{0,29}")   # a stack, a stage, a metric (at most 30 characters: an event line is bounded)
TOOL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
STACK_LINE = re.compile(r"^Stack:[ \t]*([a-z][a-z0-9_-]{0,29})[ \t]*\r?$", re.MULTILINE)
MODES = ("sum", "lines", "one")
TEST_STAGE = "test"
MAX_GUIDE_BYTES = 64 * 1024
MAX_FILE_BYTES = 256 * 1024   # one stack file; a run keeps every file of its stack in its state (see `snapshot`)
MAX_TOTAL_BYTES = 1024 * 1024  # all of them
MAX_FILES = 200
MAX_STAGES = 20
DEFAULT_FROZEN_UNVERIFIED = 3   # attempts a build may commit whose frozen tests were not all re-run on the new code (`support`, `inconclusive`)
CONFIG_KEYS = ("stacks", "require_stack", "require_pbt", "red_check", "mutation", "frozen_tests", "frozen_unverified", "min")   # `[quality]`
SNAPSHOT_FORMAT = 1
TOOLBOX_KEYS = ("install", "check", "bin")
MAX_TOOLBOX_FILES = 100   # files an `install` command names, directly or through a directory (each at most MAX_FILE_BYTES)

_TOP_KEYS = {"name", "setup_cmd", "setup_outputs", "gitignore", "test_paths", "neutral_paths", "forbidden_paths", "skip_markers", "test_markers",
             "suppress_markers", "bash_allow", "tools", "toolbox", "env", "run", "mutation", "stage", "services"}
MARKER_KEYS = ("skip_markers", "test_markers", "suppress_markers")
_STAGE_KEYS = {"name", "cmd", "count", "metrics", "refuse", "ids"}
_IDS_KEYS = {"pattern", "failed", "backward"}
_REFUSE_KEYS = {"pattern", "message"}
MAX_REFUSALS = 20          # patterns one stage may refuse
MAX_REFUSAL_MESSAGE = 200  # characters of the message of one refusal (it is printed in a reason)
_COUNT_KEYS = {"pattern", "mode"}
_METRIC_KEYS = {"name", "pattern", "min", "unit"}


class StackError(ValueError):
    """A stack that cannot be used; the message names the stack and the rule it breaks."""


@dataclass(frozen=True)
class Count:
    pattern: str   # one capture group
    mode: str      # "one": exactly one match, its capture group is the count (zero or several matches: no count); "sum": add the
                   # capture groups of every match; "lines": count the matches


@dataclass(frozen=True)
class Metric:
    name: str
    pattern: str            # one capture group: the value; the stage must print it exactly once
    min: float | None = None
    unit: str = ""          # text printed after the value in a message ("%")


@dataclass(frozen=True)
class Refusal:
    """An outcome a stage may not have: after the stage exits 0, a line of its output that `pattern` matches makes it red with
    `message` (see `gate.refused_lines`). For what the runner may legally report and the gate may not accept, whatever source
    spelling produced it (a skipped, xfailed or deselected test in a pytest summary)."""
    pattern: str
    message: str


@dataclass(frozen=True)
class Ids:
    """The test stage's `ids` (only that stage has it): the pattern (one capture group) of the one line the stage's factory-owned test program
    prints, `FACTORY-TEST-IDS v1 <base64 of zlib(JSON)>`, which lists the tests that passed and the tests that failed by id (`gate.parse_ids`).
    The line is printed exactly once, and is taken out of the output a session reads.
    `failed` (optional): a pattern (one capture group) of the lines in which the runner's own output names a failing test, as the id or as the id followed
    by `[` and a parametrisation (`FAILED tests/test_a.py::test_x[1] - ...`): the backward run does not believe an id line that calls such a test passed.
    `backward` (optional): the command the backward run runs in place of the test stage's own (the Python stack asks pytest to go on after a module
    that cannot be collected, which the gate itself must not)."""
    pattern: str
    failed: str | None = None
    backward: str | None = None


@dataclass(frozen=True)
class Stage:
    name: str
    cmd: str
    count: Count | None = None          # only the test stage
    metrics: tuple[Metric, ...] = ()
    refuse: tuple[Refusal, ...] = ()
    ids: Ids | None = None              # only the test stage: the test ids it prints (frozen tests)


# ---- `env`, `[run]` and `[mutation]`

ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
ENV_REFUSED = frozenset({"PATH", "HOME", "PWD", "OLDPWD", "SHELL", "USER", "LOGNAME", "TMPDIR", "IFS", "ENV", "BASH_ENV", "CI", "NO_COLOR",
                         "FORCE_COLOR", "HOLDOUT_TMP"})   # the shell's, and what the sandbox and the scenarios set themselves
ENV_REFUSED_PREFIXES = ("LD_", "PYTHON", "GIT_", "UV_", "PIP_", "NPM_", "BASH_FUNC_",   # what loads code, what the release-age rule sets
                        "PG", "DATABASE_URL", "JDBC_DATABASE_URL", "FACTORY_SERVICES", "FACTORY_PG_TIMEZONE", "DOCKER_",   # what the orchestrator sets for a service, and Docker's own
                        "JAVA_", "JDK_", "GRADLE_", "MAVEN_", "ANT_", "KOTLIN_", "NODE_", "RUBY", "PERL", "CARGO_", "RUSTC", "RUSTFLAGS")   # a tool's own
ENV_REFUSED |= {"CLASSPATH", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "GRADLE_OPTS", "NODE_OPTIONS", "GOROOT", "GOPATH", "GOEXPERIMENT"}
ENV_REFUSED |= {"_JAVA_OPTIONS", "CC", "CXX", "CPP", "LD", "AR", "AS", "GCONV_PATH", "LOCPATH", "NLSPATH", "HOSTALIASES", "SHELLOPTS", "BASHOPTS",
                "PS4", "PROMPT_COMMAND"}   # what runs another program or loads code (a compiler, a locale module, a shell's trace hook)
ENV_REFUSED_PREFIXES += ("CGO_", "PYTEST_", "COVERAGE_")   # cgo's compiler flags, pytest's plugins and options, coverage's start hook
ENV_REFUSED_FAMILIES = ("GO",)   # the Go toolchain's (GOENV, GOWORK, GOSUMDB, GOPROXY...): refused in a stack's `[env]` but for what ENV_ALLOWED lists
ENV_REFUSED_VALUES = (("GOFLAGS", re.compile(r"-toolexec|-overlay|-modfile")),)   # a name that is allowed with a value that loads code or other files
MAX_ENV = 20
MAX_ENV_VALUE = 200
MUTATION_LANGUAGES = ("python", "go", "kotlin")
MAX_MUTANTS = 40
_MUTATION_KEYS = {"paths", "language", "cmd", "invalid", "max", "min", "budget_s", "cache_env", "least",
                  "tool", "tool_pattern", "tool_survivor", "tool_timeout_s"}
MUTATION_LEAST = 5       # changes counted before the time budget may end the check: 3 of 5 is exactly the shipped floor of 60 %
MUTATION_LEAST_MIN = 4   # the fewest a verdict is made on (`gate.MIN_COUNTED`)
MAX_MUTATION_BUDGET_S = 3600
_RUN_KEYS = {"prepare", "refuse", "example"}
MAX_RUN_MESSAGE = 400   # a `[run]` refusal's message is printed as the reason of a red contract


@dataclass(frozen=True)
class Run:
    """A stack's `[run]`: how the program the build ships is run by the scenarios that judge it. `prepare` is a command run once per
    hidden-scenario run, in a copy of the set-up export, offline: what it writes is there for every scenario (the program is built
    once, not at every scenario). `refuse` are patterns a contract's `run_cmd` may not match (each with the message that says what to
    write instead): a run command that hides the program's own exit status. `example` is the `run_cmd` the scaffold prompt shows."""
    prepare: str | None = None
    refuse: tuple["Refusal", ...] = ()
    example: str | None = None


@dataclass(frozen=True)
class MutationTool:
    """A stack's own mutation tool (`[mutation] tool`, `tool_pattern`, `tool_survivor`, `tool_timeout_s`; run by `factory/mutation_tool.py`): `cmd` is
    run once in the sandbox, offline, with `{files}` replaced by the changed source files; `pattern` reads `killed` and `total` (named groups) from
    its output; `survivor` (optional) matches one line per survivor; `timeout_s` caps the run (never above the test timeout)."""
    cmd: str
    pattern: str
    survivor: str = ""
    timeout_s: int = 300


@dataclass(frozen=True)
class Mutation:
    """A stack's `[mutation]`: after every stage is green the orchestrator changes the code under `paths` one token at a time
    (`mutate.py`; `language` says which lexer) and runs `cmd` on each change. A change is *invalid* when the output matches `invalid` (it
    did not compile): not counted. At most `max` changes are counted per gate run; fewer than `min` percent noticed is a red gate. `max` is
    chosen with `min` so that the floor is the floor: `min` percent of `max` is a whole number (60 % of 10 is 6; of 12 it is 7.2, so 8 of 12,
    66.7 %, was the least that passed). `budget_s`: seconds the changed runs may take (the run on the code as it is is not counted; 0 is no
    limit): when they are spent the check judges what it counted, but never before `least` changes were counted (4 to `max`; default 5): a
    suite whose runs are slow pays for those runs, it does not pass without being judged. `cache_env`: the name of a variable (Go's `GOCACHE`)
    that holds a directory of this check which the baseline run fills and each change runs with as a throwaway layer (`gate.run_mutation`)."""
    paths: str
    language: str
    cmd: str
    invalid: str | None = None
    max: int = 12
    min: float = 60.0
    budget_s: int = 0
    cache_env: str = ""
    least: int = field(default=MUTATION_LEAST, repr=False)   # not in the repr: the seed of the changes drawn is made from it, and it does not change which are
    tool: MutationTool | None = field(default=None, repr=False)   # a tool of the stack's toolbox that replaces the factory's own changes (None: the built-in ones); not in the repr, for the same reason


@dataclass(frozen=True)
class StackFile:
    path: str          # relative, with `/`
    data: bytes
    executable: bool   # git's two regular modes: 100755 or 100644


_PLACEHOLDER = re.compile(r"\{(dir|stack)\}")
_STACK_USE = re.compile(r"\{stack\}(/[A-Za-z0-9_.+/-]*)?")   # a use of the stack directory: only as the prefix of a path
_BIN_PART = re.compile(r"[A-Za-z0-9_.+-]+")


@dataclass(frozen=True)
class Toolbox:
    """A stack's `[toolbox]`: the judges (linters, a type checker) installed once by the operator into a directory the factory owns
    (`factory stacks install`), outside every build, and put first on PATH, read-only, for the stages and the sessions of a run.
    `install` runs on the host with the network on, `check` (in the sandbox, with the stage environment) exits 0 when the toolbox is
    usable, `bin` is the directory inside the toolbox that goes on PATH. `{dir}` (the toolbox directory) and `{stack}` (the
    stack's own directory) are the only placeholders; `{stack}` only as the prefix of a file's path, and only in `install`: every
    file the install reads is named that way, because the digest covers the table and the bytes of those files, so that a changed
    definition is a new directory. `digest` is that SHA-256 (64 hex digits)."""
    install: str
    check: str
    bin: str
    digest: str

    @property
    def names(self) -> tuple[str, ...]:
        """The files of the stack directory the `install` command names (`{stack}/<path>`), sorted, each once."""
        return _named(self.install)

    @property
    def table(self) -> dict[str, str]:
        return {"install": self.install, "check": self.check, "bin": self.bin}

    def dirname(self, stack: str) -> str:
        """The name of this toolbox's directory below the factory's toolbox directory: the stack's name and the start of the digest."""
        return f"{stack}-{self.digest[:16]}"

    @staticmethod
    def fill(text: str, directory: Path, stack_dir: Path | None) -> str:
        """`text` with `{dir}` and `{stack}` replaced by the shell-quoted absolute paths (one pass: a substituted path is never
        looked at again); any other use of a brace is left alone. A `{stack}` without `stack_dir` is a StackError."""
        def sub(m: re.Match) -> str:
            if m.group(1) == "dir":
                return shlex.quote(os.path.abspath(directory))
            if stack_dir is None:
                raise StackError("a toolbox command that names {stack} cannot be filled in without the stack's directory")
            return shlex.quote(os.path.abspath(stack_dir))
        return _PLACEHOLDER.sub(sub, text)


@dataclass(frozen=True)
class Stack:
    name: str
    stages: tuple[Stage, ...]
    setup_cmd: str | None = None
    test_paths: str | None = None
    skip_markers: str | None = None        # regex: refused on every added line
    test_markers: str | None = None        # regex: refused on the added lines of the files `test_paths` names, reported as a skip marker
    suppress_markers: str | None = None
    bash_allow: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    guide: str = ""
    files: tuple[StackFile, ...] = ()
    setup_outputs: tuple[str, ...] = ()    # directory prefixes (`.venv/`) the setup command may fill: nothing else may differ from the tree
    gitignore: tuple[str, ...] = ()        # ignore lines for what the stack's own tools write in the workspace (coverage data, caches, build output): added to the project's .gitignore
    forbidden_paths: str | None = None     # regex: no path of a build's tree may match it (the stack's own files aside)
    neutral_paths: str | None = None       # regex: manifests and lock files, neither a test nor an implementation for the red check
    toolbox: Toolbox | None = None         # the judges the factory installs itself (see `Toolbox`)
    env: tuple[tuple[str, str], ...] = ()  # variables for the stage commands, the red check, the mutation runs, the scenarios and the sessions (not the setup)
    run: Run | None = None                 # how the scenarios run the program (see `Run`)
    mutation: Mutation | None = None       # the mutation check (see `Mutation`); a stack without the table has none
    services: tuple[str, ...] = ()         # the services this stack has a guide section, a fixture and defects for (`guide-<service>.md`)
    service_guides: tuple[tuple[str, str], ...] = ()   # (service, the text of its `guide-<service>.md`): appended to the guide of a run that has the service

    def service_guide(self, name: str) -> str:
        """The text of the stack's `guide-<name>.md` ("" when the stack does not offer the service)."""
        return dict(self.service_guides).get(name, "")

    @property
    def mutation_re(self) -> re.Pattern | None:
        return re.compile(self.mutation.paths, re.MULTILINE) if self.mutation else None

    @property
    def test_stage(self) -> Stage:
        return next(s for s in self.stages if s.name == TEST_STAGE)

    @property
    def count(self) -> Count:
        return self.test_stage.count   # type: ignore[return-value]  (a loaded stack always has one)

    @property
    def ids(self) -> Ids | None:
        return self.test_stage.ids

    @property
    def skip_re(self) -> re.Pattern | None:
        return re.compile(self.skip_markers) if self.skip_markers else None

    @property
    def test_re(self) -> re.Pattern | None:
        return re.compile(self.test_markers) if self.test_markers else None

    def is_test(self, path: str) -> bool:
        """Whether `path` is a test file as far as `test_markers` is concerned: the stack's `test_paths`, else the factory's own
        idea of one (`gitops.TEST_PATH`)."""
        return bool((re.compile(self.test_paths) if self.test_paths else gitops.TEST_PATH).search(path))

    @property
    def suppress_re(self) -> re.Pattern | None:
        return re.compile(self.suppress_markers) if self.suppress_markers else None

    @property
    def forbidden_re(self) -> re.Pattern | None:
        return re.compile(self.forbidden_paths) if self.forbidden_paths else None

    @property
    def neutral_re(self) -> re.Pattern | None:
        return re.compile(self.neutral_paths) if self.neutral_paths else None

    @property
    def file_paths(self) -> tuple[str, ...]:
        return tuple(f.path for f in self.files)

    @property
    def metrics(self) -> tuple[tuple[Stage, Metric], ...]:
        return tuple((s, m) for s in self.stages for m in s.metrics)


def stacks_path(cfg: dict) -> Path:
    """The directory that holds the stacks (`stacks_dir`; relative to the factory's own directory, like `bench_dir`)."""
    return (ROOT / Path(cfg.get("stacks_dir", "stacks")).expanduser()).resolve()


def check_config(table: object) -> str | None:
    """A problem with a `[quality]` table, or None. Pure: it looks at no file."""
    if not isinstance(table, dict):
        return "[quality] must be a table"
    for key in table:
        if key not in CONFIG_KEYS:
            return f"[quality] {str(key)[:40]!r}: not a key (have: {', '.join(CONFIG_KEYS)})"
    names = table.get("stacks", [])
    if (not isinstance(names, list) or not all(isinstance(n, str) and NAME_RE.fullmatch(n) for n in names)
            or len(set(names)) != len(names)):
        return "[quality] stacks must be a list of distinct stack names (lower case letters, digits, - and _)"
    if not isinstance(table.get("require_stack", False), bool):
        return "[quality] require_stack must be true or false"
    if not isinstance(table.get("require_pbt", False), bool):
        return "[quality] require_pbt must be true or false"
    if table.get("require_stack") and not names:
        return "[quality] require_stack is on and [quality] stacks is empty: no build could ever have a stack (list the stacks it may use)"
    if not isinstance(table.get("red_check", True), bool):
        return "[quality] red_check must be true or false"
    if not isinstance(table.get("mutation", True), bool):
        return "[quality] mutation must be true or false"
    if not isinstance(table.get("frozen_tests", True), bool):
        return "[quality] frozen_tests must be true or false"
    unverified = table.get("frozen_unverified", DEFAULT_FROZEN_UNVERIFIED)
    if type(unverified) is not int or not 0 <= unverified <= 1000:
        return "[quality] frozen_unverified must be a whole number from 0 to 1000 (how many attempts a build may commit whose earlier tests could not all be run again)"
    floors = table.get("min", {})
    if not isinstance(floors, dict):
        return "[quality.min] must be a table of metric name = number"
    for name, floor in floors.items():
        if not NAME_RE.fullmatch(str(name)) or not _number(floor):
            return f"[quality.min] {str(name)[:40]!r}: a metric name needs a number (not a string or a boolean)"
    return None


def check(cfg: dict, also: Iterable[str] = ()) -> str | None:
    """A problem with the stacks a run may use, or None: every stack `[quality] stacks` allows (and `also`, a stack a run
    began with) must load. Reads nothing when none is allowed and none is named."""
    names = list(dict.fromkeys([*((cfg.get("quality") or {}).get("stacks") or []), *also]))
    for name in names:
        try:
            load(stacks_path(cfg), name)
        except StackError as e:
            return f"[quality] stacks: {e}"
    return None


def check_only(cfg: dict, names: Iterable[str]) -> str | None:
    """A problem with exactly the stacks `names`, or None: what a run that has its stack checks (`check` loads every stack that is allowed,
    for a run that has none yet). A stack the run does not use cannot stop it."""
    for name in dict.fromkeys(names):
        try:
            load(stacks_path(cfg), name)
        except StackError as e:
            return f"[quality] stacks: {e}"
    return None


def unloadable(cfg: dict, names: Iterable[str]) -> dict[str, str]:
    """{name: why} of the stacks of `names` that cannot be loaded (the text of the `StackError`); empty when all can."""
    found: dict[str, str] = {}
    for name in dict.fromkeys(names):
        try:
            load(stacks_path(cfg), name)
        except StackError as e:
            found[name] = str(e)
    return found


def not_allowed(name: str, allowed: Iterable[str], subject: str | None = None) -> str:
    """`stack 'x' is not one of the allowed stacks (a, b)`: the one message for a stack `[quality] stacks` does not list.
    `subject` replaces the leading `stack 'x'` (the command line says `--stack 'x'`)."""
    return (f"{subject or f'stack {name!r}'} is not one of the allowed stacks "
            f"({', '.join(allowed) or 'none: [quality] stacks is empty'})")


def stack_line(text: str) -> str | None:
    """The name on the first `Stack: <name>` line of a document, or None."""
    m = STACK_LINE.search(text)
    return m.group(1) if m else None


def missing_tools(stack: Stack, which=shutil.which) -> list[str]:
    """The binaries of `stack.tools` that are not on PATH."""
    return [t for t in stack.tools if which(t) is None]


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _regex(stack: str, what: str, pattern: object, groups: int | None = None) -> str:
    if not isinstance(pattern, str) or not pattern:
        raise StackError(f"stack {stack}: {what} must be a non-empty regular expression")
    try:
        compiled = re.compile(pattern, re.MULTILINE)
    except re.error as e:
        raise StackError(f"stack {stack}: {what} is not a regular expression ({e})") from None
    if groups is not None and compiled.groups != groups:
        raise StackError(f"stack {stack}: {what} must have exactly {groups} capture group, it has {compiled.groups}")
    return pattern


def _text(stack: str, what: str, v: object) -> str:
    if not isinstance(v, str) or not v.strip():
        raise StackError(f"stack {stack}: {what} must be a non-empty string")
    return v


def _unknown(stack: str, where: str, table: dict, allowed: set[str]) -> None:
    if extra := sorted(set(table) - allowed):
        raise StackError(f"stack {stack}: {where} has keys the factory does not read: {', '.join(map(repr, extra))} "
                         f"(allowed: {', '.join(sorted(allowed))})")


def _metric(stack: str, stage: str, raw: object) -> Metric:
    if not isinstance(raw, dict):
        raise StackError(f"stack {stack}: stage {stage}: a metric must be a table")
    _unknown(stack, f"a metric of stage {stage}", raw, _METRIC_KEYS)
    name = raw.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise StackError(f"stack {stack}: stage {stage}: a metric needs a name matching [a-z][a-z0-9_-]*")
    pattern = _regex(stack, f"metric {name} pattern", raw.get("pattern"), 1)
    floor = raw.get("min")
    if floor is not None and not _number(floor):
        raise StackError(f"stack {stack}: metric {name}: min must be a number")
    unit = raw.get("unit", "")
    if not isinstance(unit, str) or len(unit) > 8 or not unit.isprintable():
        raise StackError(f"stack {stack}: metric {name}: unit must be a short string")
    return Metric(name, pattern, floor, unit)


def _refuse(stack: str, stage: str, raw: object) -> tuple[Refusal, ...]:
    """The `refuse` list of a stage: tables of a regular expression (any number of groups) and a one-line message."""
    if not isinstance(raw, list):
        raise StackError(f"stack {stack}: stage {stage}: refuse must be a list of tables with a pattern and a message")
    if len(raw) > MAX_REFUSALS:
        raise StackError(f"stack {stack}: stage {stage}: refuse has at most {MAX_REFUSALS} entries")
    found = []
    for r in raw:
        if not isinstance(r, dict):
            raise StackError(f"stack {stack}: stage {stage}: a refusal must be a table with a pattern and a message")
        _unknown(stack, f"a refusal of stage {stage}", r, _REFUSE_KEYS)
        message = r.get("message")
        if (not isinstance(message, str) or not message.strip() or len(message) > MAX_REFUSAL_MESSAGE or not message.isprintable()):
            raise StackError(f"stack {stack}: stage {stage}: a refusal needs a message of one printable line "
                             f"(at most {MAX_REFUSAL_MESSAGE} characters)")
        found.append(Refusal(_regex(stack, f"stage {stage} refuse pattern", r.get("pattern")), message))
    return tuple(found)


def _stage(stack: str, raw: object) -> Stage:
    if not isinstance(raw, dict):
        raise StackError(f"stack {stack}: a stage must be a table")
    _unknown(stack, f"stage {str(raw.get('name'))[:40]}", raw, _STAGE_KEYS)
    name = raw.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise StackError(f"stack {stack}: a stage name must match [a-z][a-z0-9_-]* (got {str(name)[:40]!r})")
    cmd = _text(stack, f"stage {name} cmd", raw.get("cmd"))
    count = None
    if "count" in raw:
        if name != TEST_STAGE:
            raise StackError(f"stack {stack}: stage {name}: only the {TEST_STAGE} stage has a count")
        c = raw["count"]
        if not isinstance(c, dict):
            raise StackError(f"stack {stack}: the count must be a table with a pattern and a mode")
        _unknown(stack, "the count", c, _COUNT_KEYS)
        if c.get("mode") not in MODES:
            raise StackError(f"stack {stack}: the count mode must be one of: {', '.join(MODES)}")
        count = Count(_regex(stack, "the count pattern", c.get("pattern"), 1), c["mode"])
    ids = None
    if "ids" in raw:
        if name != TEST_STAGE:
            raise StackError(f"stack {stack}: stage {name}: only the {TEST_STAGE} stage has ids")
        i = raw["ids"]
        if not isinstance(i, dict):
            raise StackError(f"stack {stack}: ids must be a table with a pattern")
        _unknown(stack, "ids", i, _IDS_KEYS)
        ids = Ids(_regex(stack, "the ids pattern", i.get("pattern"), 1),
                  _regex(stack, "the ids failed pattern", i["failed"], 1) if "failed" in i else None,
                  _text(stack, "the ids backward command", i["backward"]) if "backward" in i else None)
    metrics = raw.get("metrics", [])
    if not isinstance(metrics, list):
        raise StackError(f"stack {stack}: stage {name}: metrics must be a list")
    return Stage(name, cmd, count, tuple(_metric(stack, name, m) for m in metrics), _refuse(stack, name, raw.get("refuse", [])), ids)


ENV_ALLOWED = {"PYTHONDONTWRITEBYTECODE": "1", "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=vendor"}   # a name under a refused prefix or family that loads nothing as set here, and the one value it may have


def _env_refused(name: str) -> bool:
    return name not in ENV_ALLOWED and (name in ENV_REFUSED or name.startswith(ENV_REFUSED_PREFIXES))


ENV_KEPT = frozenset({"PATH", "HOME", "PWD", "OLDPWD", "SHELL", "USER", "LOGNAME", "TMPDIR", "IFS", "CI", "NO_COLOR", "FORCE_COLOR", "HOLDOUT_TMP",
                      "JAVA_HOME"})   # refused for a stack's `[env]` because the shell, the sandbox or the location of a JDK is the operator's: they stay in a build's commands


def env_dropped(name: str) -> bool:
    """Whether a stack build's commands and sessions do not get this variable of the operator's environment: the ones a stack's `[env]` may not set
    because they load code into a tool or change what it runs (`JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS`, `GRADLE_OPTS`, `NODE_OPTIONS`,
    `COVERAGE_PROCESS_START`, `PYTEST_ADDOPTS`, `GOFLAGS`, ... : the one list, `_env_refused` and the `GO*` family), except what is the shell's or the
    operator's own place of a tool (`ENV_KEPT`). A stack's own `[env]` is set after this, so what it says arrives."""
    return name not in ENV_KEPT and (_env_refused(name) or name.startswith(ENV_REFUSED_FAMILIES) or name in ENV_ALLOWED)


def _env_family_refused(name: str) -> bool:
    """A name of a family only a stack's `[env]` may not use (`GO*`): not a refusal for a `[mutation] cache_env`, which names the variable the
    orchestrator fills with its own directory (Go's `GOCACHE`)."""
    return name not in ENV_ALLOWED and name.startswith(ENV_REFUSED_FAMILIES)


def _env(stack: str, raw: object) -> tuple[tuple[str, str], ...]:
    """The `env` table: names of capital letters, digits and `_`, string values on one printable line. Refused: what the shell, the sandbox
    or the release-age rule sets, and what loads code (`LD_*`, `PYTHON*`, `GIT_*`)."""
    if not isinstance(raw, dict) or len(raw) > MAX_ENV:
        raise StackError(f"stack {stack}: env must be a table of at most {MAX_ENV} NAME = \"value\" entries")
    for name, value in raw.items():
        if isinstance(name, str) and (_env_refused(name) or _env_family_refused(name)):   # by name, before the shape of the name is judged
            raise StackError(f"stack {stack}: env: {name} is set by the shell, the sandbox or the release-age rule, or loads code or changes what a "
                             "tool runs: it may not be a stack's")
        if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
            raise StackError(f"stack {stack}: env: {str(name)[:40]!r} is not a variable name (capital letters, digits and _)")
        if _env_refused(name):
            raise StackError(f"stack {stack}: env: {name} is set by the shell, the sandbox or the release-age rule, or loads code: "
                             "it may not be a stack's")
        if name in ENV_ALLOWED and value != ENV_ALLOWED[name]:
            raise StackError(f"stack {stack}: env: {name} may only be {ENV_ALLOWED[name]!r}")
        if isinstance(value, str) and any(n == name and p.search(value) for n, p in ENV_REFUSED_VALUES):
            raise StackError(f"stack {stack}: env: {name} may not be given a value that loads code or other files into the tool")
        if not isinstance(value, str) or len(value) > MAX_ENV_VALUE or not value.isprintable():
            raise StackError(f"stack {stack}: env: {name} must be a string of one printable line (at most {MAX_ENV_VALUE} characters)")
    return tuple(sorted(raw.items()))


def _run(stack: str, raw: object) -> Run:
    """The `[run]` table: `prepare` and `example` non-empty strings, `refuse` a list of tables with a pattern and a message."""
    if not isinstance(raw, dict):
        raise StackError(f"stack {stack}: [run] must be a table")
    _unknown(stack, "[run]", raw, _RUN_KEYS)
    prepare = _text(stack, "[run] prepare", raw["prepare"]) if "prepare" in raw else None
    example = _text(stack, "[run] example", raw["example"]) if "example" in raw else None
    refusals = raw.get("refuse", [])
    if not isinstance(refusals, list) or len(refusals) > MAX_REFUSALS:
        raise StackError(f"stack {stack}: [run] refuse must be a list of at most {MAX_REFUSALS} tables with a pattern and a message")
    found = []
    for r in refusals:
        if not isinstance(r, dict):
            raise StackError(f"stack {stack}: [run] a refusal must be a table with a pattern and a message")
        _unknown(stack, "a refusal of [run]", r, _REFUSE_KEYS)
        message = r.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > MAX_RUN_MESSAGE or not message.isprintable():
            raise StackError(f"stack {stack}: [run] a refusal needs a message of one printable line (at most {MAX_RUN_MESSAGE} characters)")
        found.append(Refusal(_regex(stack, "[run] refuse pattern", r.get("pattern")), message))
    return Run(prepare, tuple(found), example)


def _mutation(stack: str, raw: object) -> Mutation:
    """The `[mutation]` table: `paths` (a regex), `language` (one of MUTATION_LANGUAGES), `cmd`, optionally `invalid` (a regex), `max` (1 to
    MAX_MUTANTS, an integer) and `min` (0 to 100)."""
    if not isinstance(raw, dict):
        raise StackError(f"stack {stack}: [mutation] must be a table")
    _unknown(stack, "[mutation]", raw, _MUTATION_KEYS)
    for key in ("paths", "language", "cmd"):
        if key not in raw:
            raise StackError(f"stack {stack}: [mutation] needs {key}")
    if raw["language"] not in MUTATION_LANGUAGES:
        raise StackError(f"stack {stack}: [mutation] language must be one of: {', '.join(MUTATION_LANGUAGES)}")
    invalid = _regex(stack, "[mutation] invalid", raw["invalid"]) if "invalid" in raw else None
    count = raw.get("max", 12)
    if type(count) is not int or not 1 <= count <= MAX_MUTANTS:
        raise StackError(f"stack {stack}: [mutation] max must be a whole number from 1 to {MAX_MUTANTS}")
    floor = raw.get("min", 60.0)
    if not _number(floor) or not 0 <= floor <= 100:
        raise StackError(f"stack {stack}: [mutation] min must be a number from 0 to 100 (a percent)")
    budget = raw.get("budget_s", 0)
    if type(budget) is not int or not 0 <= budget <= MAX_MUTATION_BUDGET_S:
        raise StackError(f"stack {stack}: [mutation] budget_s must be a whole number of seconds from 0 (no limit) to {MAX_MUTATION_BUDGET_S}")
    cache_env = raw.get("cache_env", "")
    if not isinstance(cache_env, str) or (cache_env and (not ENV_NAME.fullmatch(cache_env) or _env_refused(cache_env))):
        raise StackError(f"stack {stack}: [mutation] cache_env must be the name of an environment variable (capitals, digits and `_`)")
    least = raw.get("least", min(MUTATION_LEAST, max(count, MUTATION_LEAST_MIN)))
    if type(least) is not int or not MUTATION_LEAST_MIN <= least <= max(count, MUTATION_LEAST_MIN):
        raise StackError(f"stack {stack}: [mutation] least must be a whole number from {MUTATION_LEAST_MIN} to max ({count}): the changes counted "
                         "before the time budget may end the check")
    return Mutation(_regex(stack, "[mutation] paths", raw["paths"]), raw["language"], _text(stack, "[mutation] cmd", raw["cmd"]), invalid,
                    count, float(floor), budget, cache_env, least, _mutation_tool(stack, raw))


def _mutation_tool(stack: str, raw: dict) -> MutationTool | None:
    """The stack's own tool of `[mutation]` (`tool` with `{files}`, `tool_pattern` with the named groups `killed` and `total`), None when it declares none."""
    if "tool" not in raw:
        if extra := sorted(k for k in raw if k.startswith("tool_")):
            raise StackError(f"stack {stack}: [mutation] {extra[0]} without a `tool`")
        return None
    cmd = _text(stack, "[mutation] tool", raw["tool"])
    if "{files}" not in cmd:
        raise StackError(f"stack {stack}: [mutation] tool must hold `{{files}}`, where the changed source files go")
    pattern = _regex(stack, "[mutation] tool_pattern", raw.get("tool_pattern"))
    if {"killed", "total"} - set(re.compile(pattern).groupindex):
        raise StackError(f"stack {stack}: [mutation] tool_pattern must have the named groups (?P<killed>...) and (?P<total>...)")
    survivor = _regex(stack, "[mutation] tool_survivor", raw["tool_survivor"]) if "tool_survivor" in raw else ""
    seconds = raw.get("tool_timeout_s", 300)
    if type(seconds) is not int or not 1 <= seconds <= MAX_MUTATION_BUDGET_S:
        raise StackError(f"stack {stack}: [mutation] tool_timeout_s must be a whole number of seconds from 1 to {MAX_MUTATION_BUDGET_S}")
    return MutationTool(cmd, pattern, survivor, seconds)


def is_cache(path: Path) -> bool:
    """A Python bytecode cache, which a developer's own tools may leave beside a stack's files (loading a program of the stack writes it): a real
    `__pycache__` directory or a regular `*.pyc` / `*.pyo` file. It is skipped wherever a stack's files are listed (never read, so never copied
    into a build, never in a digest or a snapshot) and is no refusal; a link or any other kind of file with such a name is not one (it is
    refused as it always was)."""
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return False
    return (stat.S_ISDIR(mode) and path.name == "__pycache__") or (stat.S_ISREG(mode) and path.name.endswith((".pyc", ".pyo")))


def _files(stack: str, directory: Path) -> tuple[StackFile, ...]:
    """The regular files below `directory`, sorted, each read once. Nothing is followed: a link, FIFO or device is refused."""
    found: list[StackFile] = []
    entries = []
    if not directory.is_dir():
        return ()
    for here, dirs, names in os.walk(directory, followlinks=False):
        dirs.sort()
        dirs[:] = [d for d in dirs if not is_cache(Path(here) / d)]   # a bytecode cache is no part of a stack: not read, not walked
        for n in sorted([*dirs, *names]):
            p = Path(here) / n
            rel = p.relative_to(directory).as_posix()
            mode = os.lstat(p).st_mode
            if stat.S_ISDIR(mode) or is_cache(p):
                continue
            if not stat.S_ISREG(mode):
                kind = "a symbolic link" if stat.S_ISLNK(mode) else "not a regular file"
                raise StackError(f"stack {stack}: files/{rel} is {kind}: a stack file must be a regular file")
            if ".git" in rel.split("/"):
                raise StackError(f"stack {stack}: files/{rel} is below a .git directory: a build cannot commit it")
            if rel == ".factory/contract.json":
                raise StackError(f"stack {stack}: files/{rel} is the contract: the agent writes it")
            size = os.lstat(p).st_size
            if size > MAX_FILE_BYTES:
                raise StackError(f"stack {stack}: files/{rel} is too large ({size} bytes; the limit is {MAX_FILE_BYTES})")
            if len(found) >= MAX_FILES:
                raise StackError(f"stack {stack}: more than {MAX_FILES} files")
            if sum(len(f.data) for f in found) + size > MAX_TOTAL_BYTES:
                raise StackError(f"stack {stack}: its files are larger than {MAX_TOTAL_BYTES} bytes together")
            entries.append(treecheck.Entry(rel.encode(), treecheck.EXEC if mode & 0o111 else treecheck.REG, size, None))
            found.append(StackFile(rel, p.read_bytes(), bool(mode & 0o111)))
    if problems := treecheck.problems(entries):
        raise StackError(f"stack {stack}: its files cannot be committed by a build: {'; '.join(problems)}")
    return tuple(sorted(found, key=lambda f: f.path))


def _named(install: str) -> tuple[str, ...]:
    """The paths `{stack}/<path>` an install command names, sorted, each once. StackError for a `{stack}` that is not the prefix of a
    path made of plain components (`{stack}` alone, `{stack}x`, `{stack}/..`): a use the digest could not cover."""
    found = set()
    for m in _STACK_USE.finditer(install):
        rel = (m.group(1) or "")[1:].removesuffix("/")   # `{stack}/checkers/` is the directory `checkers`
        if not rel or {"", ".", ".."} & set(rel.split("/")):
            raise StackError(f"[toolbox] install: {{stack}} must be the prefix of a path of a file of the stack ({{stack}}/install.sh), "
                             f"not {m.group(0)!r}: every file the install reads is named, so that the digest covers its bytes")
        found.add(rel)
    return tuple(sorted(found))


def _toolbox_files(stack: str, root: Path, names: tuple[str, ...]) -> list[tuple[str, bool, bytes]]:
    """(path, executable, bytes) of each file the install names, read from the stack directory `root`; a named directory is every
    file under it, recursively (a path that names nothing, a link anywhere on the way or under it, a file that is not a regular one,
    an empty directory, one that is too large or too many of them are StackError)."""
    found: dict[str, tuple[bool, bytes]] = {}

    def fail(rel: str, why: str) -> StackError:
        return StackError(f"stack {stack}: [toolbox] install names {rel}, which {why}")

    def take(rel: str, here: Path, mode: int) -> None:
        if not stat.S_ISREG(mode):
            raise fail(rel, "is not a regular file or a directory of them")
        size = os.lstat(here).st_size
        if size > MAX_FILE_BYTES:
            raise StackError(f"stack {stack}: {rel} (named by [toolbox] install) is too large ({size} bytes; the limit is {MAX_FILE_BYTES})")
        if len(found) >= MAX_TOOLBOX_FILES and rel not in found:
            raise StackError(f"stack {stack}: [toolbox] install names more than {MAX_TOOLBOX_FILES} files (directories count by their files)")
        found[rel] = (bool(mode & 0o111), here.read_bytes())

    def walk(rel: str, here: Path) -> int:
        count = 0
        try:
            children = sorted(os.listdir(here))
        except OSError as e:
            raise fail(rel, f"cannot be read ({e.strerror})") from None
        for child in children:
            sub, path = f"{rel}/{child}", here / child
            if is_cache(path):   # the toolbox digest is of what the stack ships, not of what a developer's tools left beside it
                continue
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode):
                raise fail(sub, "is a symbolic link")
            if stat.S_ISDIR(mode):
                count += walk(sub, path)
            else:
                take(sub, path, mode)
                count += 1
        return count

    for rel in names:
        here = root
        for part in rel.split("/"):
            here = here / part
            try:
                mode = os.lstat(here).st_mode
            except FileNotFoundError:
                raise StackError(f"stack {stack}: [toolbox] install names {rel}, which does not exist in {root}") from None
            except OSError as e:
                raise fail(rel, f"cannot be read ({e.strerror})") from None
            if stat.S_ISLNK(mode):
                raise fail(rel, "is or lies below a symbolic link")
        if stat.S_ISDIR(mode):
            if not walk(rel, here):
                raise fail(rel, "is a directory with no file in it")
        else:
            take(rel, here, mode)
    return [(rel, executable, data) for rel, (executable, data) in sorted(found.items())]


def _toolbox_digest(table: dict[str, str], files: Iterable[tuple[str, bool, bytes]]) -> str:
    """The SHA-256 of the toolbox table and of the files its install names (path, executable bit, bytes)."""
    doc = {"table": {k: table[k] for k in TOOLBOX_KEYS},
           "files": [[rel, executable, hashlib.sha256(data).hexdigest()] for rel, executable, data in sorted(files)]}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()


def _toolbox(stack: str, raw: object, digest_of: Callable[[dict[str, str], tuple[str, ...]], str]) -> Toolbox:
    """The `[toolbox]` table validated: exactly `install`, `check` and `bin`, each a non-empty string; `bin` a plain relative path
    (no `..`, no `:`); `{stack}` only in `install` and only as the prefix of a path. `digest_of(table, names)` is the digest (the
    files are read from the stack directory by `load`; a run's snapshot gives the one it kept)."""
    if not isinstance(raw, dict):
        raise StackError(f"stack {stack}: [toolbox] must be a table with install, check and bin")
    _unknown(stack, "[toolbox]", raw, set(TOOLBOX_KEYS))
    table = {key: _text(stack, f"[toolbox] {key}", raw.get(key)) for key in TOOLBOX_KEYS}
    parts = table["bin"].split("/")
    if table["bin"].startswith("/") or not all(_BIN_PART.fullmatch(p) and p not in (".", "..") for p in parts):
        raise StackError(f"stack {stack}: [toolbox] bin must be a directory inside the toolbox, relative, of plain components "
                         f"(like \"bin\"), not {table['bin'][:60]!r}")
    if "{stack}" in table["check"]:
        raise StackError(f"stack {stack}: [toolbox] check may not use {{stack}}: it runs in the sandbox, where the stack's directory is not")
    try:
        names = _named(table["install"])
    except StackError as e:
        raise StackError(f"stack {stack}: {e}") from None
    return Toolbox(table["install"], table["check"], table["bin"], digest_of(table, names))


def load(directory: Path, name: str) -> Stack:
    """The stack `name` of the stacks directory `directory`, read and validated; StackError when it is not usable."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise StackError(f"stack name {str(name)[:40]!r} is not a plain name (lower case letters, digits, - and _)")
    root = directory / name
    try:
        raw = tomllib.loads((root / "stack.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StackError(f"stack {name}: {root / 'stack.toml'} does not exist") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise StackError(f"stack {name}: stack.toml cannot be read ({str(e)[:200]})") from None
    try:
        guide_bytes = (root / "guide.md").read_bytes()
    except FileNotFoundError:
        guide_bytes = b""
    except OSError as e:
        raise StackError(f"stack {name}: guide.md cannot be read ({str(e)[:200]})") from None
    guides: dict[str, bytes] = {}
    for service in raw.get("services", []) if isinstance(raw.get("services"), list) else []:
        if isinstance(service, str) and service in services_mod.KNOWN:   # `_build` refuses the others
            try:
                guides[service] = (root / f"guide-{service}.md").read_bytes()
            except FileNotFoundError:
                raise StackError(f"stack {name}: it offers the service {service} but guide-{service}.md does not exist "
                                 "(the section of the guide a run that has the service is given)") from None
            except OSError as e:
                raise StackError(f"stack {name}: guide-{service}.md cannot be read ({str(e)[:200]})") from None
    return _build(name, raw, guide_bytes, lambda: _files(name, root / "files"),
                  lambda table, names: _toolbox_digest(table, _toolbox_files(name, root, names)), guides)


def _services(stack: str, raw: object, guides: Mapping[str, bytes]) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """`services`, validated: a list of the services the factory knows (`services.KNOWN`), each once, and for each its guide section
    (`guides`, the bytes of `guide-<service>.md`: present for exactly the services listed, each within `MAX_GUIDE_BYTES`)."""
    bad = f"stack {stack}: services must be a list of service names the factory knows ({', '.join(services_mod.KNOWN)})"
    if not isinstance(raw, list) or not raw:
        raise StackError(bad)
    for entry in raw:
        if not isinstance(entry, str) or entry not in services_mod.KNOWN:
            raise StackError(f"{bad} (not one: {str(entry)[:40]!r})")
    if len(set(raw)) != len(raw):
        raise StackError(f"stack {stack}: services lists a service twice")
    if set(guides) != set(raw):
        raise StackError(f"stack {stack}: each service it lists needs its guide-<service>.md, and no other (it lists {', '.join(raw)})")
    for service, data in guides.items():
        if len(data) > MAX_GUIDE_BYTES:
            raise StackError(f"stack {stack}: guide-{service}.md is larger than {MAX_GUIDE_BYTES // 1024} KB")
    return tuple(raw), tuple((service, guides[service].decode("utf-8", errors="replace")) for service in raw)


def _build(name: str, raw: dict, guide_bytes: bytes, files_of, digest_of=None, service_guides: Mapping[str, bytes] | None = None) -> Stack:
    """Validate the content of a stack.toml (`raw`), its guide and (`files_of`, a function: the rules are checked in order
    and the files are looked at last) its files, and make the Stack. The one place a stack is judged usable, whether it comes
    from a directory (`load`) or from a run's state (`from_snapshot`). `digest_of`: how the digest of a `[toolbox]` is found (see
    `_toolbox`)."""
    _unknown(name, "stack.toml", raw, _TOP_KEYS)
    if raw.get("name") != name:
        raise StackError(f"stack {name}: name in stack.toml must be {name!r}, the name of its directory (got {str(raw.get('name'))[:40]!r})")
    rows = raw.get("stage")
    if not isinstance(rows, list) or not rows or len(rows) > MAX_STAGES:
        raise StackError(f"stack {name}: it needs between 1 and {MAX_STAGES} [[stage]] tables")
    stages = tuple(_stage(name, r) for r in rows)
    seen: set[str] = set()
    for s in stages:
        if s.name in seen:
            raise StackError(f"stack {name}: stage {s.name} appears more than once")
        seen.add(s.name)
    tests = [s for s in stages if s.name == TEST_STAGE]
    if len(tests) != 1 or tests[0].count is None:
        raise StackError(f"stack {name}: exactly one stage must be named {TEST_STAGE} and it needs a count")
    metric_names: set[str] = set()
    for s in stages:
        for m in s.metrics:
            if m.name in metric_names:
                raise StackError(f"stack {name}: metric {m.name} appears more than once")
            metric_names.add(m.name)
    setup = raw.get("setup_cmd")
    if setup is not None:
        setup = _text(name, "setup_cmd", setup)
    regexes = {k: _regex(name, k, raw[k]) for k in ("test_paths", "neutral_paths", "forbidden_paths", *MARKER_KEYS) if k in raw}
    allow = raw.get("bash_allow", [])
    if (not isinstance(allow, list) or not all(isinstance(a, str) and re.fullmatch(r"Bash\(.+\)", a) for a in allow)):
        raise StackError(f"stack {name}: bash_allow must be a list of Bash(...) patterns")
    tools = raw.get("tools", [])
    if not isinstance(tools, list) or not all(isinstance(t, str) and TOOL_RE.fullmatch(t) for t in tools):
        raise StackError(f"stack {name}: tools must be a list of binary names")
    if len(guide_bytes) > MAX_GUIDE_BYTES:
        raise StackError(f"stack {name}: guide.md is larger than {MAX_GUIDE_BYTES // 1024} KB")
    box = _toolbox(name, raw["toolbox"], digest_of) if "toolbox" in raw else None
    env = _env(name, raw["env"]) if "env" in raw else ()
    run = _run(name, raw["run"]) if "run" in raw else None
    mutation = _mutation(name, raw["mutation"]) if "mutation" in raw else None
    offered, offered_guides = _services(name, raw["services"], service_guides or {}) if "services" in raw else ((), ())
    if not offered and service_guides:
        raise StackError(f"stack {name}: it has service guides but stack.toml lists no services")
    files = files_of()
    outputs = _outputs(name, raw.get("setup_outputs", []), [f.path for f in files])
    ignore = _gitignore(name, raw.get("gitignore", []))
    return Stack(name=name, stages=stages, setup_cmd=setup, bash_allow=tuple(allow), tools=tuple(tools),
                 guide=guide_bytes.decode("utf-8", errors="replace"), files=files, setup_outputs=outputs, gitignore=ignore, toolbox=box,
                 env=env, run=run, mutation=mutation, services=offered, service_guides=offered_guides, **regexes)


MAX_GITIGNORE = 40   # lines


def _gitignore(stack: str, raw: object) -> tuple[str, ...]:
    """`gitignore`, validated: a list of plain ignore lines (no comment, no negation, no line break)."""
    if (not isinstance(raw, list) or len(raw) > MAX_GITIGNORE
            or not all(isinstance(x, str) and x.strip() == x and x and not x.startswith(("#", "!")) and not {"\n", "\r", "\0"} & set(x) and len(x) <= 100 for x in raw)):
        raise StackError(f"stack {stack}: gitignore must be a list of at most {MAX_GITIGNORE} ignore lines (no comment, no negation)")
    return tuple(raw)


def _outputs(stack: str, raw: object, file_paths: list[str]) -> tuple[str, ...]:
    """`setup_outputs`, validated: a list of directory prefixes, each relative to the build root, made of plain components and
    ending in `/`, none of them covering a file of the stack (a pinned file the setup could then replace unseen)."""
    bad = f"stack {stack}: setup_outputs must be a list of directory prefixes relative to the build root, such as \".venv/\""
    if not isinstance(raw, list):
        raise StackError(bad)
    for entry in raw:
        if (not isinstance(entry, str) or not entry.endswith("/") or entry.startswith("/") or "\0" in entry
                or {"", ".", ".."} & set(entry[:-1].split("/"))):
            raise StackError(f"{bad} (not one: {str(entry)[:60]!r})")
        if covered := next((p for p in file_paths if p.startswith(entry)), None):
            raise StackError(f"stack {stack}: setup_outputs entry {entry!r} covers the stack's own file {covered}: "
                             "the setup could replace a pinned file without being seen")
    return tuple(raw)


def snapshot(stack: Stack) -> dict:
    """The definition of `stack` as plain data a run keeps in its state (`state["stack_def"]`): what stack.toml holds (a key
    the stack leaves out is left out), its guide, and each file with its mode and its bytes (base64: a stack's files are small
    configuration files, `MAX_FILE_BYTES` each and `MAX_TOTAL_BYTES` together). A run is placed, judged and reported by this
    alone, so nothing in the factory's repository can change it. `from_snapshot` is the way back."""
    raw: dict = {"name": stack.name}
    for key in ("setup_cmd", "test_paths", "neutral_paths", "forbidden_paths", *MARKER_KEYS):   # a key a stack leaves out stays out: an older snapshot loads
        if getattr(stack, key) is not None:
            raw[key] = getattr(stack, key)
    if stack.setup_outputs:
        raw["setup_outputs"] = list(stack.setup_outputs)
    if stack.gitignore:
        raw["gitignore"] = list(stack.gitignore)
    if stack.bash_allow:
        raw["bash_allow"] = list(stack.bash_allow)
    if stack.tools:
        raw["tools"] = list(stack.tools)
    if stack.toolbox:
        raw["toolbox"] = stack.toolbox.table
    if stack.env:   # a key a stack leaves out stays out: a snapshot from before these tables loads without them
        raw["env"] = dict(stack.env)
    if stack.run:
        raw["run"] = {**({"prepare": stack.run.prepare} if stack.run.prepare else {}), **({"example": stack.run.example} if stack.run.example else {}),
                      **({"refuse": [{"pattern": r.pattern, "message": r.message} for r in stack.run.refuse]} if stack.run.refuse else {})}
    if stack.mutation:
        m = stack.mutation
        raw["mutation"] = {"paths": m.paths, "language": m.language, "cmd": m.cmd, "max": m.max, "min": m.min,
                           **({"invalid": m.invalid} if m.invalid else {}), **({"budget_s": m.budget_s} if m.budget_s else {}),
                           **({"cache_env": m.cache_env} if m.cache_env else {}), **({"least": m.least} if m.least != MUTATION_LEAST else {}),
                           **({"tool": m.tool.cmd, "tool_pattern": m.tool.pattern, "tool_timeout_s": m.tool.timeout_s,
                               **({"tool_survivor": m.tool.survivor} if m.tool.survivor else {})} if m.tool else {})}
    raw["stage"] = [{"name": s.name, "cmd": s.cmd,
                     **({"count": {"pattern": s.count.pattern, "mode": s.count.mode}} if s.count else {}),
                     **({"metrics": [{"name": m.name, "pattern": m.pattern, "unit": m.unit,
                                      **({"min": m.min} if m.min is not None else {})} for m in s.metrics]} if s.metrics else {}),
                     **({"refuse": [{"pattern": r.pattern, "message": r.message} for r in s.refuse]} if s.refuse else {}),
                     **({"ids": {"pattern": s.ids.pattern, **({"failed": s.ids.failed} if s.ids.failed else {}),
                                 **({"backward": s.ids.backward} if s.ids.backward else {})}} if s.ids else {})}
                    for s in stack.stages]
    snap = {"format": SNAPSHOT_FORMAT, "toml": raw, "guide": stack.guide,
            "files": [[f.path, f.executable, base64.b64encode(f.data).decode("ascii")] for f in stack.files]}
    if stack.toolbox:   # a state from before the toolbox has neither the table nor this key, and still loads
        snap["toolbox_digest"] = stack.toolbox.digest
    if stack.services:   # likewise: a stack that offers no service has the snapshot it always had
        raw["services"] = list(stack.services)
        snap["service_guides"] = dict(stack.service_guides)
    return snap


def from_snapshot(snap: object, name: str) -> Stack:
    """The Stack of a run's `snapshot`, through the validation `load` applies to a directory (and the same limits on its files);
    StackError when the snapshot is damaged or is not the stack `name`."""
    bad = f"stack {name}: the kept definition is not usable"
    base = {"format", "toml", "guide", "files"}
    if (not isinstance(snap, dict) or snap.get("format") != SNAPSHOT_FORMAT or not base <= set(snap) <= {*base, "toolbox_digest", "service_guides"}
            or not isinstance(snap["toml"], dict) or not isinstance(snap["guide"], str) or not isinstance(snap["files"], list)):
        raise StackError(bad + " (it is not a stack definition of this version)")
    guides = snap.get("service_guides", {})
    offered = snap["toml"].get("services", [])
    if (not isinstance(guides, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in guides.items())
            or (isinstance(offered, list) and all(isinstance(x, str) for x in offered) and set(guides) != set(offered))):
        raise StackError(bad + " (the service guides and the services the stack offers must come together)")
    digest = snap.get("toolbox_digest")
    if ("toolbox" in snap["toml"]) != ("toolbox_digest" in snap) or (
            digest is not None and not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest))):
        raise StackError(bad + " (the toolbox and its digest must come together, the digest being 64 lower case hex digits)")

    def files() -> tuple[StackFile, ...]:
        found, entries = [], []
        for row in snap["files"]:
            if (not isinstance(row, list) or len(row) != 3 or not isinstance(row[0], str) or not isinstance(row[1], bool)
                    or not isinstance(row[2], str) or not row[0] or row[0].startswith("/")
                    or {"", ".", "..", ".git"} & set(row[0].split("/"))):
                raise StackError(bad + " (a file entry is not a path, a mode and bytes)")
            if row[0] == ".factory/contract.json":
                raise StackError(f"stack {name}: files/{row[0]} is the contract: the agent writes it")
            if len(found) >= MAX_FILES:
                raise StackError(f"stack {name}: more than {MAX_FILES} files")
            if len(row[2]) > MAX_FILE_BYTES * 4 // 3 + 8:   # before it is decoded
                raise StackError(f"stack {name}: files/{row[0]} is too large (the limit is {MAX_FILE_BYTES})")
            try:
                data = base64.b64decode(row[2].encode("ascii"), validate=True)
            except (binascii.Error, UnicodeEncodeError):
                raise StackError(bad + f" (the bytes of {row[0][:60]} are not base64)") from None
            if len(data) > MAX_FILE_BYTES or sum(len(f.data) for f in found) + len(data) > MAX_TOTAL_BYTES:
                raise StackError(f"stack {name}: its files are larger than the limits ({MAX_FILE_BYTES} bytes each, "
                                 f"{MAX_TOTAL_BYTES} together)")
            entries.append(treecheck.Entry(row[0].encode(), treecheck.EXEC if row[1] else treecheck.REG, len(data), None))
            found.append(StackFile(row[0], data, row[1]))
        if len({f.path for f in found}) != len(found):
            raise StackError(bad + " (a file is listed twice)")
        if problems := treecheck.problems(entries):
            raise StackError(f"stack {name}: its files cannot be committed by a build: {'; '.join(problems)}")
        return tuple(sorted(found, key=lambda f: f.path))
    try:
        return _build(name, snap["toml"], snap["guide"].encode("utf-8", "replace"), files, lambda table, names: digest,
                      {k: v.encode("utf-8", "replace") for k, v in guides.items()})
    except StackError:
        raise
    except (TypeError, ValueError, AttributeError, RecursionError) as e:   # a damaged value that no rule names
        raise StackError(bad + f" ({type(e).__name__})") from None


def floor_of(metric: Metric, mins: Mapping[str, float] | None) -> float | None:
    """The minimum in force for `metric`: `[quality.min]` of the configuration where it names it, else the stack's own."""
    return (mins or {}).get(metric.name, metric.min)


def metric_line(metric: Metric, value: float | None, mins: Mapping[str, float] | None = None) -> str:
    """`coverage: 91.5% (minimum 80%)`: the value, when there is one, and the minimum in force, when there is one."""
    floor = floor_of(metric, mins)
    shown = "" if value is None else f": {value:g}{metric.unit}"
    return f"{metric.name}{shown}" + (f" (minimum {floor:g}{metric.unit})" if floor is not None else "")


def prompt_block(stack: Stack, node: str, mins: Mapping[str, float] | None = None, red_check: bool = False, mutation: bool = False,
                 services: Iterable[str] = (), frozen: bool = False) -> str:
    """The text `$stack_guide` becomes in the prompt of `node` ("scaffold" or "implement") for a build that has `stack`: how
    the gate judges it, the pinned files, the markers, and the stack's own guide. It starts with a blank line and does not
    end with one, so that a prompt whose placeholder renders empty is exactly what it was without the placeholder.
    A planning node (`GUIDE_NODES`: "prd", "issues") gets it appended at the end of its prompt, so that its PRD and its issues
    name the stack's directories: the section is said to be above, not below, the prompt's steps, the prd node (which runs
    before the scaffold step) is told the pinned files will be put in the workspace, and the bullets for the sessions that
    run commands (contract, test-first check, commands) are left out. `services`: the services this run has (`state["services"]`): the
    scaffold's contract example names them and the stack's `guide-<service>.md` follows the guide; without any the text is what it was."""
    planning = node in GUIDE_NODES
    services = [s for s in services if s in stack.services]   # the services this run has, each of which the stack offers (`state["services"]`)
    stages = [f"  {i}. `{s.name}`: `{s.cmd}`" + (" (the test count is read from its output)" if s.name == TEST_STAGE else "")
              for i, s in enumerate(stack.stages, 1)]
    out = [f"\n\n## This build uses the factory's `{stack.name}` stack", "",
           "The factory, not you, decides how this build is checked. Where this section and the steps "
           + ("above" if planning else "below") + " disagree, this section wins.", ""]
    if node == "scaffold":
        contract = {"stack": stack.name, **({"services": list(services)} if services else {}), "test_cmd": stack.test_stage.cmd,
                    **({"setup_cmd": stack.setup_cmd} if stack.setup_cmd else {}),
                    "run_cmd": stack.run.example if stack.run and stack.run.example else "<how a user runs the app>", "install_cmd": "<README text: how a fresh clone installs, or empty; never run>"}
        out += ["- Contract. `.factory/contract.json` is exactly this, with your own `run_cmd` and `install_cmd`. Do not chain "
                "linters or type checkers into `test_cmd` (the stages below are those checks) and do not add `test_count_regex`: "
                "the gate is red for either.", "", "  ```json", *("  " + l for l in json.dumps(contract, indent=2).splitlines()),
                "  ```"]
    if node == "scaffold" and stack.run and stack.run.refuse:
        out += ["- Run command. The hidden scenarios run `run_cmd` and compare the program's own exit status with the one they expect. "
                "A `run_cmd` that hides that status is a red gate: " + " ".join(f"{r.message}" for r in stack.run.refuse)]
    if stack.env and not planning:
        out += ["- Environment. The factory sets " + ", ".join(f"`{k}={v}`" for k, v in stack.env) + " for the stage commands, the test-first "
                "check, the scenarios and your own commands: type the commands bare (`go vet ./...`), with no `export` and no `env` in front."]
    if node in ("scaffold", "implement"):
        out += ["- Git. Your working directory is the build's checkout: read its history with the plain `git log`, `git status`, `git diff` "
                "and `git show`. A command with `git -C <directory>` is denied (the directory is the one you are in), and so is any other git command."]
    if stack.files:
        out += ["- Pinned files. The factory " + ("will put" if node == "prd" else "has already put" if node == "scaffold" else "put")
                + " these files in the workspace" + (" at the scaffold step" if node == "prd" else "") + ": "
                + ", ".join(f"`{p}`" for p in stack.file_paths) + ". The gate compares each, byte for byte, with the "
                "factory's copy: do not edit, move, delete or git-ignore them (nor change their executable bit). A change "
                "is a red gate."]
    if stack.setup_cmd and stack.setup_outputs:
        out += ["- Setup. `setup_cmd` runs once, with network, in a copy of your committed tree. Afterwards the factory compares the "
                "copy with the tree: every committed file must be there byte for byte (same executable bit, same links), and the "
                "only new paths may be under " + ", ".join(f"`{o}`" for o in stack.setup_outputs) + ". A setup that rewrites, "
                "deletes or adds anything else (a build script that writes a configuration file or a source file) is a red gate."]
    elif stack.setup_cmd:
        out += ["- Setup. `setup_cmd` runs once, with network, in a copy of your committed tree. Afterwards the factory compares the "
                "copy with the tree: a setup that rewrites, deletes or adds any path is a red gate."]
    if stack.forbidden_paths:
        out += [f"- Forbidden paths. No file whose path matches `{stack.forbidden_paths}` may be in the tree (the stack's own files "
                "excepted): tools find such files by themselves, and they would override the factory's configuration. A match is a red gate."]
    out += ["- Stages. The gate runs these in this order, each in a clean checkout of the staged tree (after `setup_cmd`, "
            "offline); do not rely on what one stage writes being there for the next, and the first that fails ends the gate:", *stages]
    if stack.metrics:
        out += ["- Metrics. " + "; ".join(f"`{metric_line(m, None, mins)}` printed by stage `{s.name}`" for s, m in stack.metrics)
                + ". A metric below its minimum, or one the stage does not print, is a red gate."]
    if refusals := [(st, r) for st in stack.stages for r in st.refuse]:
        out += ["- Refused output. A stage that exits 0 is still a red gate when its output holds a line the stack refuses: "
                + "; ".join(f"`{st.name}`: {r.message}" for st, r in refusals) + "."]
    out += ["- Markers. A skip or xfail marker, or an inline comment that silences a check"
            + (f" (matched by `{stack.suppress_markers}`)" if stack.suppress_markers else "")
            + ", added to a source file is a red gate: fix what the check reports instead."]
    if stack.test_markers:
        where = f"the paths matching `{stack.test_paths}`" if stack.test_paths else "a test file (under `tests/`, named `test_*` or `*_test.*`)"
        out += [f"- Markers in test files. In {where} the gate also refuses an added line that `{stack.test_markers}` matches (the "
                "ways a test file changes what the runner reports: hooks, an exit, a plugin, a deselection), reported as a skip marker. "
                "The same words in a source file are not looked for here."]
    if red_check and node == "implement":
        where = (f"the paths matching `{stack.test_paths}`" if stack.test_paths
                 else "files under a `tests/` directory, named `test_*` or `*_test.*`, or `*.test.*` and `*.spec.*`")
        out += ["- Test-first check. Before an attempt at an issue is committed, the factory runs the `test` stage on the previous "
                f"commit plus only the test files you added or changed ({where})"
                ": it must fail there, so each new test has to fail before the code that makes it pass exists, and an attempt that "
                "changes code but adds or changes no test is refused. An issue with `kind: refactor` or `kind: chore` in its "
                "frontmatter is exempt, and so is an attempt that only adds tests or only changes documentation. So when an earlier "
                "issue already built the behaviour a criterion asks for, write the tests that prove it and change no code: those "
                "tests pass at once, and an attempt that changes tests only is accepted; tests that pass together with a code change "
                "are refused."]
    if frozen and stack.ids is not None and node == "implement":
        out += ["- Frozen tests. The tests earlier issues committed are part of the specification. After an attempt is green the factory compares "
                "the test ids the `test` stage printed with the ones it recorded: every earlier test must still run and pass, under its own "
                "name (moving it to another file is fine; renaming, splitting or merging it is removing it) and with at least as many cases (the instances of a parametrised "
                "test, the direct subtests of a Go test). You may add tests, add cases and make an old test stricter. Only an issue that lists "
                "the earlier issue in `revises:` (at the top of this issue's file, written by the planner) may change or remove that issue's "
                "tests; when this issue needs a change it does not allow, report a spec conflict (the `conflict` field) and do not touch the test. "
                "The factory also puts back the whole test side of the last commit (the tests and the code they use: fakes, fixtures, `conftest.py`, "
                "helpers, test data, contract packages) and runs the earlier tests against your code: an old assertion that your code now fails is "
                "refused even when you changed the test, or the support code it uses, to agree with it. Keep the earlier tests and their support code "
                "as they are and add beside them. A change that stops an earlier test from running on your code (renaming what it imports, moving "
                "its helper) is not refused for that alone, but it is shown to the reviewer as unverified, who must judge it, and the build accepts "
                "only a few."]
    if mutation and stack.mutation and node == "implement":
        m = stack.mutation
        floor = mins.get("mutation", m.min) if mins else m.min
        out += [f"- Mutation check. When every stage is green the factory changes your code under `{m.paths}` one token at a time (a comparison, "
                "a `+` or `-`, a `*` or `/`, `and`/`or` or `&&`/`||`, a true/false literal, an integer literal) and runs the tests on each change, "
                f"at most {m.max} changes per gate run. A change that no test notices is a survivor; fewer than {floor:g}% noticed is a red gate "
                "that lists the survivors (`path:line`, what changed). Answer with a test that fails when that behaviour changes (assert what the "
                "code returns or stores, not that it ran), or remove code nothing depends on. A test that compares the source text with a "
                "stored copy is refused by the review."]
    if stack.bash_allow and not planning:
        out += ["- Commands you may run besides the usual ones: " + ", ".join(f"`{a}`" for a in stack.bash_allow) + "."]
    if stack.guide.strip():
        out += ["", stack.guide.strip()]
    for service in services:   # only a run that has the service is given its section (each stack's own text: `guide-<service>.md`)
        if stack.service_guide(service).strip():
            out += ["", stack.service_guide(service).strip()]
    return "\n".join(out)


BLOCK_NODES = ("decide", "prd", "plan_review", "issues", "implement", "review")   # `prompts/stack/<node>.md`: the nodes that have a block
GUIDE_NODES = ("prd", "issues")   # the planning nodes that are also given the stack's guide (the others get it through `$stack_guide`, or not at all)
MAX_BLOCK_BYTES = 16 * 1024


def block(prompts: Path, node: str) -> str:
    """The text appended to the prompt of `node` in a build that has a stack: `<prompts>/stack/<node>.md`, opened by that name
    and never found by a pattern, in the prompts directory the node's own prompt comes from (a bench variant's, when it names
    one, which must then hold every block: see `variants`). "" for a node that has no block (scaffold, holdout, ship ...): no
    file is looked at. StackError for a node that has one and whose file is missing, unreadable or too large."""
    if node not in BLOCK_NODES:
        return ""
    path = prompts / "stack" / f"{node}.md"
    try:
        data = path.read_bytes()
    except OSError:
        raise StackError(f"the prompt block stack/{node}.md is missing from {prompts} (or cannot be read): a build with a stack "
                         "needs it, and the factory's own blocks are not used in its place") from None
    if len(data) > MAX_BLOCK_BYTES:
        raise StackError(f"the prompt block stack/{node}.md is too large ({len(data)} bytes; the limit is {MAX_BLOCK_BYTES})")
    return data.decode("utf-8", errors="replace")


SERVICE_BLOCK_NODES = ("prd", "plan_review", "review", "holdout")   # `prompts/services/<service>/<node>.md`: a line each, for a run that has the service


def service_block(prompts: Path, node: str, service: str) -> str:
    """The text a run that has `service` adds to the prompt of `node` (`prompts/services/<service>/<node>.md`; it starts with a blank line
    and does not end with one, so that the prompt of a run without the service is exactly what it was). "" for a node that has none. A file
    that is missing, unreadable or too large is a StackError: a run that has a service is never given a prompt that does not know it, and
    a bench variant's prompts directory is not completed from the factory's own."""
    if node not in SERVICE_BLOCK_NODES:
        return ""
    path = prompts / "services" / service / f"{node}.md"
    try:
        data = path.read_bytes()
    except OSError:
        raise StackError(f"the prompt block services/{service}/{node}.md is missing from {prompts} (or cannot be read): a build that has the "
                         f"service {service} needs it") from None
    if len(data) > MAX_BLOCK_BYTES:
        raise StackError(f"the prompt block services/{service}/{node}.md is too large ({len(data)} bytes; the limit is {MAX_BLOCK_BYTES})")
    return data.decode("utf-8", errors="replace").rstrip("\n")


def appendix(guide: str, text: str) -> str:
    """What follows the rendered prompt (without its trailing newlines) of a node that has a stack: the guide (`prompt_block`,
    which starts with a blank line and ends without a newline), a blank line and the block `text` (which starts with one)."""
    return guide + "\n" + text if text else guide


ISSUE_KINDS = ("feature", "fix", "refactor", "chore")   # `kind:` in an issue's frontmatter; `feature` when it has none
KIND_EXEMPT = ("refactor", "chore")                      # the kinds whose tests are not checked to be red first


def kind_text() -> str:
    """What `$stack_kinds` becomes in the issues prompt of a build that has a stack and the red check on. It starts with a blank
    line and does not end with one, so that the prompt with the placeholder empty is exactly what it was without it."""
    return ("\n\nEvery issue also says what kind of work it is, in its frontmatter: `kind: feature` (the default when the line is "
            "left out), `kind: fix`, `kind: refactor` or `kind: chore`. The factory checks that the tests an issue adds were red "
            "before its code existed, and `kind` says which issues that applies to. `feature` and `fix` change what the program "
            "does: the issue needs a test that fails first. `refactor` changes the structure of code while behavior and tests stay "
            "as they are, so it adds no test. `chore` is build, configuration or documentation work with nothing to test. Any "
            "other value fails this step and you are asked again; choose `refactor` or `chore` only when no behavior changes, "
            "never to avoid writing a test: an issue that lists `covers:` (it delivers acceptance criteria) must be a `feature` "
            "or a `fix`, and one that says `refactor` or `chore` beside `covers:` fails this step too.")


def revises_text() -> str:
    """What `$stack_kinds` of the issues prompt also says in a build whose earlier tests are frozen (`[quality] frozen_tests`): what `revises` is for.
    It starts with a blank line and does not end with one, so that the prompt of a build without it is exactly what it was."""
    return ("\n\nThe factory freezes every test an issue commits: a later issue may add tests and cases but may not delete, rename, shrink or fail "
            "one of them, unless its own frontmatter allows it with `revises: [001, scaffold]` (one line, at most 10 entries): the earlier issues "
            "(by number, each lower than this issue's own) and `scaffold` whose tests this issue may change or retire. Write `revises` only when "
            "this issue changes behaviour that an earlier issue's tests pin: a rule the PRD changes between two stories, a function whose result a "
            "later story redefines. When an issue completes or replaces something an earlier issue leaves as a stub or a placeholder (a command that is "
            "rejected or reports that it is not yet available, a function that returns a constant), it lists that earlier issue under `revises`, "
            "because that issue's tests pin the stub. Leave it out otherwise, which is the usual case: the session that builds the issue cannot add it, and an issue "
            "that needs a change to an earlier test it does not allow can only report a spec conflict.")


def frozen_review_text() -> str:
    """What the review prompt of a build whose earlier tests are frozen says besides the stack's block: what the lines it is shown mean and what a
    finding's `revises` does. It starts with a blank line and does not end with one."""
    return ("\n\n## Frozen tests in this build\n\n"
            "The orchestrator freezes the id and the number of cases of every test that passed in an earlier commit: an issue may not delete, "
            "rename, shrink or fail one of them unless a planner listed the issue that committed it in `revises:`. The lines you are shown with "
            "\"Existing test files edited\" above say what the freezing saw: `retired` (a test the issue was allowed to remove, with the issue it "
            "came from and what the issue's `revises` said) and `moved` (a test that came back under another id with the same name). A section "
            "of the brief lists the attempts whose earlier tests could not all be run again on their code, and the earlier test files an attempt "
            "modified: judge each case of the first with a `frozen_verdicts` entry. A retirement or a move is not a "
            "finding; a test whose assertion was weakened, or retired without a reason the issue's text gives, is `major`. A finding may list "
            "`revises`, the numbers of done issues (or `scaffold`) whose tests the issue made from it may change, and `tests`, the test ids or "
            "files it means to change: set both only when a test of that issue asserts the very behaviour the finding calls wrong. Only the issues "
            "that froze a test in one of the files you name are granted; without `tests` the issue made from a finding may change no earlier test.")


def decide_text(allowed: list[str], fixed: str | None, required: bool) -> str:
    """What `$stack_choice` becomes in the decide prompt: "" when no stack is allowed (the prompt is then what it always was)."""
    if not allowed:
        return ""
    names = ", ".join(f"`{n}`" for n in allowed)
    if fixed:
        return (f"\n   The stack of this build is fixed: `{fixed}` (the operator chose it; the factory's quality gates are set for "
                f"it). Plan for it, and write the line `Stack: {fixed}` on a line of its own in `docs/decisions.md`.")
    return (f"\n   The factory has quality gates for these stacks: {names}. Choose one of them, and write its name on a line of "
            "its own in `docs/decisions.md` exactly as `Stack: <name>` (the name alone, nothing after it). "
            + ("A decisions file without that line is rejected and this step runs again."
               if required else "If none of them fits this idea, leave the line out: the build then has only its own tests."))


SERVICE_LINE = re.compile(r"^Services:[ \t]*([a-z][a-z0-9_-]*(?:[ \t]*,[ \t]*[a-z][a-z0-9_-]*)*)[ \t]*\r?$", re.MULTILINE)


def services_line(text: str) -> list[str] | None:
    """The services the first `Services: <name>[, <name>]` line of docs/decisions.md names (each once, in order), None when it has none."""
    m = SERVICE_LINE.search(text)
    if m is None:
        return None
    return list(dict.fromkeys(n.strip() for n in m.group(1).split(",")))


def service_choice_text(offers: Mapping[str, Iterable[str]], fixed: Iterable[str] = ()) -> str:
    """What `$service_choice` becomes in the decide prompt: "" when no allowed stack offers a service the configuration has (the prompt is
    then what it always was). `offers`: {stack: the services of the configuration it offers}; `fixed`: the services `--service` chose."""
    fixed = list(fixed)
    if fixed:
        names = ", ".join(f"`{n}`" for n in fixed)
        return (f"\n   The service of this build is fixed: {names} (the operator chose it: the gates run the tests against a real instance, "
                f"in a container the factory starts). Plan for it as the production store and write the line `Services: {', '.join(fixed)}` "
                "on a line of its own in `docs/decisions.md`.")
    offers = {k: list(v) for k, v in offers.items() if v}
    if not offers:
        return ""
    shown = "; ".join(f"`{stack}`: {', '.join(f'`{n}`' for n in names)}" for stack, names in offers.items())
    return ("\n   The factory can run the gates against a real engine. If the production store of this idea is one of these, write its name on a "
            "line of its own in `docs/decisions.md` exactly as `Services: <name>` (the name alone), provided the stack you "
            f"chose offers it ({shown}). Leave the line out for SQLite, files or any other store: a build that names a service its stack does "
            "not offer is rejected and this step runs again.")
