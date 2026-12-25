"""The test gate: the orchestrator decides "green" itself — never the LLM.

Green means: the contract's test command exits 0, at least one test ran, the
number of passing tests did not drop below the last committed count, and no
new skip/xfail markers were added to dodge failures.

A build with a stack (`stacks.py`) has a staged gate instead of the one command. `nodes._gate` judges the tree before
anything runs, each step red with a fixed `stage` name in the gate's event: the tree is committable (`treecheck`), the
contract is the stack's (`contract`: `contract_stack_problem`, `stack_contract_problem`), the stack's pinned files are
what the run was pinned to and the tree holds no forbidden path (`stack_files`: `stack_file_problems`,
`forbidden_problem`), the setup ran in the export (`setup`) and left nothing but the tree and the stack's `setup_outputs`
(`setup_check`: `export.verify_setup`), and the skip and suppression markers added since the baseline are the stack's to
allow (`marker_problem`, on the lines `gitops.added_between` reports). Then `run_stack_gate` runs each stage in a view of
the export that throws its writes away, reads each stage's count (`count_with`: `sum`, `lines`, or `one`, which must be
printed exactly once) and each metric (printed exactly once) from its output, and judges the result against the last
committed count and the metric minimums (`stacks.floor_of`). Everything that decides is a pure function of the data it is
given; `nodes.py` only fetches the data (git, state) and records the outcome.
"""
from __future__ import annotations

import ast
import base64
import binascii
import collections
import contextlib
import dataclasses
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, NamedTuple, Sequence

from . import gitops, kotlin_mutation, mutate, pbt, procio, safefs, services, stacks, treecheck
from . import sandbox as sb
from .sandbox import Policy, wrap

CONTRACT = Path(".factory/contract.json")

# Maven Surefire and Failsafe: the total of a module (the line of a class goes on with a time). What failed or was skipped (groups 2 to 4) is taken off.
SUREFIRE = (r"^(?:[\d:.,TZ+ -]*\[\w+\] +)?Tests run: (\d+), Failures: (\d+), Errors: (\d+)(?:, Skipped: (\d+))?(?:, Flakes: \d+)?\s*$")

# unittest's total holds single skipped tests, and its `skipped=` also classes and subtests that are not in the total: the two cannot be subtracted.
UNITTEST = r"^Ran (\d+) tests?"
_UNITTEST_END = re.compile(r"^(?:OK|FAILED)(?: \((.*)\))?\r?$", re.MULTILINE)
_UNITTEST_NOT_RUN = re.compile(r"\b(?:skipped|expected failures)=(\d+)")

# Most specific first; the first pattern that matches wins and its matches are summed.
COUNT_PATTERNS = [
    r"Tests\s+(\d+) passed",              # vitest
    r"Tests:.*?(\d+) passed",             # jest
    r"test result: ok\. (\d+) passed",    # cargo
    SUREFIRE,                             # Maven: the totals of the modules
    r"(\d+) tests? completed, 0 failed(?!,\s*[1-9]\d*\s+skipped)",  # Gradle JUnit summary
    r"(?:^#|ℹ) pass (\d+)",               # node --test (tap / spec reporter)
    UNITTEST,                             # python unittest
    # pytest and friends: a summary line ("2 passed in 0.01s", "=== 1 failed, 3 passed ==="). Anchored to the start of
    # the line so that a linter's "All 7 checks passed" or "3 files passed" in the chain before the tests is not a count.
    r"^(?:=+ )?(?:\d+ \w+, )*(\d+) passed",
]

SKIP_MARKERS = re.compile(
    r"@pytest\.mark\.(skip|xfail)|pytest\.(?:skip|xfail|importorskip)\b|@unittest\.(skip|expectedFailure)|unittest\.skip"
    r"|\b(it|test|describe)\.(skip|todo)\(|\bx(it|describe|test)\(|\{\s*skip\s*:\s*true"
    r"|\bt\.(?:skip|Skip|Skipf|SkipNow)\(|@(?:[\w.]*\.)?(?:Disabled|Ignore)\b"
)


# Skips that are not refused (they never were) but that a change run without a stack shows the review: forms that many honest tests use.
SOFT_SKIPS = re.compile(r"\bskipTest\(|\bSkipTest\b|\bpytest\.mark\.(?:skip|xfail)|@skip(?:If|Unless)?\b|\b(?:it|test|describe)\.(?:only|skipIf|runIf)\("
                        r"|\bassum(?:e|ing)(?:True|False|That|Not\w*)\(|@(?:Enabled|Disabled)(?:If|On|For)\w*")
SOFT = "the gate does not judge this form"
SHOWN_SKIPS = re.compile(f"{SKIP_MARKERS.pattern}|{SOFT_SKIPS.pattern}")


class StageRun(NamedTuple):
    name: str
    ok: bool
    seconds: float
    cached: bool = False   # a verdict that was kept, not run again (the mutation check's): its seconds are the first run's, spent earlier


@dataclass
class GateResult:
    ok: bool
    count: int
    reason: str
    output_tail: str
    tree: str = ""         # the tree this result is the outcome of (set by `nodes.gate`)
    contract_sha: str = "" # SHA-256 of that tree's contract blob, when it had one
    unstageable: bool = False   # the workspace could not be staged at all, so there is no tree (`nodes.gate`)
    stage: str = ""        # a stack's gate: the stage that decided a red result ("" when green, or red before any stage)
    stages: list[StageRun] = field(default_factory=list)       # a stack's gate: every stage that ran, in order
    metrics: dict[str, float] = field(default_factory=dict)    # a stack's gate: the value of each metric that was read
    mutation: "MutationResult | None" = None                    # a stack's gate that ran the mutation check: what it found
    skipped: int = 0       # `run_gate`: the tests the output says were not run (`skips_of`)
    service_resets: int = 0        # a gate that had a service: how many resets it ran (the first, at the start, included)
    service_seconds: float = 0.0   # ... and what the service cost: its start and its resets
    test_ids: dict[str, int] | None = None   # a stack whose test stage has `ids`: the tests that passed, by id, with their number of cases
    failed_ids: tuple[str, ...] = ()         # ... and the ids that failed (a green gate has none)
    ids_problem: str = ""                    # ... why the stage's id line could not be read ("" when it could: `parse_ids`); `nodes.frozen_checked` judges it
    frozen: "FrozenCheck | None" = None      # what `nodes.frozen_checked` found (the check of the frozen tests), kept for `commit_green`
    setup_retried: bool = False              # a stack's gate whose setup command failed once and was run again (`export.prepared_retrying`)
    setup_first_s: float = 0.0               # ... and the seconds the first attempt took
    tests_failed: bool = False               # red because the tests ran, were counted and the command exited non-zero (and for no other reason): readers use this, never the words of `reason`
    command_failed: bool = False             # the test command itself exited non-zero, whether or not a count could be read (`tests_failed` says it was)
    output: str = field(default="", repr=False)   # a red test command's whole output, for a reader that looks for one text in it (`output_tail` is what is shown)
    setup_failed: bool = False               # the setup command failed (once or, for a stack, twice): the one fact every reader of "the setup was lost" uses, never the reason's text
    timed_out: int = 0                       # seconds after which a command of the gate was stopped (0: none was); such a run says nothing of the tests

    def summary(self) -> str:
        head = "GREEN" if self.ok else "RED"
        return f"{head} ({self.count} passing tests) — {self.reason}\n\n{self.output_tail}"


MAX_CONTRACT_BYTES = 1024 * 1024

# The keys the factory (or a prompt that tells an agent to use the contract) reads. `install_cmd` is only text for the
# shipped README: it is never run. Any other key is refused, so a misspelt `setup_cmd` cannot be silently ignored.
CONTRACT_KEYS = ("test_cmd", "run_cmd", "install_cmd", "setup_cmd", "test_count_regex")
ALLOWED_KEYS = (*CONTRACT_KEYS, "stack")   # `stack` names a stack of `[quality] stacks` (see `stack_contract_problem`)
SERVICES_KEY = "services"   # allowed with a stack, and when `[services]` is configured (`contract_services_problem`)
_SETUP_LIKE = re.compile(r"install|setup|build|prepare|bootstrap|deps|depend|init|venv", re.I)


def contract_of(ws: Path, tree: str, stacks_allowed: bool = True, services_allowed: bool | None = None) -> tuple[dict, str]:
    """The contract of `tree` and the SHA-256 of its blob (the raw bytes), read from git's object store: nothing in
    the working tree is looked at. ValueError when it is missing, not a plain blob, too large or invalid. `stacks_allowed`
    (`[quality] stacks` is not empty): without it `stack` is not a key, and a contract that has one gets the message every
    other key the factory does not read gets, which is the one a contract had before stacks existed. `services_allowed` (`[services]` is
    configured, and so is a stack): the same for the key `services`; None, which a caller that does not know passes, follows `stacks_allowed`."""
    allowed_keys = ALLOWED_KEYS if stacks_allowed else CONTRACT_KEYS
    if stacks_allowed and (stacks_allowed if services_allowed is None else services_allowed):
        allowed_keys = (*allowed_keys, SERVICES_KEY)
    spec = f"{tree}:{CONTRACT}"
    kind = gitops.git(ws, "cat-file", "-t", spec, check=False)
    if kind != "blob":
        raise ValueError(f"{CONTRACT} is missing" if not kind else f"{CONTRACT} is not a regular file")
    if int(gitops.git(ws, "cat-file", "-s", spec)) > MAX_CONTRACT_BYTES:
        raise ValueError(f"{CONTRACT} is larger than {MAX_CONTRACT_BYTES // 1024} KB")
    raw = gitops.git(ws, "cat-file", "blob", spec, strip=False, raw=True)
    try:
        c = json.loads(raw.decode("utf-8", errors="replace"))
    except (ValueError, RecursionError) as e:
        raise ValueError(f"{CONTRACT} is not valid JSON: {e if isinstance(e, ValueError) else 'nested too deeply'}") from None
    if not isinstance(c, dict) or not isinstance(c.get("test_cmd"), str) or not c["test_cmd"].strip():
        raise ValueError(f"{CONTRACT} needs a non-empty string 'test_cmd'")
    if unknown := sorted(k for k in c if k not in allowed_keys):
        hint = (" (use setup_cmd: it is the only key that installs anything before the tests run)"
                if any(_SETUP_LIKE.search(k) for k in unknown) else "")
        raise ValueError(f"{CONTRACT} has keys the factory does not read: {', '.join(map(repr, unknown))}{hint}. "
                         f"The only keys allowed are {', '.join(allowed_keys)}")
    if "setup_cmd" in c and (not isinstance(c["setup_cmd"], str) or not c["setup_cmd"].strip()):
        raise ValueError(f"{CONTRACT}: 'setup_cmd', when present, must be a non-empty string")
    if "test_count_regex" in c:
        if not isinstance(c["test_count_regex"], str) or not c["test_count_regex"].strip():
            raise ValueError(f"{CONTRACT}: 'test_count_regex', when present, must be a non-empty regex string")
        try:
            re.compile(c["test_count_regex"], flags=re.MULTILINE)
        except re.error as e:
            raise ValueError(f"{CONTRACT}: 'test_count_regex' is not a valid regex: {e}") from None
    if "stack" in c and (not isinstance(c["stack"], str) or not stacks.NAME_RE.fullmatch(c["stack"])):
        raise ValueError(f"{CONTRACT}: 'stack', when present, must be the name of a stack (lower case letters, digits, - and _)")
    if SERVICES_KEY in c and (not isinstance(c[SERVICES_KEY], list) or not all(isinstance(n, str) and stacks.NAME_RE.fullmatch(n) for n in c[SERVICES_KEY])):
        raise ValueError(f"{CONTRACT}: 'services', when present, must be a list of service names (lower case letters, digits, - and _)")
    return c, hashlib.sha256(raw).hexdigest()


def stack_contract_problem(contract: dict, stack: stacks.Stack) -> str | None:
    """Why `contract`, which names `stack`, is not the contract of that stack (None when it is): `test_cmd` is exactly the
    command of the stack's test stage and `setup_cmd` exactly its `setup_cmd` (absent when the stack has none), there is
    no `test_count_regex` (the stack's count rule is used), and `run_cmd`, when there is one, matches none of the stack's `[run]` refusals
    (a run command that hides the program's own exit status). Every reason says what is expected. Pure: no file is read."""
    want = stack.test_stage.cmd
    if contract.get("test_cmd") != want:
        return f"stack {stack.name}: test_cmd must be exactly {want!r} (the command of the stack's test stage), not {contract.get('test_cmd')!r}"
    if contract.get("setup_cmd") != stack.setup_cmd:
        shown = f"exactly {stack.setup_cmd!r}" if stack.setup_cmd else "absent (the stack has none)"
        return f"stack {stack.name}: setup_cmd must be {shown}, not {contract.get('setup_cmd')!r}"
    if "test_count_regex" in contract:
        return f"stack {stack.name}: test_count_regex is not allowed with a stack (its count rule is used)"
    if stack.run and isinstance(run := contract.get("run_cmd"), str):
        for refusal in stack.run.refuse:
            if re.search(refusal.pattern, run, flags=re.MULTILINE):
                return f"stack {stack.name}: run_cmd {run[:120]!r} is refused: {refusal.message}"
    return None


def contract_services_problem(contract: dict, state_services: Sequence[str] | None, stack: "stacks.Stack | None", configured: bool = True) -> str:
    """Why `contract` does not say which services this build has ("" when it does). `state_services` is what the run chose
    (`state["services"]`: `Services:` in docs/decisions.md or `--service`), `stack` the stack the contract names (None: it applies none),
    `configured` whether `[services]` of the configuration has any (without any no contract may name one: `contract_of` has refused the key,
    and a build that has none is judged as it always was). The contract must name exactly the services the build has, each of which its
    stack offers; a contract without a stack may name none. Pure."""
    if not configured:
        return ""
    named = contract.get(SERVICES_KEY) or []
    have = list(state_services or [])
    if named and stack is None:
        return "services need a stack: this build has none"
    for name in named:
        if name not in stack.services:
            return f"stack {stack.name} does not offer service {name} (it offers: {', '.join(stack.services) or 'none'})"
    if named and not have:
        return f"the contract names services {json.dumps(named)} but this build has none: remove \"services\""
    if have and named != have:
        return (f"this build has the service {', '.join(have)} (docs/decisions.md says Services: {', '.join(have)}): "
                f"the contract must say \"services\": {json.dumps(have)}")
    return ""


def contract_stack_problem(named: object, have: object, allowed: Sequence[str], require_stack: bool) -> tuple[bool, str]:
    """(whether a stack applies, why the contract is refused) for a contract that names the stack `named` (None: it names none)
    in a run whose stack is `have` (None or "": it has none), when `allowed` is `[quality] stacks` and `require_stack` is
    `[quality] require_stack`. `(False, "")` is a build with no stack: the gate is what it always was. `(True, "")` is a
    contract that names the stack the run has: `stack_contract_problem` judges its commands next. Pure."""
    if named is None:
        if have:
            return False, f"this build's stack is {have!r}: the contract must say \"stack\": \"{have}\" (and the stack's commands)"
        if require_stack:
            return False, "[quality] require_stack is on: the contract must name a stack (\"stack\": \"<name>\")"
        return False, ""
    if named not in allowed:
        return False, stacks.not_allowed(str(named), allowed)
    if not have:
        return False, ("this build has no stack (none was chosen by --stack or by a `Stack:` line in docs/decisions.md): "
                       "remove \"stack\" from the contract")
    if have != named:
        return False, f"this build's stack is {have!r}, not {named!r}"
    return True, ""


def install_only(contract: dict) -> bool:
    """True when the contract has an `install_cmd` (which is never run) and no `setup_cmd`: whatever it installs was
    not installed in the checkout."""
    return bool(str(contract.get("install_cmd") or "").strip()) and not contract.get("setup_cmd")


def failure_signature(reason: str, output_tail: str, stage: str = "") -> str:
    """Stable id of a failure: the same red looks the same across runs that differ only in noise
    (addresses, temp paths, durations, timestamps). Counts and test names are kept. A red stage of a stack's gate is part
    of it (`stage`): a lint red and a test red that print the same are not the same failure."""
    def norm(t: str) -> str:
        t = re.sub(r"0x[0-9a-f]+", "H", t.lower())
        t = re.sub(r"/tmp/\S+", "P", t)
        t = re.sub(r"\d{4}-\d\d-\d\d[t ]\d\d:\d\d(:\d\d(\.\d+)?)?(z|[+-]\d\d:?\d\d)?", "T", t)
        t = re.sub(r"\b\d{1,2}:\d\d:\d\d(\.\d+)?\b", "T", t)
        t = re.sub(r"\b\d+(\.\d+)?\s*(seconds|sec|ms|s)\b", "D", t)
        return re.sub(r"\s+", " ", t).strip()
    tail = "\n".join(safefs.text(output_tail).splitlines()[-40:])
    head = f"stage:{safefs.text(stage)}\n" if stage else ""
    return hashlib.sha1((head + norm(safefs.text(reason)) + "\n" + norm(tail)).encode()).hexdigest()[:12]


# Runners that print no total, only a line for each passing test: tried last, so that nothing that has a count today is counted differently.
# `go test -v`: one `--- PASS: TestName (0.00s)` at the start of the line for each top-level test. The line of a subtest is indented
# (`    --- PASS: TestName/sub`), so a subtest is not counted, and nor is a package's `ok  pkg 0.1s` line.
LINE_PER_TEST = [r"^--- PASS: "]


def count_tests(output: str, custom: str | None) -> int | None:
    """The number of passing tests `output` says. The contract's `test_count_regex` is tried first, then COUNT_PATTERNS: the first pattern with a match wins.
    A pattern with a capture group counts the numbers it captures, added up (a group that captures what is not a number is an error, ValueError);
    one with none counts the numbers it matches, added up, when every match is a whole number (as it did before this rule), else one for each match (a runner that prints a line for each test and no total). Last come the built-in line-per-test patterns.
    An output that was cut (`cut_bytes`) is missing the lines of its middle, so what adds up or counts lines is not read from it: None (the caller
    says why: `cut_reason`), never a smaller count. A total the runner printed once, at the end (`read_ok`), is still read."""
    for pat in ([custom] if custom else []) + COUNT_PATTERNS + LINE_PER_TEST:
        rx = re.compile(pat, flags=re.MULTILINE)
        found = list(rx.finditer(output))
        if not found:
            continue
        if rx.groups == 0:
            texts = [m.group(0) for m in found]
            if all(re.fullmatch(r"[0-9]+", x) for x in texts):   # a contract written before the rule: `\d+(?= passed)` is summed, as it was
                return sum(int(x) for x in texts) if read_ok(output, pat, found, pat == custom) else None
            return len(found) if not cut_bytes(output) else None   # a line for each test: the lines that were cut are not counted
        if not read_ok(output, pat, found, pat == custom):
            return None
        if any(m.group(1) is None for m in found):   # the group did not take part (`(?:(\d+) passed|ok)` matched `ok`)
            raise ValueError(f"the count pattern {pat!r} matched without its capture group: {found[0].group(0)!r}")
        return sum(int(m.group(1)) - (sum(int(n or 0) for n in m.groups()[1:]) if pat is SUREFIRE else 0) for m in found)
    return None


def _unittest_not_run(output: str, found: list[re.Match]) -> list[int]:
    """For each `Ran N` of `found` (a chain prints several), the skipped and expected-failure tests of the outcome line that follows it."""
    ends = [m.start() for m in found[1:]] + [len(output)]
    lines = [_UNITTEST_END.search(output, m.end(), end) for m, end in zip(found, ends, strict=False)]   # (`ends` has one even for none found)
    return [sum(int(n) for n in _UNITTEST_NOT_RUN.findall(line.group(1) or "")) if line else 0 for line in lines]


# The tests a runner says it skipped (or expected to fail), in its own summary.
_SKIPPED = [
    (re.compile(r"^(?:=+ )?\d+ [a-z ]+(?:, \d+ [a-z ]+)* in [\d.]+s.*$", re.M), re.compile(r"(\d+) (?:subtests )?(?:skipped|xfailed)")),   # pytest
    (re.compile(r"^[ \t]*Tests:?[ \t]+\d.*$", re.M), re.compile(r"(\d+) (?:skipped|todo)")),                                    # vitest, jest
    (re.compile(r"^test result: .*$", re.M), re.compile(r"(\d+) ignored")),                                               # cargo
    (re.compile(r"\d+ tests? completed, .*$", re.M), re.compile(r"(\d+) skipped")),                                        # Gradle
    (re.compile(r"^(?:#|ℹ) (?:skipped|todo) \d+", re.M), re.compile(r"(\d+)")),                                            # node --test
]


def skips_of(output: str) -> int:
    """How many tests `output` says were not run (0 when it says nothing of it)."""
    ran = list(re.finditer(UNITTEST, output, flags=re.MULTILINE))
    total = sum(_unittest_not_run(output, ran)) + len(re.findall(r"^[ \t]*--- SKIP: ", output, flags=re.MULTILINE))
    total += sum(int(m.group(4) or 0) for m in re.finditer(SUREFIRE, output, flags=re.MULTILINE))
    return total + sum(int(n) for line, count in _SKIPPED for found in line.findall(output) for n in count.findall(found))


SANDBOX_PYCACHE = "/tmp/.factory-pycache"   # on the sandbox's private /tmp tmpfs: gone with the process


@contextlib.contextmanager
def bytecode_env(sandboxed: bool):
    """Environment entries that keep python from writing bytecode and from reading any next to the sources: the cache
    prefix is a private directory (the sandbox's /tmp tmpfs, or a fresh temporary directory deleted afterwards)."""
    if sandboxed:
        yield {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": SANDBOX_PYCACHE}
        return
    d = tempfile.mkdtemp(prefix="factory-pycache-")
    try:
        yield {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": d}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _hook(before: Callable[[], None] | None) -> dict:
    """`{"before": before}` for a call that has one and `{}` for one that has none: what a command that has no service is called with is
    what it always was."""
    return {} if before is None else {"before": before}


def run_cmd(cmd: str, ws: Path, timeout: int, sandbox: Policy | None = None, label: str = "test command",
            path_first: Path | None = None, env: Mapping[str, str] | None = None, before: Callable[[], None] | None = None) -> tuple[int, str]:
    """Run `cmd` through a shell in `ws`; (exit code, output). A timeout is exit code 124 and a last line that names
    what timed out (`label`: "test command", or "setup command"). `path_first`: a directory put first on PATH when there is
    no sandbox (a stack's toolbox `bin`; with a sandbox its policy carries it, `Policy.toolbox_bin`). `env`: the variables a stack's
    `env` sets, for a command that is run without a sandbox (with one the policy's `extra_env` carries them). `before`: called once, just
    before the command starts (a service's reset: `cli.Ctx.before`); what it raises (a service that is gone) ends the call. What the command
    left running (a background job) does not outlive it: its process group is killed when it exits, and output it writes later than
    `procio.EXIT_GRACE` after the command exited is not read."""
    with bytecode_env(sandbox is not None) as py:
        return _run_cmd(cmd, ws, timeout, sandbox, py, label, path_first, env, before)


def _run_cmd(cmd: str, ws: Path, timeout: int, sandbox: Policy | None, py: dict[str, str],
             label: str = "test command", path_first: Path | None = None, stack_env: Mapping[str, str] | None = None,
             before: Callable[[], None] | None = None) -> tuple[int, str]:
    env = {**os.environ, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0", **py}
    if path_first is not None and sandbox is None:
        env["PATH"] = ":".join([str(path_first), *(e for e in env.get("PATH", "").split(":") if e and e != str(path_first))])
    if stack_env and sandbox is None:
        env = {**sb.service_free(env, stack_env), **stack_env}
    if before is not None:
        before()
    argv = wrap(["sh", "-c", cmd], cwd=ws, policy=sandbox) if sandbox else None
    attempt = 0
    while True:   # a wrapper that could not start the command is tried again: the command never ran, so nothing changed (`sb.wrapper_failed`)
        attempt += 1
        popen = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)   # bytes: `Output` decodes, as text mode did
        if sandbox:
            proc = subprocess.Popen(argv, cwd=ws, env=sb.env(sandbox, env), preexec_fn=sb.preexec(), **popen)
        else:
            proc = subprocess.Popen(cmd, shell=True, cwd=ws, env=env, **popen)
        sink = Output()
        try:
            procio.pump(proc, [proc.stdout], [sink], None, timeout)
        except subprocess.TimeoutExpired:
            kill_and_drain(proc, sink)
            return _settled(before, 124, sink.text() + f"\n[factory] {label} timed out after {timeout}s")
        except BaseException:   # Ctrl-C and the like: the command (and what it started) must not outlive the orchestrator
            procio.kill_group(proc)
            raise
        procio.kill_group(proc)   # what the command left running ends with it (its exit status is already read); closes the pipe
        out = sink.text()
        if not sandbox or not sb.wrapper_failed(proc.returncode, out or "", argv=argv):   # the output is both streams: only the wrapper's lines
            if sandbox:
                sb.wrapper_unknown(label, proc.returncode, out or "")
            return _settled(before, proc.returncode, out or "")
        if not sb.wrapper_try(label, attempt, proc.returncode, out or ""):   # the wrapper's text is in the operator's note, not in any result
            raise sb.EnvironmentFailed(f"the sandbox wrapper could not start the {label} ({attempt} tries; exit status {proc.returncode})")
        argv = sb.retry_argv(argv, attempt, proc.returncode, out or "")   # a scope that cannot be made any more: the next try runs under prlimit, or the run stops


OUTPUT_HEAD = 2 * 1024 * 1024   # bytes of a command's output kept from its start
OUTPUT_TAIL = 8 * 1024 * 1024   # ... and from its end (the summary, the counts, the metrics and the id line come last)
CUT_LINE = "[factory] output cut: {n} bytes omitted"   # the line that stands where the middle was left out; `CUT_RE` reads it
OUTPUT_CUT = CUT_LINE + "\n"
CUT_RE = re.compile("^" + re.escape(CUT_LINE).replace(re.escape("{n}"), r"(\d+)") + "$", re.MULTILINE)
IDS_MARK = b"FACTORY-TEST-IDS"   # a line that begins with this is kept whole wherever it is printed (`parse_ids`, `stacks.Ids`)
IDS_KEPT = 16 * 1024 * 1024   # bytes of such lines kept in all (one may be MAX_IDS_LINE long)
IDS_LINES_KEPT = 8   # ... and at most this many lines: the verdict needs "once" or "more than once", not every copy of a flood
IDS_OVER_LINE = "[factory] more than {k} lines begin with FACTORY-TEST-IDS ({n} not kept)"   # said in the text when there were more; `IDS_OVER_RE` reads it
IDS_OVER_RE = re.compile("^" + re.escape(IDS_OVER_LINE).replace(re.escape("{k}"), r"(\d+)").replace(re.escape("{n}"), r"(\d+)") + "$", re.MULTILINE)


def last_cut(text: str) -> "re.Match | None":
    """The cut line of `text` that stands last, None when there is none. The real one is where the head ends and the tail begins, and a line a
    build printed itself that looks like it can only stand before it (in the head) or after it (in the tail, where no value it could hide is
    left after it): the last one makes a read only stricter, never looser."""
    return next(iter(collections.deque(CUT_RE.finditer(text), maxlen=1)), None)


def cut_bytes(text: str) -> int:
    """How many bytes `Output` left out of the middle of the output `text` holds (its last cut line: see `last_cut`), 0 when it was not cut."""
    m = last_cut(text)
    return int(m.group(1)) if m else 0


def cut_reason(text: str, what: str) -> str:
    """"" when `text` was not cut; else a reason that names the cut: `what` cannot be read from an output that is missing its middle."""
    n = cut_bytes(text)
    return f"the output was cut ({n} bytes left out): {what}; print less, or print a count line at the end" if n else ""


def read_ok(text: str, pattern: str, hits: Sequence[re.Match], anchored: bool = True) -> bool:
    """Whether a value that is added up or counted from the lines `hits` of `pattern` in the whole output `text` may be believed. Always when the
    output was not cut. When it was, only a read of one line, by a pattern anchored to the start of the line, that stands after the cut: the end of
    an output is what a runner's own summary and a stack's wrapper lines are (a total or a metric is printed last; `anchored` False: the
    built-in count patterns, which are not all anchored, are held to the one line after the cut only), while the lines of the middle
    are gone, and with them any number of lines that would have been added up, counted or told apart from a copy."""
    cut = last_cut(text)
    return cut is None or ((not anchored or pattern.startswith("^")) and len(hits) == 1 and hits[0].start() >= cut.end())


class Output:
    """A sink for a command's combined output that holds about OUTPUT_HEAD + OUTPUT_TAIL bytes however much is printed, so a test loop that
    prints without end cannot take the orchestrator's memory. It keeps the start, the end and the whole lines that begin with
    `FACTORY-TEST-IDS` wherever they are printed (the parsers need that line whole): at most IDS_LINES_KEPT of them and IDS_KEPT bytes from
    the middle, and when there were more, a line says so (`IDS_OVER_LINE`: a flood of them is read as "more than once", never as one). The ends are
    cut at a line boundary, so no line is half (a first line longer than the head is not in the head at all), and a line says how much was left
    out (`cut_bytes`). Under the cap `text()` is exactly what was printed, with the newlines read as text mode read them (`\\r\\n` and `\\r` are
    `\\n`). A value read from the lines of the whole output (a count that adds up, lines counted) is not what was printed once the output was cut:
    see `read_ok`.

    A chunk that has no line that could begin an id line (no pending partial line, no `FACTORY-TEST-IDS` in it) is not walked line by line:
    a read of 5 MiB/s of two-byte lines blocks the command on a full pipe."""

    def __init__(self) -> None:
        self.head, self.tail, self.total = bytearray(), bytearray(), 0
        self.ids: list[tuple[int, bytes]] = []   # (offset, bytes) of the id lines seen that end after the head
        self.kept = 0
        self.over = 0   # id lines that were not kept (past IDS_LINES_KEPT or IDS_KEPT, or longer than MAX_IDS_LINE)
        self.at, self.line, self.skip = 0, bytearray(), False   # the line in progress: where it began, its bytes while it may be an id line

    def __call__(self, chunk: bytes) -> None:
        room = max(OUTPUT_HEAD - len(self.head), 0)
        self.head += chunk[:room]
        self.tail += chunk[room:]
        if len(self.tail) > 2 * OUTPUT_TAIL:   # trimmed in steps, not at every chunk
            del self.tail[:len(self.tail) - OUTPUT_TAIL]
        base, pos = self.total, 0
        self.total += len(chunk)
        if not self.line and IDS_MARK not in chunk:   # no line in progress that may be an id line, and none begins in this chunk
            self._skim(chunk, base)
            return
        while pos < len(chunk):
            nl = chunk.find(b"\n", pos)
            end = len(chunk) if nl < 0 else nl + 1
            self._feed(chunk[pos:end], base + pos, nl >= 0)
            pos = end

    def _skim(self, chunk: bytes, base: int) -> None:
        """What walking `chunk` line by line leaves behind when it holds no id line and none is pending: only the last, unfinished line matters, and
        only when it could be the start of a mark that the next chunk completes."""
        nl = chunk.rfind(b"\n")
        if nl >= 0:
            self.line, self.skip = bytearray(), False
        elif self.skip or not chunk:
            return
        rest = chunk[nl + 1:]
        if not rest:
            return
        if IDS_MARK.startswith(rest):
            self.at, self.line = base + nl + 1, bytearray(rest)
        else:
            self.skip = True

    def _feed(self, piece: bytes, at: int, whole: bool) -> None:
        """`piece` of the line in progress; `whole`: it ends the line."""
        if not self.line and not self.skip:
            self.at = at
        if not self.skip:
            self.line += piece
            n = len(IDS_MARK)
            if len(self.line) > MAX_IDS_LINE + n + 1 or (len(self.line) >= n and not self.line.startswith(IDS_MARK)) \
                    or (len(self.line) < n and not IDS_MARK.startswith(bytes(self.line))):
                if self.line.startswith(IDS_MARK) and self.at + len(self.line) > OUTPUT_HEAD:
                    self.over += 1   # too long to keep: still a line that begins with the mark
                self.skip, self.line = True, bytearray()
        if whole:
            self._end()

    def _end(self) -> None:
        if not self.skip and self.line.startswith(IDS_MARK) and self.at + len(self.line) > OUTPUT_HEAD:   # one inside the head is in the head
            if len(self.ids) < IDS_LINES_KEPT and self.kept + len(self.line) <= IDS_KEPT:
                self.ids.append((self.at, bytes(self.line)))
                self.kept += len(self.line)
            else:
                self.over += 1
        self.line, self.skip = bytearray(), False

    def text(self) -> str:
        """What was printed, with the middle left out when it was more than the cap."""
        self._end()   # a last id line that has no newline
        tail = bytes(self.tail[-OUTPUT_TAIL:])
        head = bytes(self.head)
        if len(head) + len(tail) >= self.total:
            raw = head + tail
        else:
            cut = head.rfind(b"\n") + 1   # the head ends at its last whole line (none: nothing of it), the tail begins at its first
            skip = tail.find(b"\n") + 1
            tail_at = self.total - len(tail) + skip
            extra = b"".join(b if b.endswith(b"\n") else b + b"\n" for at, b in self.ids if not (at + len(b) <= cut or at >= tail_at))
            if self.over:
                extra += IDS_OVER_LINE.format(k=IDS_LINES_KEPT, n=self.over).encode() + b"\n"
            note = OUTPUT_CUT.format(n=tail_at - cut).encode()
            raw = head[:cut] + note + extra + tail[skip:]   # (the head part ends with a newline, or is empty)
        out = raw.decode("utf-8", errors="backslashreplace")
        return out.replace("\r\n", "\n").replace("\r", "\n") if "\r" in out else out


def kill_and_drain(proc: subprocess.Popen, sink: Callable[[bytes], None]) -> None:
    """Kill the process group of `proc` (a child started with `start_new_session`, whose output is its `stdout` pipe), reap it, and pass what the
    group had written and not yet been read to `sink`, for at most `procio.EXIT_GRACE` seconds: a process outside the group may hold the pipe open.
    Quiet when the child is already gone; closes the pipe."""
    rest = os.fdopen(os.dup(proc.stdout.fileno()), "rb", buffering=0)   # `kill_group` closes the pipe; what is in it stays readable through the copy
    try:
        procio.kill_group(proc)
        try:
            procio.pump(proc, [rest], [sink], None, procio.EXIT_GRACE)
        except subprocess.TimeoutExpired:
            pass
    finally:
        rest.close()


def _settled(before: Callable[[], None] | None, code: int, out: str) -> tuple[int, str]:
    """(code, out) of a command that has ended, as its service has it (`services.Hook.after`): a command that left its database broken is
    red, whatever status it had, and its output says what happened to the database. Unchanged for a call with no service."""
    after = getattr(before, "after", None)
    return (code, out) if after is None else after(code, out)


def timed_out(code: int, out: str, label: str, timeout: int) -> bool:
    """Whether `run_cmd` stopped the command (its own exit status and last line; a project's own status 124 has no such line)."""
    return code == 124 and f"\n[factory] {label} timed out after {timeout}s" in out[-TAIL_CHARS:]


def stopped_reason(what: str, seconds: int, key: str = "test_timeout_s") -> str:
    # read by sessions too: it names who acts and whose file, so that nobody edits a `config.toml` of the project's own. Short: lines are cut
    return f"{what} was stopped after {seconds} s: it hangs or needs longer (the operator can raise `{key}` in the factory's config)"


def run_gate(directory: Path, *, contract: dict, min_count: int, timeout: int, sandbox: Policy | None = None) -> GateResult:
    """Run the contract's `test_cmd` in `directory` (an export of a tree, or a throwaway view of one) and judge the
    outcome: it exits 0, at least one test ran and the count did not drop below `min_count`. Nothing here looks at who
    wrote what: `nodes.gate` has already judged the tree and the contract."""
    code, out = run_cmd(contract["test_cmd"], directory, timeout, sandbox)
    judged = _judged(code, out, contract, min_count, timeout)
    return dataclasses.replace(judged, skipped=skips_of(out))


def _judged(code: int, out: str, contract: dict, min_count: int, timeout: int) -> GateResult:
    """`run_gate`'s verdict of a command that exited `code` and printed `out`."""
    tail = out[-3000:]
    count = count_tests(out, contract.get("test_count_regex"))
    if timed_out(code, out, "test command", timeout):
        return GateResult(False, count or 0, stopped_reason("the test command", timeout), tail, command_failed=True, timed_out=timeout, output=out)
    if count is None and (why := cut_reason(out, "the tests cannot be counted from its lines")):   # the count may be what was cut
        return GateResult(False, 0, (f"test command exited {code}: " if code != 0 else "") + why, tail)

    if code != 0:
        mem = f" ({sb.memory_note(out)})" if sb.memory_note(out) else ""   # the sandbox's memory ceiling killed something: say so, not only the status
        if count is None:
            # Nothing printed a test summary: a linter or type checker chained before the tests (the scaffold prompt asks
            # for them) stopped the chain, or the tests could not start. Say so: the agent has to fix what is printed.
            return GateResult(False, 0, f"test command exited {code}{mem} before any test result was printed: a linter or "
                              "type checker chained before the tests probably failed (fix what it reports), or the "
                              "tests could not start", tail, command_failed=True, output=out)
        return GateResult(False, count, f"test command exited {code}{mem}", tail, tests_failed=True, command_failed=True, output=out)
    if count is None:
        return GateResult(False, 0, "could not find a passing-test count in the output; "
                          "add 'test_count_regex' to the contract (one capture group holding the number, or no group to count each matching line, such as '^--- PASS: ' for go test -v)", tail)
    counted_by = contract.get("test_count_regex") or next(p for p in [*COUNT_PATTERNS, *LINE_PER_TEST] if re.search(p, out, flags=re.MULTILINE))
    if counted_by is SUREFIRE and any(int(m.group(2)) + int(m.group(3)) for m in re.finditer(SUREFIRE, out, flags=re.MULTILINE)):   # `testFailureIgnore`: Maven exits 0
        return GateResult(False, count, "tests failed, though the test command exited 0", tail, tests_failed=True, output=out)
    if count == 0:
        return GateResult(False, 0, "zero tests ran", tail)
    if count < min_count:
        return GateResult(False, count, f"passing tests dropped from {min_count} to {count}", tail)
    return GateResult(True, count, "all checks passed", tail)


TAIL_CHARS = 3000


def count_with(output: str, rule: stacks.Count) -> int | None:
    """The test count a stack's rule reads from `output`. "one": the capture group of the only match (None when there is no
    match or more than one: a number printed twice is not a count, see `count_problem`). "sum": the capture groups of every
    match added (None when there is none, or one is not a whole number). "lines": the number of matches (0 when there is none).
    An output that was cut (`cut_bytes`) is not read for "lines", and for "one" and "sum" only when one line matches, at the start of its line and
    after the cut (`read_ok`): the counts of the lines that were left out are not there, so None (`count_problem` says why), never a smaller count."""
    found = list(re.finditer(rule.pattern, output, flags=re.MULTILINE))
    if cut_bytes(output) and (rule.mode == "lines" or not read_ok(output, rule.pattern, found)):
        return None
    hits = [m.group(1) if m.re.groups else m.group(0) for m in found]
    if rule.mode == "lines":
        return len(hits)
    if rule.mode == "one" and len(hits) != 1:
        return None
    try:
        return sum(int(h) for h in hits) if hits else None
    except ValueError:
        return None


def count_problem(output: str, rule: stacks.Count) -> str:
    """Why `count_with` found no count in `output` (call it when it returned None)."""
    if why := cut_reason(output, "the tests cannot be counted from its lines"):
        return why
    n = len(re.findall(rule.pattern, output, flags=re.MULTILINE))
    if rule.mode == "one" and n > 1:
        return f"the test count was printed {n} times: the stage must print it exactly once"
    return "could not find a passing-test count in the output of stage test: the stack's count pattern matched nothing"


MAX_REFUSED_LINES = 3   # matching lines a refusal's reason shows


def _literal_start(pattern: str) -> str:
    """The text a pattern that begins with `^` must start with, up to its first regular-expression character ("" for any other pattern)."""
    if not pattern.startswith("^"):
        return ""
    end = next((i for i, c in enumerate(pattern[1:], 1) if c in "\\()[].*+?{|$^"), len(pattern))
    return pattern[1:end]


MIN_WRAPPER_PREFIX = 8   # characters of a literal start that make a line the program's own (`FACTORY-TESTS passed=`), not a word any output could begin with


def refusals_on_count_line(stage_refuse: Sequence[stacks.Refusal], count: stacks.Count | None) -> bool:
    """Whether every pattern the stage refuses (each of its `|` alternatives) can only match the line the stack's count rule reads: it begins `^` and the
    same literal start, `^FACTORY-TESTS passed=` of the Go and Kotlin wrappers, which print that line once, last. Such a refusal is judged where the count is
    (`read_ok`), also in a cut output; a pattern that may match a line anywhere in the output (`FACTORY-GUARD`, a skipped test) is not."""
    start = _literal_start(count.pattern) if count is not None else ""
    return len(start) >= MIN_WRAPPER_PREFIX and all(alt.startswith("^" + start) for r in stage_refuse for alt in r.pattern.split("|"))


def refused_lines(output: str, refusals: Sequence[stacks.Refusal]) -> str:
    """"" when no line of `output` matches a pattern of `refusals`; else the messages of the refusals that matched (each once, in the
    order the stack lists them) and, below them, the first MAX_REFUSED_LINES matching lines, cleaned (`safefs.text`) and cut. The
    patterns are searched in one line at a time (a pattern cannot be satisfied by two lines). Pure."""
    lines = output.split("\n")
    messages: list[str] = []
    shown: list[str] = []
    for refusal in refusals:
        pattern = re.compile(refusal.pattern, re.MULTILINE)
        hits = [l for l in lines if pattern.search(l)]
        if hits:
            messages.append(refusal.message)
            shown += [h for h in hits if h not in shown][:MAX_REFUSED_LINES]
    if not messages:
        return ""
    return "; ".join(messages) + "".join("\n  " + safefs.text(l.strip())[:200] for l in shown[:MAX_REFUSED_LINES])


def _metric_value(output: str, metric: stacks.Metric) -> float | None:
    """The number `metric.pattern` captures in `output`; None when nothing matches or the capture is not a number. (A metric
    that matches more than once is judged before this: see `run_stack_gate`.)"""
    hits = re.findall(metric.pattern, output, flags=re.MULTILINE)
    try:
        value = float(hits[-1]) if hits else None
    except ValueError:
        return None
    return value if value is not None and value == value and abs(value) != float("inf") else None


def run_stack_gate(directory: Path, *, stack: stacks.Stack, min_count: int, timeout: int, sandbox: Policy | None = None,
                   mins: Mapping[str, float] | None = None, path_first: Path | None = None,
                   env: Mapping[str, str] | None = None, before: Callable[[], None] | None = None) -> GateResult:
    """Judge `directory` (an export of a tree, or a throwaway view of one) by `stack`. Each stage runs as the single test
    command does (`run_cmd`, offline, its own view of the export when sandboxed, the test timeout each); the first that
    exits non-zero ends the gate. Then, from the output of the test stage, the count rule (a count was found, more than
    zero, not below `min_count`), and from the stage that has them, each metric (printed, and not below its minimum: the
    stack's, or `mins[name]` where that names it). Nothing here looks at who wrote what: `nodes._gate` has judged the tree,
    the contract and the stack's files. `path_first`, `env`, `before` (called before each stage): see `run_cmd`."""
    ran: list[StageRun] = []
    outputs: dict[str, str] = {}   # only what is read afterwards: the test stage's and the stages with metrics
    read_ids = ParsedIds(None, (), "")   # what the test stage's id line says, when the stage has one
    for stage in stack.stages:
        started = time.monotonic()
        code, out = run_cmd(stage.cmd, directory, timeout, sandbox, label=f"stage {stage.name}", path_first=path_first, env=env, **_hook(before))
        ran.append(StageRun(stage.name, code == 0, round(time.monotonic() - started, 1)))
        if stage.ids is not None:   # the id line is for the factory, not for a session: it is read here, and never part of what is shown
            read_ids = parse_ids(out, stage.ids)
            out = strip_ids(out, stage.ids)
        if code != 0:
            count = (count_with(out, stack.count) or 0) if stage.name == stacks.TEST_STAGE else 0
            broken = services.fault_in(out, "stage")   # the stage's own database: what it did to it is its failure
            if timed_out(code, out, f"stage {stage.name}", timeout):
                return GateResult(False, count, stopped_reason(f"stage {stage.name}", timeout) + (f": {broken}" if broken else ""), out[-TAIL_CHARS:],
                                  stage=stage.name, stages=ran, output=out, timed_out=timeout)
            return GateResult(False, count, f"stage {stage.name} failed (exit {code})" + (f": {broken}" if broken else ""), out[-TAIL_CHARS:],
                              stage=stage.name, stages=ran, output=out)
        if stage.refuse and not refusals_on_count_line(stage.refuse, stack.count if stage.name == stacks.TEST_STAGE else None) \
                and (why := cut_reason(out, "an outcome the stack refuses cannot be ruled out")):   # it may have been printed in the part that was cut
            ran[-1] = StageRun(stage.name, False, ran[-1].seconds)
            return GateResult(False, 0, f"stage {stage.name}: {why}", out[-TAIL_CHARS:], stage=stage.name, stages=ran)
        if refused := refused_lines(out, stage.refuse):   # an outcome the runner reports as a pass and the stack does not accept
            ran[-1] = StageRun(stage.name, False, ran[-1].seconds)
            count = (count_with(out, stack.count) or 0) if stage.name == stacks.TEST_STAGE else 0
            return GateResult(False, count, f"stage {stage.name} printed an outcome the stack refuses: {refused}", out[-TAIL_CHARS:],
                              stage=stage.name, stages=ran)
        if stage.name == stacks.TEST_STAGE or stage.metrics:
            outputs[stage.name] = out
    test_out = outputs[stacks.TEST_STAGE]
    tail = test_out[-TAIL_CHARS:]

    def red(reason: str, count: int = 0, stage: str = stacks.TEST_STAGE, tail: str = tail, metrics: dict | None = None):
        return GateResult(False, count, reason, tail, stage=stage, stages=ran, metrics=metrics or {})

    # What the id line said travels with every result of a sound test stage (`nodes.frozen_checked` judges it, and only when the build has
    # frozen tests on: a build without them is judged as it always was, the line is only read and taken out).
    carried = dict(test_ids=read_ids.passed, failed_ids=read_ids.failed, ids_problem=read_ids.problem)

    count = count_with(test_out, stack.count)
    if count is None:
        return red(count_problem(test_out, stack.count))
    if count == 0:
        return red("zero tests ran")
    if count < min_count:
        return red(f"passing tests dropped from {min_count} to {count}", count)

    metrics: dict[str, float] = {}
    problems: list[tuple[str, str]] = []   # (stage, what is wrong)
    for stage, metric in stack.metrics:
        shown = list(re.finditer(metric.pattern, outputs[stage.name], flags=re.MULTILINE))
        printed = len(shown)
        if not read_ok(outputs[stage.name], metric.pattern, shown):   # the line may be in the part that was cut, or one of several
            problems.append((stage.name, f"metric {metric.name} cannot be read from stage {stage.name}: "
                                         + cut_reason(outputs[stage.name], "it must be printed exactly once, at the end")))
            continue
        if printed > 1:   # one more line from a hook of the build's own code would otherwise be the value read
            problems.append((stage.name, f"metric {metric.name} was printed {printed} times: the stage must "
                                         "print it exactly once"))
            continue
        value = _metric_value(outputs[stage.name], metric)
        if value is None:
            problems.append((stage.name, f"metric {metric.name} was not printed by stage {stage.name} as a number "
                                         f"(pattern {metric.pattern!r})"))
            continue
        metrics[metric.name] = value
        floor = stacks.floor_of(metric, mins)
        if floor is not None and value < floor:
            problems.append((stage.name, f"{metric.name} {value:g}{metric.unit} is below the required {floor:g}{metric.unit}"))
    if problems:
        return red("; ".join(p for _, p in problems), count, problems[0][0], outputs[problems[0][0]][-TAIL_CHARS:], metrics)
    return GateResult(True, count, "all checks passed", tail, stages=ran, metrics=metrics, **carried)


# ---- the mutation check: the tests must notice when the code changes

MUTATION = "mutation"        # the stage name of the check in `GateResult.stages` and `GateResult.stage` (a fixed name like `setup`)
MIN_COUNTED = 4              # changes that must have been counted for a verdict (fewer than this exist, or can compile: all of them)
DRAW_FACTOR = 3              # a change that does not compile is dropped and another drawn: at most this many times `max` runs
MUTANT_FLOOR_S = 30          # a change's tests may run at least this long, whatever the baseline took
LIMIT_FACTOR = 3             # ... and at most this many times the baseline run of the same command (room for a loaded machine)
MAX_SURVIVORS_SHOWN = 10
MAX_SURVIVORS_KEPT = 20      # survivors a result keeps (a green verdict too: the review is told what no test noticed)
MAX_SOURCE_SHOWN = 100       # characters of a survivor's source line a reason shows
MAX_MUTATION_FILE_BYTES = 512 * 1024   # a source file larger than this is not read for the check
BASELINE_NOTE = "the command fails on the code as it is"
SLOW_NOTE = "the runs outlived the test timeout"
CUT_NOTE = "the runs printed more output than the factory keeps"   # not environmental: what the tests print is theirs


@dataclass(frozen=True)
class MutationResult:
    """What the mutation check found. `ok`: the verdict; `reason`: why it is red ("" when it is not); `note`: one line for the event and the
    stage report; `counted`, `noticed`, `invalid`: the changes that ran as tests, that a test noticed, and that could not be judged (they did
    not compile, did not parse, or ran out of a limit that was not theirs): dropped; `score`: percent of the counted ones that were noticed
    (None when none was counted); `seconds`: the time the runs took; `survivors`: the changes no test noticed, one line each (`path:line:
    what changed | the source line`), kept for a green verdict too; `stopped`: the draws ended because the verdict was decided green;
    `budget_hit`: they ended because the stack's time budget was spent (and at least the stack's `least` changes were counted: the budget
    never ends the check sooner, so that no verdict is made on a handful of changes because the tests are slow); `sites`: the places in the
    files under the check's `paths` where a change could go; `cap`: how many of them may be counted (`max`, or `sites` when fewer); `unjudged`:
    the dropped changes (a part of `invalid`) whose run outlived the test timeout itself, which says nothing about the tests (not a change that
    did not compile); `needed`: how many of the counted changes had to be noticed for the floor (the floor of the percent, rounded up: 3 of 5 at
    60 %, which `[quality.min]` may change); `cut`: the dropped changes (a part of `invalid`) whose run printed more than the factory keeps and whose `invalid` line may have been lost with the middle of the output (the tests' own doing, not the machine's: `environmental` is False for it); `warning`: why the stack's own tool gave way to the built-in changes ("" when it did not); `draws_out`: the draws ended because three times `max` runs were made (most changes did not compile)
    with at least four but fewer than the stack's `least` counted: the verdict is made on what was counted, and says so. `ok` with nothing counted (`judged` is False) is a pass that did not judge: no place to change, or none that compiles."""
    ok: bool
    reason: str = ""
    note: str = ""
    counted: int = 0
    noticed: int = 0
    invalid: int = 0
    score: float | None = None
    seconds: float = 0.0
    survivors: tuple[str, ...] = ()
    stopped: bool = False
    budget_hit: bool = False
    sites: int = 0
    cap: int = 0
    unjudged: int = 0
    needed: int = 0
    draws_out: bool = False
    warning: str = ""
    cut: int = 0

    @property
    def shown_note(self) -> str:
        """The note as the operator sees it (the event, the stage report): the warning, when there is one (an external mutation tool failed and
        the built-in changes were used), in front of the note. The note itself keeps its start, which `environmental` reads."""
        return f"WARNING: {self.warning}. {self.note}".rstrip() if self.warning else self.note

    @property
    def environmental(self) -> bool:
        """The verdict is red because the command fails on the code as it is, or because the runs outlived the test timeout (a slow or loaded
        machine, not a fault of the tests): the environment's, not the tests': not kept."""
        return not self.ok and self.note.startswith((BASELINE_NOTE, SLOW_NOTE))

    @property
    def judged(self) -> bool:
        """Some change was counted: the verdict rests on what the tests noticed of it. A green result that did not judge says so (`counted` 0)."""
        return self.counted > 0

    def to_json(self) -> dict:
        """The result as JSON-able data (the run's state keeps it: the same code gets the same verdict after a resume)."""
        return {**dataclasses.asdict(self), "survivors": list(self.survivors)}

    @classmethod
    def from_json(cls, data: object) -> "MutationResult | None":
        """A result read back from `to_json`'s data, None when it is not one (the state is a file the operator may have edited)."""
        if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
            return None
        try:
            kept = {k: data[k] for k in ("reason", "note", "warning") if isinstance(data.get(k), str)}
            ints = {k: data[k] for k in ("counted", "noticed", "invalid", "sites", "cap", "unjudged", "needed", "cut") if type(data.get(k)) is int and data[k] >= 0}
            flags = {k: data[k] for k in ("stopped", "budget_hit", "draws_out") if isinstance(data.get(k), bool)}
            seconds = data.get("seconds")
            score = data.get("score")
            surv = data.get("survivors")
            if isinstance(surv, list) and all(isinstance(x, str) for x in surv):
                kept["survivors"] = tuple(surv[:MAX_SURVIVORS_KEPT])
            if _number(seconds):
                kept["seconds"] = float(seconds)
            if _number(score):
                kept["score"] = float(score)
            return cls(data["ok"], **kept, **ints, **flags)
        except (TypeError, ValueError):
            return None


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf")


def _plain(text: str) -> str:
    """`text` for a message that a session reads: what is not printable (an escape sequence in a source line the build wrote) is a space."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in safefs.text(text))


def survivor_line(site: mutate.Site) -> str:
    """One survivor as a line of a reason, an event or the review's brief."""
    return f"{_plain(site.path)}:{site.line}: {site.describe()}   |   {_plain(site.source)[:MAX_SOURCE_SHOWN]}"


def mutation_verdict(outcomes: Sequence[tuple[mutate.Site, str]], available: int, floor: float, paths: str = "", seconds: float = 0.0,
                     *, stopped: bool = False, budget_hit: bool = False, cap: int = 0, draws_out: bool = False) -> MutationResult:
    """The verdict on the runs of the check: `outcomes` is (site, "noticed" | "survived" | "invalid" | "unjudged" | "cut") for each change that was tried,
    `available` the number of sites there were, `floor` the percent of the counted changes that must be noticed, `cap` how many may be counted
    (0: not told). "unjudged" is a change whose run outlived the test timeout: dropped like an "invalid" one (it did not compile) but never an
    excuse: the check is red when too few changes were counted and some were unjudged, and never green with nothing counted for that reason.
    "cut" is a change whose run printed more than the factory keeps, so that the line that says it did not compile may be lost: dropped and never
    counted as noticed, the same way, but the red reason says the output was too long (the tests' doing, to be fixed by printing less) and the note
    does not make the verdict environmental.
    Red when fewer than MIN_COUNTED could be counted, or when the percent noticed is below `floor`. How many are needed is held against what can
    be counted: when every site has been tried, the least is MIN_COUNTED or the number of sites that did compile, whichever is less (a small
    file whose every other change does not compile is not red for it); when the draws ended early it is MIN_COUNTED or the number of sites.
    There is no pass without a judgement of what was counted: a check whose time budget ended the draws is judged on what it counted
    (`run_mutation` lets the budget end the draws only after at least the stack's `least` changes were counted, which is not less than
    MIN_COUNTED), and one that ended with fewer than that many is red, whatever ended it. The survivors are kept in every result (a red reason
    lists at most MAX_SURVIVORS_SHOWN). No site at all, or every site one that does not compile: green, and `judged` is False. Pure."""
    if available == 0:
        return MutationResult(True, note="nothing to change: no file under the check's paths has a change to make", seconds=seconds)
    noticed = sum(o == "noticed" for _, o in outcomes)
    sites_left = [site for site, o in outcomes if o == "survived"]
    unjudged = sum(o == "unjudged" for _, o in outcomes)
    cut = sum(o == "cut" for _, o in outcomes)
    invalid = sum(o in ("invalid", "unjudged", "cut") for _, o in outcomes)
    counted = noticed + len(sites_left)
    cap = cap or available
    kept = tuple(survivor_line(site) for site in sites_left[:MAX_SURVIVORS_KEPT])
    facts = dict(counted=counted, noticed=noticed, invalid=invalid, seconds=seconds, survivors=kept, sites=available, cap=cap, unjudged=unjudged, cut=cut,
                 needed=math.ceil(counted * floor / 100.0 - 1e-9), draws_out=draws_out and counted > 0)
    note = (f"{counted} counted, {noticed} noticed, {invalid} invalid, {seconds:.0f}s"
            + (", decided green before every change was tried" if stopped else "") + (", time budget reached" if budget_hit else "")
            + (f", the draws ran out: judged on {counted}: most changes did not compile" if draws_out and counted else ""))
    every_site_tried = len(outcomes) >= available
    least = min(MIN_COUNTED, available - (invalid - unjudged - cut)) if every_site_tried else min(MIN_COUNTED, available)
    if counted < least:
        over = [survivor_line(site) for site, o in outcomes if o == "unjudged"]
        slow = (f"{unjudged} run(s) outlived the test timeout and could not be judged"
                + (" (" + "; ".join(f"`{x[:140]}`" for x in over[:3]) + (f"; and {len(over) - 3} more" if len(over) > 3 else "") + ")") + ". " if unjudged else "")
        loud = f"{cut} run(s) printed more output than the factory keeps and could not be judged: print less in the tests. " if cut else ""
        budget = " The time budget ended the check first." if budget_hit else ""
        return MutationResult(False, (f"mutation check: only {counted} of the {len(outcomes)} changes made to the code could be counted ({invalid} did not "
                                      f"compile or ran out of the time limit, the others could not be judged), and at least {least} are needed. {slow}{loud}The factory changes "
                                      f"one token at a time in the files that match `{paths}`; give them more code that makes decisions (comparisons, "
                                      "arithmetic, conditions, constants) with tests that pin them, and keep the code compilable under such changes." + budget
                                      + (" Make the tests faster: the time limit of the check allows a few runs of them." if unjudged or budget_hit else "")),
                              (SLOW_NOTE + ". " if unjudged else CUT_NOTE + ". " if cut else "") + note, budget_hit=budget_hit, **facts)
    if counted == 0:   # every change there is fails to compile: nothing a test could notice or miss (a run that outlived the timeout is `unjudged`, red above)
        return MutationResult(True, note=f"nothing could be counted: {invalid} changes, none of them compiles. {note}", invalid=invalid,
                              seconds=seconds, sites=available, cap=cap)
    score = 100.0 * noticed / counted
    if budget_hit:
        note += f": judged on {counted} of the {cap} changes that may be counted ({facts['needed']} had to be noticed)"
    if score + 1e-9 >= floor:
        return MutationResult(True, note=note, score=round(score, 1), stopped=stopped, budget_hit=budget_hit, **facts)
    shown = [f"  {line}" for line in kept[:MAX_SURVIVORS_SHOWN]]
    more = f"\n  ... and {len(sites_left) - MAX_SURVIVORS_SHOWN} more" if len(sites_left) > MAX_SURVIVORS_SHOWN else ""
    reason = (f"mutation check: the tests noticed {noticed} of {counted} changes to the code ({score:.0f}%, minimum {floor:g}%).\n"
              f"The factory changed the code that matches `{paths}` one token at a time, ran the tests on each change, and no test failed for "
              f"these {len(sites_left)}:\n" + "\n".join(shown) + more +
              "\nNo test failed when each of these changed: add a test for the behaviour that depends on it (assert what the code returns "
              "or stores, not that it ran), or remove the code if nothing depends on it.")
    return MutationResult(False, reason, note, score=round(score, 1), budget_hit=budget_hit, **facts)


def _parses(text: str) -> bool:
    """Whether `text` is Python the interpreter can read: a change that does not parse is no test of anything (the scanner is not a parser)."""
    try:
        ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return True


def run_mutation(directory: Path, *, stack: stacks.Stack, sources: Mapping[str, str], added: Mapping[str, set[str]], seed: str,
                 timeout: int, floor: float, sandbox: Policy | None = None, path_first: Path | None = None,
                 env: Mapping[str, str] | None = None, scratch_root: Path | None = None,
                 before: Callable[[], None] | None = None) -> MutationResult:
    """The mutation check of `stack` on `directory` (an export of a tree, set up; its stages have passed): the sites of `sources` ({path:
    text} of the files that match the stack's `paths`) are put in order (`mutate.order`, by `seed`, the lines in `added` first) and changed one
    at a time, and `stack.mutation.cmd` runs on each change in `directory`, offline, as a stage does: with a sandbox in a throwaway view where
    the changed copy of the one file is bound over the real one (the export is never written), without one in place and restored afterwards.

    The command is run first on the code as it is (`baseline`): one that fails there (a missing environment, a tool that is not on PATH) has
    "noticed" every change for a reason that has nothing to do with the tests, and the check is red for that. How long the baseline took
    gives the limit of a change's run: at least MUTANT_FLOOR_S and LIMIT_FACTOR times the baseline, at most `timeout`; a change that outlives
    it is noticed (an endless loop is what a test is for), unless the limit is `timeout` itself (then nothing is known: it is `unjudged`, not
    counted, and never a reason for a pass). A change is invalid when its text does not parse (Python: `ast.parse`, nothing is run) or its output
    matches the stack's `invalid` (it did not compile): not counted, another is drawn, at most DRAW_FACTOR times `max` runs. At most `max`
    changes are counted. The draws stop when the verdict is decided green (the changes noticed already reach the floor of `max`), never when it
    could still be red: a red verdict has run every change it was going to, so that its message lists every survivor. A stack's `budget_s` (the
    changed runs, not the baseline) ends the draws when it is spent, but only once `least` changes have been counted: a suite whose runs are
    slow pays for those, and the verdict is made on them, never waved through.

    With the stack's `cache_env` (Go's `GOCACHE`) the baseline run fills a directory of this check, and each change is run with that directory
    as the lower layer of a throwaway overlay (sandbox) at the same path: it compiles what it changed, finds the rest of the program and the
    standard library compiled, and writes only to its own layer, which is gone with it. No change can see another's output, whatever the
    cache's own keys are; without a sandbox the directory is shared as it is (nothing is contained then).

    `before`, when given, is called once before the baseline run and once before each change's run (a service's reset: each starts from an
    empty database, and nothing the baseline wrote is there for a change)."""
    m = stack.mutation
    assert m is not None
    found = {path: mutate.sites(text, m.language, path) for path, text in sorted(sources.items())}
    available = sum(map(len, found.values()))
    if available == 0 and m.tool is None:
        return mutation_verdict([], 0, floor, m.paths)
    ordered = mutate.order({p: s for p, s in found.items() if s}, added, seed)
    invalid_re = re.compile(m.invalid, re.MULTILINE) if m.invalid else None
    outcomes: list[tuple[mutate.Site, str]] = []
    started = time.monotonic()
    counted = noticed = runs = 0
    cap = min(m.max, available)
    need = min(MIN_COUNTED, available)
    least = min(max(m.least, MIN_COUNTED), cap)   # counted before the budget may end the draws
    stopped = budget_hit = False
    with tempfile.TemporaryDirectory(prefix="factory-mutant-", dir=scratch_root) as scratch_name:
        scratch = Path(scratch_name)
        cache: Path | None = None
        base_sandbox, run_sandbox, run_env = sandbox, sandbox, env
        if m.cache_env:
            cache = scratch / "cache"
            cache.mkdir()
            if sandbox is not None:
                carried = (*sandbox.extra_env, (m.cache_env, str(cache)))
                base_sandbox = dataclasses.replace(sandbox, writable=(*sandbox.writable, cache), extra_env=carried)
                run_sandbox = dataclasses.replace(sandbox, overlays=(*sandbox.overlays, cache), extra_env=carried)
            else:
                run_env = {**(env or {}), m.cache_env: str(cache)}
        tool_failed: list[str] = []   # why the stack's own tool gave way to the built-in changes, if it did
        base_started = time.monotonic()
        code, out = run_cmd(m.cmd, directory, timeout, base_sandbox, label="mutation baseline run", path_first=path_first, env=run_env, **_hook(before))
        baseline_s = time.monotonic() - base_started
        if sandbox is None:   # in place: whatever the command wrote to the files it was given is undone, as after each change
            for path, text in sources.items():
                (directory / path).write_text(text, encoding="utf-8", newline="")
        if code != 0:
            return MutationResult(False, (
                f"mutation check: `{m.cmd}` fails on the code as it is (exit {code}), so every change would \"fail\" the tests for that reason, "
                "and nothing could be learnt about the tests. Make this command pass on the unchanged code (it is the test stage without coverage, "
                "stopping at the first failure), then the check can say what the tests notice:\n" + _plain(out[-1500:])),
                f"{BASELINE_NOTE} (exit {code})", seconds=time.monotonic() - started)
        if m.tool is not None:   # the stack's own tool, once the tests pass on the code as it is; a tool with no count to read falls back to the changes
            from . import mutation_tool
            if (made := mutation_tool.run_tool(directory, stack=stack, sources=sources, added=added, timeout=timeout, floor=floor, sandbox=sandbox,
                                               path_first=path_first, env=env, fallback=tool_failed.append, **_hook(before))) is not None:
                return made
            if available == 0:
                return _with_warning(mutation_verdict([], 0, floor, m.paths), tool_failed)
        limit = min(timeout, max(MUTANT_FLOOR_S, int(LIMIT_FACTOR * baseline_s) + 1))
        kotlin_tests: list[tuple[str, str]] = []
        if m.language == "kotlin" and "gradle" in m.cmd.lower():
            kt_root = directory / "src" / "test" if (directory / "src" / "test").is_dir() else directory
            for tp in _walk_test_files(kt_root, ("*Test*.kt", "*Spec*.kt"), limit=200):
                try:
                    kotlin_tests.append((str(tp.relative_to(directory)), tp.read_text(encoding="utf-8", errors="replace")))
                except OSError:
                    pass
        drawing_from = time.monotonic()   # the budget is for the changed runs: the run on the code as it is is the same for every suite
        for site in ordered:
            if counted >= m.max or runs >= DRAW_FACTOR * m.max:
                break
            if m.budget_s and time.monotonic() - drawing_from >= m.budget_s and counted >= least:
                budget_hit = True
                break
            mutated = site.apply(sources[site.path])
            if m.language == "python" and not _parses(mutated):
                outcomes.append((site, "invalid"))   # nothing is run: the scanner made text that is not Python
                continue
            runs += 1
            run_m_cmd = m.cmd
            if kotlin_tests:
                filters = kotlin_mutation.related_test_filters(site.path, sources[site.path], kotlin_tests)
                if filters:
                    run_m_cmd = kotlin_mutation.scoped_gradle_cmd(m.cmd, filters)
            code, out = _run_mutant(directory, site.path, mutated, sources[site.path], run_m_cmd, limit, run_sandbox, scratch, path_first, run_env, **_hook(before))
            if code != 0 and run_m_cmd != m.cmd and "No tests found for given includes" in out:
                # the filter named no test: the whole suite says whether the change is noticed
                code, out = _run_mutant(directory, site.path, mutated, sources[site.path], m.cmd, limit, run_sandbox, scratch, path_first, run_env, **_hook(before))
            elif code == 0 and run_m_cmd != m.cmd:   # the tests nearest to the change did not notice it; only the whole suite can say that no test does
                code, out = _run_mutant(directory, site.path, mutated, sources[site.path], m.cmd, limit, run_sandbox, scratch, path_first, run_env, **_hook(before))
            if code == 124 and out.rstrip().endswith(f"timed out after {limit}s"):
                outcome = "noticed" if limit < timeout else "unjudged"
            else:
                outcome = "survived" if code == 0 else "invalid" if invalid_re and invalid_re.search(out) else \
                    "cut" if invalid_re and cut_bytes(out) else "noticed"   # a cut output may have lost the line that says it did not compile: not a change the tests noticed
            counted += outcome not in ("invalid", "unjudged", "cut")
            noticed += outcome == "noticed"
            outcomes.append((site, outcome))
            if counted >= need and 100.0 * noticed + 1e-9 >= floor * cap:
                stopped = counted < cap   # decided green with changes still to count (at `max` the draws end anyway)
                break
    draws_out = runs >= DRAW_FACTOR * m.max and not stopped and not budget_hit and MIN_COUNTED <= counted < least   # the draws ended before `least` changes compiled
    return _with_warning(mutation_verdict(outcomes, available, floor, m.paths, time.monotonic() - started, stopped=stopped, budget_hit=budget_hit,
                                          cap=cap, draws_out=draws_out), tool_failed)


_PRUNE_DIRS = frozenset({
    ".git", ".venv", "venv", "vendor", ".gradle", ".gradle-home", ".kotlin", "build", "node_modules", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache",
})


def _walk_test_files(root: Path, patterns: tuple[str, ...], limit: int = 200) -> list[Path]:
    """Walk `root` pruning dependency/build directories, returning up to `limit` files matching any fnmatch pattern."""
    import fnmatch
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _PRUNE_DIRS)
        for name in sorted(filenames):
            if any(fnmatch.fnmatch(name, pat) for pat in patterns):
                found.append(Path(dirpath) / name)
                if len(found) >= limit:
                    return found
    return found


def check_pbt_gate(directory: Path, language: str) -> pbt.PbtReport:
    """Opt-in property-based testing gate over test files in `directory` (pruning dependency/build dirs)."""
    patterns = {
        "python": ("*test*.py",),
        "go": ("*_test.go",),
        "kotlin": ("*Test*.kt", "*Spec*.kt"),
    }.get((language or "").lower(), ())
    blobs: dict[str, str] = {}
    if patterns:
        for tp in _walk_test_files(directory, patterns, limit=200):
            try:
                blobs[str(tp.relative_to(directory))] = tp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    return pbt.detect_pbt(blobs, language)


def _with_warning(result: MutationResult, warnings: list[str]) -> MutationResult:
    """`result` with the warning (an external mutation tool that failed and gave way to the built-in one) in a field of its own: `shown_note`
    puts it in front of the note for the operator, and the note keeps its start, which `environmental` reads."""
    return dataclasses.replace(result, warning=warnings[0]) if warnings else result


def _run_mutant(directory: Path, path: str, mutated: str, original: str, cmd: str, timeout: int, sandbox: Policy | None, scratch: Path,
                path_first: Path | None, env: Mapping[str, str] | None, before: Callable[[], None] | None = None) -> tuple[int, str]:
    """Run `cmd` with the file `path` of `directory` changed to `mutated`; (exit code, output)."""
    if sandbox is not None:
        copy = scratch / "mutant"
        copy.write_text(mutated, encoding="utf-8", newline="")
        view = dataclasses.replace(sandbox, bind_over=((copy, path),))
        return run_cmd(cmd, directory, timeout, view, label="mutation run", path_first=path_first, env=env, **_hook(before))
    target = directory / path   # no sandbox: the export is this gate's own, the file is changed in place and restored
    target.write_text(mutated, encoding="utf-8", newline="")
    try:
        return run_cmd(cmd, directory, timeout, None, label="mutation run", path_first=path_first, env=env, **_hook(before))
    finally:
        target.write_text(original, encoding="utf-8", newline="")


# ---- the red check: the tests an attempt adds or changes must fail without the attempt's code

RED_OUTCOMES = ("exempt", "tests_only", "no_change", "no_tests", "red", "not_red", "setup_red", "skipped")
RED_FAILS = ("no_tests", "not_red", "setup_red")   # the outcomes that fail the attempt
MAX_RED_PATHS = 10                    # test paths a failure names
NO_TESTS_REASON = "no test was added or changed for this issue: write the failing test first, then the code"
SETUP_RED_REASON = ("the tests cannot be set up without the implementation; the setup must not depend on it (a failed setup is not "
                    "proof that a test fails)")
MAX_SETUP_DETAIL = 1500   # characters of the setup's output a `setup_red` reason shows
NOT_RED_REASON = ("the new or changed tests pass without your implementation, so they do not test this issue: each new test "
                  "must fail before the code exists")
NOT_RED_WAY_OUT = ("If the behaviour a test checks was already built by an earlier issue, the tests are right and the code change is what "
                   "this attempt does not need: keep the tests, take your code change out (leave the code as the last commit has it), "
                   "and the attempt is accepted, because an attempt that changes tests only is not checked this way. If the "
                   "behaviour is not built yet, make each test fail first, then write the code.")


@dataclass(frozen=True)
class RedCheck:
    """What the red check found for one attempt (`outcome` is one of RED_OUTCOMES). `changed`: the test paths the attempt added
    or changed. `red_kind` (only for `red`): "ran" when the tests-only run printed a count (tests that ran and failed or were
    fewer), "no_count" when it did not (tests that could not start, compile, or a setup that failed). `count`: the count that
    run printed, None when there was none. `tree`: the tests-only tree, when one was built. `detail` (only for `setup_red`): the end of
    what the setup, or its verification, said about the tests-only tree, with HEAD's own manifests when the attempt's gave another outcome;
    for `skipped` (a change run whose survey facts do not allow the run: nothing was run, the attempt is not failed) the reason."""
    outcome: str
    changed: tuple[str, ...] = ()
    red_kind: str = ""
    count: int | None = None
    seconds: float = 0.0
    tree: str = ""
    detail: str = ""

    @property
    def failed(self) -> bool:
        return self.outcome in RED_FAILS

    def reason(self) -> str:
        """Why the attempt fails (what the next attempt is told); "" for an outcome that passes."""
        if self.outcome == "no_tests":
            return NO_TESTS_REASON
        if self.outcome == "setup_red":
            return SETUP_RED_REASON + (f":\n{safefs.text(self.detail[-MAX_SETUP_DETAIL:])}" if self.detail.strip() else "")
        if self.outcome != "not_red":
            return ""
        shown = "\n".join(f"- {safefs.text(p)}" for p in self.changed[:MAX_RED_PATHS])
        more = f"\n(and {len(self.changed) - MAX_RED_PATHS} more)" if len(self.changed) > MAX_RED_PATHS else ""
        return f"{NOT_RED_REASON}:\n{shown}{more}\n{NOT_RED_WAY_OUT}"


def split_changes(changes: Iterable[gitops.TreeChange], is_test: re.Pattern, own: Iterable[str] = (),
                  neutral: re.Pattern | None = None
                  ) -> tuple[list[gitops.TreeChange], list[str], list[gitops.TreeChange]]:
    """(the test paths an attempt added or modified, the paths that count as its implementation, the neutral paths it added or
    modified). A path matched by `is_test` that was added, modified (content or mode) or changed in type is a test change; one
    that was deleted is neither. A path matched by `neutral` (the stack's `neutral_paths`: dependency manifests and lock files)
    that is not a test is neither a test nor implementation: an attempt that changes tests and neutral paths only is as good as
    one that changes tests only, and one that changes neutral paths only is as good as one that changes nothing; the ones it
    added or modified are returned, so that the tests-only tree can take them (a deleted one is not carried over). Every other
    path added, modified or deleted is implementation, except Markdown files, paths under `issues/`, `docs/` and
    `.factory/` (the orchestrator's: the contract is pinned, and a run directory inside the workspace keeps its log there), and
    `own` (the stack's pinned files): those are neither."""
    skipped = set(own)
    tests: list[gitops.TreeChange] = []
    implementation: list[str] = []
    neutrals: list[gitops.TreeChange] = []
    for c in changes:
        if c.path in skipped or c.path.endswith(".md"):
            continue
        if is_test.search(c.path):
            if c.status != "D":
                tests.append(c)
        elif neutral is not None and neutral.search(c.path):
            if c.status != "D":
                neutrals.append(c)
        elif not c.path.startswith(("issues/", "docs/", ".factory/")):
            implementation.append(c.path)
    return tests, implementation, neutrals


def red_outcome(kind: str, changed: Sequence[object], implementation: Sequence[str]) -> str | None:
    """The outcome that needs no run, or None when the tests-only tree has to be run: `exempt` for a kind that is not
    checked, `no_change` when neither tests nor code changed, `no_tests` when code changed and no test did, `tests_only`
    when tests changed and no code did."""
    if kind in stacks.KIND_EXEMPT:
        return "exempt"
    if not changed:
        return "no_tests" if implementation else "no_change"
    return None if implementation else "tests_only"


def judge_red(code: int, output: str, stack: stacks.Stack | None, attempt_count: int,
              count_regex: str | None = None) -> tuple[str, str, int | None]:
    """(outcome, red_kind, count) of the stack's test stage run on the tests-only tree (without a stack, a change run's test command, whose count
    is read as the gate reads it: `count_regex` is the contract's `test_count_regex`). It is red when it exits non-zero
    (a timeout is exit code 124) or prints a count below the attempt's own (`attempt_count`) or none at all; it is not red
    when it exits 0 with a count at or above."""
    count = count_tests(output, count_regex) if stack is None else count_with(output, stack.count)
    if code == 0 and count is None and cut_bytes(output):   # exit 0 and a count that cannot be read from a cut output: not proof of a red run, which would let the attempt pass
        return "not_red", "", None
    if code != 0 or count is None or count < attempt_count:
        return "red", "ran" if count is not None else "no_count", count
    return "not_red", "", count


def forbidden_problem(stack: stacks.Stack, entries: Iterable[treecheck.Entry]) -> str:
    """"" when no path of the tree (`entries`: its listing, directories included) matches the stack's `forbidden_paths`; else one
    line per path that does, at most MAX_STACK_FILE_HITS, as `<path> is not allowed in a <stack> build (it would override the
    factory's configuration)`. The stack's own files are the one exception. Pure."""
    pattern = stack.forbidden_re
    if pattern is None:
        return ""
    own = set(stack.file_paths)
    paths = [os.fsdecode(e.path) for e in entries]
    bad = [p for p in paths if p not in own and pattern.search(p)]
    lines = [f"{safefs.text(p)} is not allowed in a {stack.name} build (it would override the factory's configuration)"
             for p in bad[:MAX_STACK_FILE_HITS]]
    if len(bad) > MAX_STACK_FILE_HITS:
        lines.append(f"... and {len(bad) - MAX_STACK_FILE_HITS} more paths")
    return "\n".join(lines)


MAX_MARKER_HITS = 10       # `file: line` entries a marker reason lists, per kind
MAX_STACK_FILE_HITS = 10    # stack files a reason names


def stack_tree_problem(stack: stacks.Stack, entries: Iterable[treecheck.Entry]) -> str:
    """"" when the tree (`entries`: its listing, directories included) holds, for a build with `stack`, no symbolic link, no gitlink
    and no tracked path (anything but a directory) under one of the stack's `setup_outputs`; else one line per such path, at most
    MAX_STACK_FILE_HITS, as `<path>: a <stack> build may not contain links` and `<path> is under <prefix>, which the setup fills`.
    A link is how a file the scans exempt (a Markdown file) or a file the setup writes (under `.venv/`) becomes code the stages
    run, and a tracked path under an output is one the setup then rewrites. Pure."""
    prefixes = [o for o in stack.setup_outputs]
    lines: list[str] = []
    for e in entries:
        path = safefs.text(os.fsdecode(e.path))
        if e.mode in (treecheck.LINK, treecheck.GITLINK):
            lines.append(f"{path}: a {stack.name} build may not contain links")
        if e.mode != treecheck.DIR and (prefix := next((o for o in prefixes if path == o.rstrip("/") or path.startswith(o)), None)):
            lines.append(f"{path} is under {prefix}, which the setup fills")
    if len(lines) > MAX_STACK_FILE_HITS:
        lines[MAX_STACK_FILE_HITS:] = [f"... and {len(lines) - MAX_STACK_FILE_HITS} more paths"]
    return "\n".join(lines)


NO_EARLY_RETURN = "Do not replace a skip with an early return, which makes the test pass without testing anything."
_CONDITIONAL_SKIP = re.compile(r"@?(?:(?:unittest\.skip(?:If|Unless)|pytest\.mark\.skipif)\(([^,]*)|pytest\.importorskip\()")
_SKIP_CALL = re.compile(r"\s*(?:t\.Skip(?:f|Now)?|pytest\.skip)\(")


def _literal(condition: str) -> bool:
    return not re.search(r"[A-Za-z_]", re.sub(r"\"[^\"]*\"|'[^']*'|\b(?:True|False|None|true|false|nil|not|and|or)\b", "", condition))


def _skip_reason(lines: list[str], i: int) -> str:
    """Why the marker on `lines[i]` passes the gate of a change run without a stack, "" when nothing told from the lines lets it."""
    line = lines[i].lstrip()
    if line.startswith(("#", "//", "/*", "*")):
        return "it starts like a comment"
    marks = [_CONDITIONAL_SKIP.match(line, m.start()) for m in SKIP_MARKERS.finditer(line)]   # every marker of the line is a conditional one, not one that a comment or a string names
    firsts = [(m.group(1) or "").strip() for m in marks if m]
    if marks and all(marks) and not any(f and _literal(f[1:-1] if f[0] in "\"'" and f[-1] == f[0] else f) for f in firsts):
        return "it names a conditional skip"
    above = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip()), "")
    if _SKIP_CALL.match(lines[i]) and above.lstrip().startswith("if ") and len(above) - len(above.lstrip()) < len(lines[i]) - len(line):
        if not _literal(re.split(r"\s(?:#|//)", above.lstrip()[3:])[0].rstrip(" {:").split(";")[-1]):
            return "it is under an `if`"
    return ""


def change_skips(files: Iterable[tuple[str, list[str], list[int], list[str]]]) -> list[tuple[str, int, list[tuple[int, str]], int, str]]:
    """Every added line with a skip marker in `files` (`gitops.added_at`), for a change run without a stack: (file, line number, the file's
    lines as (number, text), the marker's place among them, why the gate lets it through or "" when it does not). This one decides both what
    the gate refuses and what the code review is shown. A line is also cut wherever `str.splitlines` cuts it, so that code after a lone CR
    is not taken for part of a comment."""
    found = []
    for path, lines, added, removed in files:
        if path.endswith(".md"):
            continue
        parts = [(n, part) for n, line in enumerate(lines, 1) for part in line.splitlines() or [""]]
        texts = [part for _, part in parts]
        gone = collections.Counter(" ".join(part.split()) for line in removed for part in line.splitlines())
        new = set(added)
        for i, (number, part) in enumerate(parts):
            if number not in new or not SHOWN_SKIPS.search(part):
                continue
            moved = gone[folded := " ".join(part.split())] > 0
            if moved:
                gone[folded] -= 1
            if not SKIP_MARKERS.search(part):
                why = SOFT
            else:
                why = "an equal line was removed from this file" if moved else _skip_reason(texts, i)
            found.append((path, number, parts, i, why))
    return found


def marker_problem(added: Iterable[tuple[str, str]], stack: stacks.Stack | None) -> str:
    """Why the lines in `added` ((file, line) pairs a tree adds to HEAD's) are refused, "" when they are not: a skip/xfail
    marker (`SKIP_MARKERS`, and the stack's `skip_markers`) or, with a stack, a suppression marker (its `suppress_markers`: a
    comment that silences a check). A Markdown file is never looked at, and neither is a stack's own file (it is pinned).
    With no stack the reason is what it has always been, and a file that was not read (`gitops.Unscanned`) is not a reason (it never
    was: an unreadable file was a diff with no added lines). Pure."""
    added = list(added)
    exempt = stack.file_paths if stack else ()
    fold = stack is not None
    skips = skip_hits(added, stack, exempt) if stack is not None else marker_hits(added, SKIP_MARKERS, exempt, fold)
    parts = []
    if skips:
        parts.append("new skip/xfail markers added:\n" + "\n".join(skips[:MAX_MARKER_HITS]) + "\n" + NO_EARLY_RETURN)
    if stack and (silenced := marker_hits(added, stack.suppress_re, exempt, fold)):
        parts.append("new suppression markers added (an inline comment that silences a check; fix what it silences "
                     "instead):\n" + "\n".join(silenced[:MAX_MARKER_HITS]))
    if stack is not None and (unread := unscanned_files(added, exempt)):
        parts.append(f"files too large to be scanned for markers (over {gitops.MAX_SCAN_BYTES // (1024 * 1024)} MiB; split or "
                     "shrink them):\n" + "\n".join(safefs.text(f) for f in unread[:MAX_MARKER_HITS]))
    return "\n".join(parts)


def skip_hits(added: Iterable[tuple[str, str]], stack: stacks.Stack, exempt: Iterable[str] = ()) -> list[str]:
    """`file: line` for each added line that counts as a skip marker in a build with `stack`: the factory's own `SKIP_MARKERS` and the
    stack's `skip_markers` on every line, and the stack's `test_markers` on the lines of the files its `test_paths` names (the ways a
    test file changes what the runner reports, which in a source file are somebody's honest code: `sys.exit(main())`), each line listed
    once, in the order the patterns are tried. Lines are NFKC-folded (`marker_hits`). Pure."""
    added = list(added)
    hits = marker_hits(added, SKIP_MARKERS, exempt, True) + marker_hits(added, stack.skip_re, exempt, True)
    if stack.test_re is not None:
        hits += marker_hits([(f, l) for f, l in added if stack.is_test(f)], stack.test_re, exempt, True)
    return list(dict.fromkeys(hits))


def unscanned_files(added: Iterable[tuple[str, str]], exempt: Iterable[str] = ()) -> list[str]:
    """The files `added` reports as too large to read (`gitops.Unscanned`), each once, in order; a Markdown file and a path
    in `exempt` are not looked at (as in `marker_hits`)."""
    skipped = set(exempt)
    return list(dict.fromkeys(f for f, l in added if isinstance(l, gitops.Unscanned) and not f.endswith(".md") and f not in skipped))


def stack_file_problems(stack: stacks.Stack, ids: Mapping[str, str], found: Mapping[str, tuple[int, str]]) -> str:
    """"" when every file of `stack` is in the tree with the bytes (git blob id, `ids`: the ids the run was pinned to) and
    the mode (regular, executable or not as the factory's file is) it was pinned to; else one line per file that is not, at
    most MAX_STACK_FILE_HITS. `found`: {path: (git mode, blob id)} of the tree's entries (`gitops.tree_blob_ids`). Pure."""
    executable = {f.path: f.executable for f in stack.files}
    bad = [p for p, oid in ids.items() if found.get(p) != (treecheck.EXEC if executable.get(p) else treecheck.REG, oid)]
    lines = [f"stack file {safefs.text(p)} was changed or removed (it is the factory's: restore it with `git show HEAD:{safefs.text(p)}`)"
             for p in bad[:MAX_STACK_FILE_HITS]]
    if len(bad) > MAX_STACK_FILE_HITS:
        lines.append(f"... and {len(bad) - MAX_STACK_FILE_HITS} more stack files")
    return "\n".join(lines)


def marker_hits(added: Iterable[tuple[str, str]], pattern: re.Pattern | None, exempt: Iterable[str] = (), fold: bool = False) -> list[str]:
    """`file: line` for each added line that `pattern` matches, in the order given. A Markdown file and a path in `exempt`
    (the stack's own files, which are pinned) are not looked at. `fold`: the pattern looks at the line NFKC-normalised, as Python reads an
    identifier (`@pytest.mark.ｓkip` is a skip); the line shown is the one written, cleaned with `safefs.text` (a build with a stack: `fold`;
    without one it is shown as it was before stacks existed)."""
    skipped = set(exempt)
    if pattern is None:
        return []
    clean = safefs.text if fold else str
    return [clean(f"{f}: {l.strip()}") for f, l in added
            if not isinstance(l, gitops.Unscanned) and not f.endswith(".md") and f not in skipped
            and pattern.search(unicodedata.normalize("NFKC", l) if fold else l)]


# ---- frozen tests: a test an earlier issue committed does not disappear, shrink or fail unless a planner allowed it

IDS_VERSION = "v1"
MAX_IDS_BYTES = 4 * 1024 * 1024   # the decoded payload of an id line
MAX_IDS_LINE = 8 * 1024 * 1024    # the line itself (base64 of the compressed payload)
MAX_IDS = 20_000                  # ids (passed and failed) one line may name
MAX_ID_CHARS = 300                # characters of one id
MAX_CASES = 10_000_000            # cases one id may claim
MAX_FROZEN_SHOWN = 10             # entries of one list a red message shows
NO_IDS_LINE = "the test-id line was printed 0 times"   # what `parse_ids` says of an output with no id line (the backward run reads it as "none ran")


class ParsedIds(NamedTuple):
    """What a test stage's id line says: `passed` ({id: number of cases}, None when there is no usable line), `failed` (ids that ran and failed),
    `problem` ("" when the line was read; else why it was not: printed N times, not base64 of zlib of JSON, over a limit, not what it should be),
    `errored` and `raised` (the failed ids whose failure was not an assertion of the test's own: `errored`, an error in a fixture's setup or teardown;
    `raised`, an exception of another kind in the test's call; a runner that cannot tell leaves them out). Only the backward run reads them: such a test
    did not run as the old support code meant it to.)"""
    passed: dict[str, int] | None
    failed: tuple[str, ...]
    problem: str
    errored: tuple[str, ...] = ()
    raised: tuple[str, ...] = ()


def ids_matches(output: str, ids: stacks.Ids) -> list[str]:
    """The payloads (the capture group) of every line of `output` the stage's id pattern matches, in order."""
    return re.findall(ids.pattern, output, flags=re.MULTILINE)


def strip_ids(output: str, ids: stacks.Ids) -> str:
    """`output` without the lines the id pattern matches (the id line is for the factory: a session never reads it, and it is long)."""
    pattern = re.compile(ids.pattern, re.MULTILINE)
    lines = output.split("\n")
    kept = [l for l in lines if not pattern.search(l)]
    return output if len(kept) == len(lines) else "\n".join(kept)


def _ids_payload(text: str) -> tuple[dict[str, int], tuple[str, ...], tuple[str, ...], tuple[str, ...]] | str:
    """The ids of one payload (the text after `FACTORY-TEST-IDS v1 `: base64 of zlib of JSON `{"passed": {id: cases}, "failed": [id]}` and, from a
    runner that can tell, `"errored": [id]` and `"raised": [id]`: the failed ids that did not fail an assertion), or why it is not one. The decoded size, the number of
    ids, the length of an id and the number of cases are bounded."""
    if len(text) > MAX_IDS_LINE:
        return f"the test-id line is longer than {MAX_IDS_LINE // (1024 * 1024)} MB"
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
        inflater = zlib.decompressobj()
        data = inflater.decompress(raw, MAX_IDS_BYTES + 1)
    except (binascii.Error, UnicodeEncodeError, zlib.error):
        return "the test-id line is not base64 of zlib-compressed JSON"
    if len(data) > MAX_IDS_BYTES or inflater.unconsumed_tail:
        return f"the test-id payload is larger than {MAX_IDS_BYTES // (1024 * 1024)} MB"
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return "the test-id payload is not JSON"
    if not isinstance(doc, dict) or not isinstance(doc.get("passed"), dict) or not isinstance(doc.get("failed"), list):
        return 'the test-id payload is not {"passed": {id: cases}, "failed": [id]}'
    passed, failed = doc["passed"], doc["failed"]
    errored, raised = doc.get("errored", []), doc.get("raised", [])
    if not isinstance(errored, list) or not isinstance(raised, list):
        return 'the test-id payload is not {"passed": {id: cases}, "failed": [id]}'
    if len(passed) + len(failed) + len(errored) + len(raised) > MAX_IDS:
        return f"the test-id payload names more than {MAX_IDS} ids"
    for name in (*passed, *failed, *errored, *raised):
        if not isinstance(name, str) or not name or len(name) > MAX_ID_CHARS or not name.isprintable():
            return f"the test-id payload has an id that is not a printable string of 1 to {MAX_ID_CHARS} characters"
    if any(type(n) is not int or not 1 <= n <= MAX_CASES for n in passed.values()):
        return "the test-id payload has a number of cases that is not a whole number from 1 up"
    failed = tuple(dict.fromkeys(failed))
    errored = tuple(i for i in dict.fromkeys(errored) if i in failed)   # an error is a kind of failure: an id that is not failed is not errored
    raised = tuple(i for i in dict.fromkeys(raised) if i in failed)
    return {i: n for i, n in passed.items() if i not in failed}, failed, errored, raised   # an id that failed is failed, whatever else it did


def parse_ids(output: str, ids: stacks.Ids) -> ParsedIds:
    """The ids the test stage printed in `output`. The line must be there exactly once: no line is `the test-id line was printed 0 times`, and a
    second one (a test that forged its own, which could not take the real one away) is `printed 2 times`: the same rule as a count of
    mode `one`. A line that cannot be decoded, or that breaks a limit, is a problem too. Pure."""
    if more := IDS_OVER_RE.search(output):
        return ParsedIds(None, (), f"more than {more.group(1)} lines begin with FACTORY-TEST-IDS: the stage must print it exactly once")
    if cut_bytes(output) and not ids.pattern.startswith("^" + IDS_MARK.decode()):   # only a line that begins with the mark is kept from the part that was cut
        return ParsedIds(None, (), cut_reason(output, "the test-id line cannot be told from it (its pattern does not begin with FACTORY-TEST-IDS)"))
    hits = ids_matches(output, ids)
    if len(hits) != 1:
        return ParsedIds(None, (), f"the test-id line was printed {len(hits)} times: the stage must print it exactly once")   # begins NO_IDS_LINE for 0
    got = _ids_payload(hits[0])
    if isinstance(got, str):
        return ParsedIds(None, (), got)
    return ParsedIds(got[0], got[1], "", got[2], got[3])


def issue_key(name: str) -> str:
    """The identity of an issue for provenance and `revises`: its number without leading zeros (`001-load.md`, `001`, `1` are all `1`), or the
    lower-cased word (`scaffold`) when it has no number. Everything that compares two issues compares their keys."""
    text = str(name).strip()
    m = re.match(r"(\d{1,6})(?:-|\.md$|$)", text)
    return str(int(m.group(1))) if m else text.lower()


def leaf_of(test_id: str) -> str:
    """The name of the test in an id: the part after the last `::` and after the last `.` (a Kotlin class and its method)."""
    return test_id.rsplit("::", 1)[-1].rsplit(".", 1)[-1]


def file_of(test_id: str) -> str:
    """The file an id says its test is declared in (the part before the first `::`)."""
    return test_id.split("::", 1)[0]


class Judged(NamedTuple):
    """What `frozen_judge` found. `missing`: (id, from) of the frozen tests that no longer run and may not go; `fewer`: (id, cases before,
    cases now); `moved`: (old id, new id), tests that reappear under another id with the same name (they keep their provenance);
    `retired`: (id, from) of the frozen tests that are gone and that the issue may retire."""
    missing: tuple[tuple[str, str], ...]
    fewer: tuple[tuple[str, int, int], ...]
    moved: tuple[tuple[str, str], ...]
    retired: tuple[tuple[str, str], ...]


def _cases(entry: object) -> int:
    n = entry.get("cases") if isinstance(entry, Mapping) else None
    return n if type(n) is int and n >= 1 else 1


def _from(entry: object) -> str:
    f = entry.get("from") if isinstance(entry, Mapping) else None
    return f if isinstance(f, str) and f else "?"


def revisable(frozen: Mapping[str, Mapping], issue: str, revises: Iterable[str]) -> set[str]:
    """The frozen ids the issue `issue` may change: the ones whose provenance is that issue itself, an issue its `revises` names, or the scaffold.
    The scaffold's tests (a walking skeleton's placeholders, written before any issue and before any criterion was claimed) hold no issue's criteria,
    so every issue may change them: the frozen tests are there to stop an implementer weakening what an earlier issue's criteria rest on. What
    still applies to them is the count rule (the number of tests never drops) and the review, which is shown every edit of a test file.
    Nothing else is allowed: the implementer declares nothing."""
    allowed = {issue_key(issue), "scaffold", *(issue_key(r) for r in revises)}
    return {i for i, entry in frozen.items() if issue_key(_from(entry)) in allowed}


DYNAMIC_LEAF = "[dynamic]"   # the leaf of a Kotlin class's dynamic tests (`stacks/kotlin/files/gradle/test_ids.py`: no function names them)


def _base(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _container(test_id: str) -> str:
    """The file and class of an id: the id without its leaf (`a.py::TestX`, `A.kt::EventTest`; a file alone for a Go test or a module-level function)."""
    leaf = leaf_of(test_id)
    return test_id[:-len(leaf)].rstrip(":.") if test_id.endswith(leaf) else test_id


def frozen_judge(frozen: Mapping[str, Mapping], now: Mapping[str, int], issue: str, revises: Iterable[str] = ()) -> Judged:
    """Hold the ids a green attempt ran (`now`: {id: cases}) against the frozen ones (`frozen`: {id: {"from": the issue whose commit first
    made it pass, "cases": n}}) for the issue `issue` whose planner-written `revises` is given.

    A frozen id that is not in `now` is *moved* when exactly one new id (one that is not frozen) has the same test name and exactly one missing
    id has it (several of each: paired by the name of the file when that is unique); a move keeps the provenance and may not lose cases. A new id
    (or a new container) is the target of at most one move: two frozen tests that collapse into one are not both "moved" (the other is missing or
    retired). The shared leaf of a Kotlin class's dynamic tests (`[dynamic]`) is no name: it follows the other tests of its class to their new
    class and moves nowhere else. A frozen id
    that is neither there nor moved is *retired* when the issue may revise it (its own, or one its `revises` names) and *missing* otherwise. An id
    that has fewer cases than before is *fewer* unless the issue may revise it. Everything in `now` passed (the gate that precedes this says so).
    Pure."""
    allowed = revisable(frozen, issue, revises)
    new_by_leaf: dict[str, list[str]] = {}
    gone_by_leaf: dict[str, list[str]] = {}
    for i in now:
        if i not in frozen and leaf_of(i) != DYNAMIC_LEAF:
            new_by_leaf.setdefault(leaf_of(i), []).append(i)
    for i in frozen:
        if i not in now and leaf_of(i) != DYNAMIC_LEAF:
            gone_by_leaf.setdefault(leaf_of(i), []).append(i)
    moves: dict[str, str] = {}
    for leaf, olds in gone_by_leaf.items():
        news = new_by_leaf.get(leaf, [])
        if len(olds) == 1 and len(news) == 1:
            moves[olds[0]] = news[0]
        elif len(olds) == len(news) > 1:   # the same name declared in several files, moved together: paired by the name of the file, when that is unique
            for i in olds:
                same_old = [o for o in olds if _base(file_of(o)) == _base(file_of(i))]
                same_new = [n for n in news if _base(file_of(n)) == _base(file_of(i))]
                if len(same_old) == 1 and len(same_new) == 1:
                    moves[i] = same_new[0]
    # a whole class or file that moved or was renamed, whose tests share their names with others (`test_valid` in several classes): the leaf says nothing,
    # but the set of names does. Every test still unmatched under one container (`file::Class`) has the same name under exactly one new container.
    taken = set(moves.values())
    left: dict[str, dict[str, str]] = {}
    for i in frozen:
        if i not in now and i not in moves and leaf_of(i) != DYNAMIC_LEAF:
            left.setdefault(_container(i), {}).setdefault(leaf_of(i), i)
    fresh: dict[str, dict[str, str]] = {}
    for i in now:
        if i not in frozen and i not in taken and leaf_of(i) != DYNAMIC_LEAF:
            fresh.setdefault(_container(i), {}).setdefault(leaf_of(i), i)
    picks: dict[str, str] = {}
    for old, names in sorted(left.items()):
        fits = [c for c, there in fresh.items() if set(names) <= set(there)]
        if len(fits) == 1:
            picks[old] = fits[0]
    for old, target in picks.items():
        if list(picks.values()).count(target) == 1:   # a new container that two old ones fit is the target of neither
            for leaf, i in left[old].items():
                moves[i] = fresh[target][leaf]
    for i in sorted(frozen):   # the dynamic tests of a class go where the rest of the class went, when it all went to one place
        if i in now or i in moves or leaf_of(i) != DYNAMIC_LEAF:
            continue
        targets = {_container(moves[j]) for j in moves if _container(j) == _container(i)}
        there = [n for n in now if n not in frozen and leaf_of(n) == DYNAMIC_LEAF and _container(n) in targets and n not in moves.values()]
        if len(targets) == 1 and len(there) == 1:
            moves[i] = there[0]
    missing: list[tuple[str, str]] = []
    retired: list[tuple[str, str]] = []
    fewer: list[tuple[str, int, int]] = []
    for i in sorted(frozen):
        entry = frozen[i]
        here = now.get(i) if i in now else now.get(moves[i]) if i in moves else None
        if here is not None:
            if here < _cases(entry) and i not in allowed:
                fewer.append((i, _cases(entry), here))
        elif i in allowed:
            retired.append((i, _from(entry)))
        else:
            missing.append((i, _from(entry)))
    return Judged(tuple(missing), tuple(fewer), tuple(sorted(moves.items())), tuple(retired))


def frozen_update(frozen: Mapping[str, Mapping] | None, now: Mapping[str, int], issue: str, revises: Iterable[str] = ()) -> dict[str, dict]:
    """The frozen ids after a commit of the attempt that ran `now` as issue `issue` (the provenance a new id gets: its file name, or `scaffold`):
    every id that ran with the cases it ran with, an old one keeping its provenance, a moved one the provenance of the id it replaces, a new one
    the issue's. A retired id is simply not there any more. Without a baseline (`frozen` None) every id is the issue's. Pure."""
    carried = {new: _from(frozen[old]) for old, new in frozen_judge(frozen, now, issue, revises).moved} if frozen else {}
    out: dict[str, dict] = {}
    for i, n in now.items():
        src = _from(frozen[i]) if frozen and i in frozen else carried.get(i, issue)
        out[i] = {"from": src, "cases": n}
    return out


UNVERIFIED = ("support", "inconclusive")   # the outcomes of a backward run that could not settle every old test: committed, but never free (`nodes.frozen_checked`)
MAX_UNVERIFIED_IDS = 10                    # ids of one unverified case that are kept and shown
MAX_UNVERIFIED_FILES = 20                  # files of one case that are kept and shown
MAX_BACKWARD_TAIL = 3000                   # characters of the runner's own failure text a red backward run carries (a gate's `output_tail`)


@dataclass(frozen=True)
class FrozenCheck:
    """What the check of the frozen tests found for one attempt. `outcome`: `first` (nothing was recorded before: no judgement), `ok`, `red`, or one of
    UNVERIFIED: the backward run could not settle every old test (`support`: the old tests pass only with the attempt's own version of the support files
    (a fake, a `conftest.py`, a helper, a contract package) and not with the last commit's; `inconclusive`: an old test did not run at all against the new
    code). The lists are `Judged`'s; `broken`: (id, from) of the old tests that failed on the attempt's code; `backward`: `none` (no run was needed),
    `ran`, `no_ids` (it ran and printed none of the tests that were asked for); `runs`: how many times the test stage ran for it (at most two);
    `problem`: why the id line or the run cannot be believed; `note`: what an unverified run says; `unverified`: the ids that could not be settled (at
    most MAX_UNVERIFIED_IDS) of `unverified_count`; `files`: the test-side files the attempt changed; `tail`: the runner's own failure text of a red
    backward run; `edited` (of `edited_count`): the test files the attempt modified that declare tests of another issue it may not revise (the old tests still
    pass on the new code: the review is shown the change, F3); `origins`: the issues that froze the ids that could not be settled; `issue` and `revises`:
    who the attempt is and what its planner allowed, which is what `nodes.commit_green` records the new ids with; `rebuilt`: there was no usable record, so
    one was made from HEAD (`nodes.frozen_rebuild`) before this attempt was judged against it."""
    outcome: str
    frozen: int = 0
    missing: tuple[tuple[str, str], ...] = ()
    fewer: tuple[tuple[str, int, int], ...] = ()
    broken: tuple[tuple[str, str], ...] = ()
    moved: tuple[tuple[str, str], ...] = ()
    retired: tuple[tuple[str, str], ...] = ()
    backward: str = "none"
    seconds: float = 0.0
    problem: str = ""
    note: str = ""
    issue: str = ""
    revises: tuple[str, ...] = ()
    runs: int = 0
    unverified: tuple[str, ...] = ()
    unverified_count: int = 0
    files: tuple[str, ...] = ()
    tail: str = ""
    edited: tuple[str, ...] = ()
    edited_count: int = 0
    origins: tuple[str, ...] = ()
    rebuilt: bool = False

    @property
    def failed(self) -> bool:
        return self.outcome == "red"

    @property
    def is_unverified(self) -> bool:
        return self.outcome in UNVERIFIED

    def reason(self) -> str:
        """Why the attempt fails (what the next attempt is told); "" for an outcome that passes."""
        if self.outcome != "red":
            return ""
        if self.problem:
            return f"frozen tests: {safefs.text(self.problem)}"
        out = ["frozen tests: this attempt removes or weakens tests that earlier issues committed, and this issue may not change them."]

        def section(title: str, rows: Sequence[str]) -> None:
            if rows:
                out.append(f"  {title}")
                out.extend(f"    - {r}" for r in rows[:MAX_FROZEN_SHOWN])
                if len(rows) > MAX_FROZEN_SHOWN:
                    out.append(f"    ... and {len(rows) - MAX_FROZEN_SHOWN} more")
        section("no longer run or no longer passing:", [f"{_plain(i)}   ({_origin(f)})" for i, f in self.missing])
        section("fewer cases than before:", [f"{_plain(i)}   ({before} before, {now} now)" for i, before, now in self.fewer])
        section("fail on your code as the commit before this attempt had them:", [f"{_plain(i)}   ({_origin(f)})" for i, f in self.broken])
        out.append("A test an earlier issue committed is part of the specification, and its name is how the factory knows it: a test that is renamed, split\n"
                   "or merged is a test that was removed, and a new test beside it does not stand in for it. Keep each earlier test under its name\n"
                   "(moving it to another file is fine) and make the code pass it as it was written, with the earlier support code (fakes, fixtures,\n"
                   "helpers) as it was. You may add tests and cases, and change a test's body only to make it stricter. If this issue really changes what\n"
                   "such a test expects, this issue has no `revises:` entry for the issue that committed it: report a spec conflict (the `conflict` field)\n"
                   "instead of changing the test.")
        return "\n".join(out)

    def lines(self) -> list[str]:
        """What the review is told of this attempt once it is committed, besides the section of its unverified cases (`nodes.frozen_cases`): each
        retirement and each move."""
        shown = [f"retired {_plain(i)} (from {_origin_short(f)}; revises: {', '.join(self.revises) or 'none'})" for i, f in self.retired]
        shown += [f"moved {_plain(old)} to {_plain(new)}" for old, new in self.moved]
        return shown


BASE_ORIGIN = "base"   # the provenance of a test the project had before a change run began: an issue whose `revises` names it (`base`) may change it
UNKNOWN_ORIGIN = "unknown"   # the provenance of a test recorded from HEAD instead of from its commit: no `revises` can name it, so no issue may change it


def _origin(source: str) -> str:
    if source == UNKNOWN_ORIGIN:
        return "recorded from the commit as it was; no issue may change it"
    return "from the scaffold" if issue_key(source) == "scaffold" else f"from issue {_plain(source)}"


def _origin_short(source: str) -> str:
    return "the scaffold" if issue_key(source) == "scaffold" else _plain(source)


# ---- frozen tests, the backward run: the last commit's whole test side must still pass on the attempt's code

class Plan(NamedTuple):
    """What the first step of the backward run builds. `restore`: the test-side files the attempt modified or deleted that HEAD has, set as HEAD had them;
    `remove`: the test-side files the attempt added, taken out (the file a moved test went to among them: HEAD's file declares the test again, and two
    declarations of one test do not compile in Go or Kotlin); `asked`: every frozen id the issue may not revise, which HEAD's tests must still pass;
    `needed`: whether a run is needed at all; `strict`: no frozen test may be revised, so the hybrid has no test of the attempt's and the whole stage
    must be green."""
    restore: tuple[str, ...]
    remove: tuple[str, ...]
    asked: tuple[str, ...]
    needed: bool
    strict: bool

    @property
    def paths(self) -> tuple[str, ...]:
        return (*self.restore, *self.remove)


def backward_plan(changed: Iterable[tuple[str, str]], frozen: Mapping[str, Mapping], authorized: Iterable[str], now: Mapping[str, int],
                  moves: Iterable[tuple[str, str]] = ()) -> Plan:
    """The first step of the backward run. `changed`: (path, git status `A`, `M`, `D` or `T`) of every test-side file (the stack's `test_paths`) the
    attempt differs from HEAD in; `authorized`: the frozen ids the issue may revise; `now`: the ids the attempt ran; `moves`: (old id, new id) pairs of
    `frozen_judge`. The hybrid tree is the attempt's tree with every test-side file as HEAD has it (a file the attempt added is taken out), except a file
    that the issue may change: one that declares frozen tests and only revisable ones (the issue's own, or an issue it `revises`), which keeps the attempt's
    version. The run is needed when the attempt modified or deleted a test-side file that is not so, or added one that declares none of the ids it ran (a
    support file: a `conftest.py`, a helper, data, a resource); an attempt that only adds files that declare tests runs nothing. Pure."""
    allowed = set(authorized)
    status = dict(changed)
    declared: dict[str, list[str]] = {}
    for i in frozen:
        declared.setdefault(file_of(i), []).append(i)
    forced = {file_of(new) for old, new in moves if old not in allowed}   # where a test that may not move went: HEAD's file declares it again

    def own(path: str) -> bool:
        ids = declared.get(path)
        return bool(ids) and path not in forced and all(i in allowed for i in ids)

    restore = tuple(p for p in sorted(status) if status[p] != "A" and not own(p))
    remove = tuple(p for p in sorted(status) if status[p] == "A")
    ran_in = {file_of(i) for i in now}
    support_added = [p for p in remove if p not in ran_in]
    asked = tuple(sorted(i for i in frozen if i not in allowed))
    return Plan(restore, remove, asked, bool(asked) and bool(restore or support_added), not (allowed & set(frozen)))


def step_two_paths(changed: Iterable[tuple[str, str]], unsettled: Iterable[str], authorized: Iterable[str], moves: Iterable[tuple[str, str]] = ()) -> tuple[str, ...]:
    """The files the second step puts back as HEAD had them (or takes out, when the attempt added them): the files the attempt changed that declare an old
    test the first step could not settle, and the files those tests were moved to. The attempt's support files stay. Pure."""
    allowed = set(authorized)
    status = dict(changed)
    files = {file_of(i) for i in unsettled}
    paths = [p for p in sorted(status) if status[p] != "A" and p in files]
    for old, new in moves:
        dest = file_of(new)
        if old not in allowed and file_of(old) in paths and dest in status and dest not in paths:
            paths.append(dest)
    return tuple(paths)


def failure_names(output: str, ids: stacks.Ids) -> list[str]:
    """The tests the runner's own output names as failing (the capture group of the stage's `ids.failed` pattern over the output, the id line left out)."""
    if ids.failed is None:
        return []
    return re.findall(ids.failed, strip_ids(output, ids), flags=re.MULTILINE)


def names_id(printed: str, test_id: str) -> bool:
    """Whether a name the runner printed for a failing test is the id, or the id and the parametrisation of one case (`tests/test_a.py::test_x[1-2]`)."""
    return printed == test_id or printed.startswith(test_id + "[")


class Read(NamedTuple):
    """What one run of the backward run says. `status`: {asked id: `passed`, `broken` (it failed on the attempt's code) or `unsettled` (it did not run, or
    failed in a way that says the old support code does not fit)}; `problem`: why the run cannot be believed (red; `status` is then empty); `note`: why
    ids are unsettled; `ran`: whether any asked id ran."""
    status: dict[str, str]
    problem: str = ""
    note: str = ""
    ran: bool = False


def killed(code: int) -> bool:
    """Whether the stage ended by the time limit (exit 124, `gate.run_cmd`) or by a signal (a status of 128 and more, or a negative one)."""
    return code == 124 or code >= 128 or code < 0


def read_run(asked: Sequence[str], printed: ParsedIds, code: int, output: str, stack: stacks.Stack, *, strict: bool = False, first: bool = True) -> Read:
    """What a run of the test stage in a hybrid tree says of the `asked` ids, judged as a stage and not by its id line alone.

    An id is `passed` only when the id line says so, the runner's own output names no failure for it (`ids.failed`), and the run was not ended by a
    signal or the time limit; an id line that calls passed what the runner printed as failing is a lie (red). In a `strict` run, one with no test of the
    attempt in it and none the issue may revise, the whole stage has to be what the forward gate wants (exit status 0, no refused output, a count): a
    stage that failed while its id line names no failing test and every asked id passed is red too. An id that failed is `broken`, except where the run
    says the failure is not the old expectation's: an error in a fixture or a teardown (`errored`), and in the first step also an exception that is not an
    assertion (`raised`): those are `unsettled`, as an id that did not run is. Pure."""
    if printed.passed is None:
        if printed.problem.startswith(NO_IDS_LINE):
            return Read({i: "unsettled" for i in asked}, note="the old tests printed no test ids: they did not compile or start against the new code")
        return Read({}, printed.problem)
    if killed(code):
        return Read({i: "unsettled" for i in asked}, note="the run of the old tests was ended by the time limit or a signal")
    failed, errored, raised = set(printed.failed), set(printed.errored), set(printed.raised)
    named = failure_names(output, stack.ids) if stack.ids is not None else []
    status: dict[str, str] = {}
    for i in asked:
        if i in failed:
            soft = i in errored or (first and i in raised)
            status[i] = "unsettled" if soft else "broken"
        elif i in printed.passed:
            if stack.ids is not None and stack.ids.failed is not None and (why := cut_reason(output, "the runner's own failure lines cannot be checked against the test-id line")):
                return Read({}, why)   # a failure it printed may be in the part that was cut: the id line cannot be believed alone
            if any(names_id(n, i) for n in named):
                return Read({}, f"the runner printed a failure for {_plain(i)} that the test-id line calls passed: the line cannot be believed")
            status[i] = "passed"
        else:
            status[i] = "unsettled"
    if strict and all(v == "passed" for v in status.values()) and not failed:
        why = stage_problem(code, output, stack)
        if why:
            return Read({}, f"the old tests, run on your code as the commit before this attempt had them, passed by their test-id line but the stage is not "
                            f"sound: {why}")
    ran = any(v != "unsettled" for v in status.values())
    unsettled = [i for i, v in status.items() if v == "unsettled"]
    note = ""
    if unsettled:
        unrun = [i for i in unsettled if i not in failed]
        note = (f"{len(unrun)} of {len(asked)} old tests did not run against the new code" if unrun else "")
        if len(unsettled) > len(unrun):
            note += ("; " if note else "") + f"{len(unsettled) - len(unrun)} failed in a way that is not an assertion (an error in a fixture, an exception the old support code did not expect)"
    return Read(status, note=note, ran=ran)


def stage_problem(code: int, output: str, stack: stacks.Stack) -> str:
    """Why the stack's test stage, run as the forward gate runs it, is not sound: it exited non-zero (or was ended), printed an outcome the stack refuses, or
    printed no test count (or none above zero). "" when it is. Pure."""
    if killed(code):
        return f"it was ended (exit {code})"
    if code != 0:
        return f"it exited {code}"
    stage = stack.test_stage
    clean = strip_ids(output, stage.ids) if stage.ids is not None else output
    if stage.refuse and not refusals_on_count_line(stage.refuse, stack.count) and (why := cut_reason(clean, "an outcome the stack refuses cannot be ruled out")):
        return why
    if refused := refused_lines(clean, stage.refuse):
        return "it printed an outcome the stack refuses: " + refused
    count = count_with(clean, stack.count) if stack.count is not None else 1
    if count is None and (why := cut_reason(clean, "the tests cannot be counted from its lines")):
        return why
    if count is None or count == 0:
        return "it printed no test count" if count is None else "zero tests ran"
    return ""


class Backward(NamedTuple):
    """What the backward run found. `outcome`: `ok`, `red`, or an UNVERIFIED one; `backward`: `none` (no run), `ran` or `no_ids` (none of the tests asked
    for ran); `runs`: the runs of the test stage made (at most two); `broken`: (id, from) of the old tests that failed; `problem`: why a run cannot be
    believed (red); `note`: why ids are unsettled; `unverified`: the ids that were not settled (`support` or `inconclusive`); `tail`: the runner's failure text
    of a red run; `files`: the test-side files the attempt changed."""
    outcome: str
    backward: str
    broken: tuple[tuple[str, str], ...] = ()
    problem: str = ""
    note: str = ""
    runs: int = 0
    unverified: tuple[str, ...] = ()
    tail: str = ""
    files: tuple[str, ...] = ()


def settle(frozen: Mapping[str, Mapping], first: Read, second: Read | None, unsettled: Sequence[str], rerun: Sequence[str], runs: int, tail: str = "") -> Backward:
    """The verdict of the two steps. `first`: what the first step said of every asked id; `unsettled`: the ids it could not settle; `rerun`: those among
    them whose file the second step put back (`second`: what that run said of them; `None` when no second run was made, because the files were the same
    as in the first step: then the first step's answer stands, or when none had changed). An id that passes only in the second step passes only with the
    attempt's support files: `support`. One that fails there is `broken` (red). One that did not run is `inconclusive`. An unsettled id whose file the attempt
    did not change is the forward gate's, which passed: `support`. Pure."""
    broken = [i for i, v in first.status.items() if v == "broken"]
    if second is not None:
        broken += [i for i in rerun if second.status.get(i) == "broken"]
    if broken:
        return Backward("red", "ran", tuple((i, _from(frozen.get(i))) for i in dict.fromkeys(broken)), runs=runs, tail=tail)
    support, inconclusive = [], []
    for i in unsettled:
        if i not in rerun:
            support.append(i)
        else:
            said = (second or first).status.get(i, "unsettled")
            (support if said == "passed" else inconclusive).append(i)
    ran = first.ran or (second is not None and second.ran)
    where = "ran" if ran else "no_ids"
    notes = "; ".join(dict.fromkeys(n for n in (first.note, second.note if second else "") if n))
    if inconclusive:
        return Backward("inconclusive", where, runs=runs, note=notes or "the old tests did not run against the new code", unverified=tuple(inconclusive + support))
    if support:
        return Backward("support", where, runs=runs, note="the old tests pass only with the attempt's own version of the test support files", unverified=tuple(support))
    return Backward("ok", where, runs=runs)
