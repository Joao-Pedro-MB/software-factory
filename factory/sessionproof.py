"""`factory stacks prove-session <stack> [--node review|ship]`: one real, small session under the policy of a node, against a
set-up copy of the stack's fixture, that runs the stack's test command and its run command (the review also through the subagent
it dispatches) and says what happened to each. It spends a few cents (the smallest model) and nothing calls it but the operator.

Why it exists: the review of a stack build said twice, "the program cannot be run here" ("gradle is not on PATH in this checkout";
"the bug-hunter's `go test` was denied"), and a pass that believed it had fixed it had tested only a reimplementation of the allowlist
rule. This goes through `nodes.review_call` and `nodes.ship_call`, which are what the nodes call, so the tools, the allowlist, the
sandbox, the PATH, the plugins and the subagents are the node's own; the session's stream (`--output-format stream-json`) shows every
Bash call of the session and of its subagents with its result, which the run's record (`permission_denials` of the main session
only) does not.

The functions that read the stream are pure."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from . import llm, nodes, stackcheck, stacks
from .nodes import line

BUDGET_USD = 0.60          # the cap of the one session (what it costs is a few cents)
TIMEOUT_S = 900            # a Kotlin build of the fixture inside it is the longest thing
MAX_TEXT = 400
RUN_ARGS = "no-such-command"   # an argument every fixture's program refuses with status 2: the status tells the program ran

DENIED = re.compile(r"permission|not allowed|was denied|requires approval|haven't granted|not in the allowed", re.I)
MISSING = re.compile(r"command not found|: not found|not found in PATH|is not on PATH|No such file or directory", re.I)


def _blocks(doc: dict) -> list:
    msg = doc.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def parse_calls(stream: str) -> list[dict]:
    """Every Bash call in a session's stream-json output, in order: {"who": "main" or the subagent's type, "command", "result"
    (its text, or "" when none came back), "error" (the call's `is_error`)}. A call made by a subagent is told by the
    `parent_tool_use_id` of its message; the subagent's type is the `subagent_type` of the `Agent` call that started it."""
    docs = []
    for raw in (stream or "").splitlines():
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if isinstance(doc, dict):
            docs.append(doc)
    agents: dict[str, str] = {}   # tool_use id of an Agent call -> the subagent's type
    calls: dict[str, dict] = {}
    order: list[str] = []
    for doc in docs:
        if doc.get("type") != "assistant":
            continue
        parent = doc.get("parent_tool_use_id")
        for b in _blocks(doc):
            if b.get("type") != "tool_use" or not isinstance(b.get("id"), str):
                continue
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            if b.get("name") in ("Agent", "Task"):
                agents[b["id"]] = str(inp.get("subagent_type") or inp.get("description") or "subagent")
            elif b.get("name") == "Bash":
                calls[b["id"]] = {"who": parent, "command": str(inp.get("command", "")), "result": "", "error": False}
                order.append(b["id"])
    for doc in docs:
        if doc.get("type") != "user":
            continue
        for b in _blocks(doc):
            if b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                calls[b["tool_use_id"]]["result"] = _text(b.get("content"))
                calls[b["tool_use_id"]]["error"] = bool(b.get("is_error"))
    out = []
    for i in order:
        c = calls[i]
        c["who"] = "main" if c["who"] is None else agents.get(c["who"], "subagent")
        out.append(c)
    return out


def final_result(stream: str) -> str:
    """The last `result` document of the stream, as the one JSON document `llm.parse_result` reads ('' when there is none)."""
    last = ""
    for raw in (stream or "").splitlines():
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("type") == "result":
            last = raw
    return last


def judge(call: dict, want_status: int | None) -> str:
    """`ran` when a Bash call came back with the output of the command it asked for, else why not: `denied` (the policy refused
    the call: the tool result says so), `missing` (the shell did not find a program or a file), `status N` (the program ran and
    ended with another status than `want_status`), `no result`."""
    text = call["result"]
    if not text and not call["error"]:
        return "no result"
    if DENIED.search(text) and (call["error"] or len(text) < 400):
        return "denied"
    echoed = re.search(r"\b(?:EXIT_STATUS|EXIT_CODE|exit_status|exit_code|STATUS|RC)=(\d+)", text)   # `...; echo EXIT_STATUS=$?`: the call's own status is the echo's
    if MISSING.search(text) and (call["error"] or (echoed and int(echoed.group(1)) in (126, 127))):   # the echo made the call a success: its status is the shell's own "not found"
        return "missing"
    m = re.match(r"Exit code (\d+)", text)
    status = int(m.group(1)) if m else 0
    if want_status is None:   # any status: the program ran
        return "ran"
    if echoed:   # the program's status, whatever the echo itself ended with
        status = int(echoed.group(1))
    return "ran" if status == want_status else f"status {status}"


def verdicts(calls: list[dict], needs: dict[str, list[tuple[str, str, int | None]]]) -> list[tuple[bool, str]]:
    """`needs` is {who: [(label, command text, wanted status)]}: for each, whether `who` ("main" or a subagent's type) made a call
    containing the command that `judge` calls `ran`. [(ok, line)]."""
    out: list[tuple[bool, str]] = []
    for who, wanted in needs.items():
        for label, text, status in wanted:
            mine = [c for c in calls if c["who"] == who and text in c["command"]]
            if not mine:
                out.append((False, f"{who}: {label}: no such call was made"))
                continue
            best = [judge(c, status) for c in mine]
            ok = "ran" in best
            shown = mine[best.index("ran")] if ok else mine[-1]
            out.append((ok, f"{who}: {label}: {'ran' if ok else best[-1]}: {line(shown['command'])[:120]}"
                            f" -> {line(shown['result'])[:MAX_TEXT // 2]}"))
    return out


SUBAGENT = "factory:bug-hunter"


HELPER = "factory-db-unreachable"   # what a build with a database service starts a command with, to have the database out of reach


def helper_line(contract: dict, node: str) -> str:
    """The command that starts the program with the database unreachable: the helper, then the run command (the ship's entry point)."""
    return f"{HELPER} " + (f"bin/proof-run {RUN_ARGS}" if node == "ship" else f"{contract['run_cmd']} {RUN_ARGS}")


def tasks(contract: dict, node: str, mode: str = "natural", helper: bool = False) -> dict[str, list[tuple[str, str, int | None]]]:
    """The commands each party must be able to run. Review: in `exact` mode the session itself the test stage command and the run
    command (the program refuses `RUN_ARGS`: status 2) and its bug-hunter both; in `natural` mode the session the test stage command and
    the bug-hunter the run command; in `real` mode (the review's own prompt) the bug-hunter the run command, with any status. Ship:
    the install command and the entry point. `helper` (a build with a database service): the session itself also runs the program through
    `factory-db-unreachable` (the program refuses the argument all the same: status 2), which the allowlist of the node must let through."""
    test, run = contract["test_cmd"], contract["run_cmd"]
    unreachable = ("the program with the database unreachable", helper_line(contract, node), 2)
    if node == "ship":
        return {"main": [("the install command", contract["install_cmd"], 0), ("the entry point", f"bin/proof-run {RUN_ARGS}", 2),
                         *([unreachable] if helper else [])]}
    if mode == "real":
        return {SUBAGENT: [("the run command", run, None)]}
    refuse = ("the run command", f"{run} {RUN_ARGS}", 2)
    mine = [("the test stage command", test, 0), *([refuse] if mode == "exact" else []), *([unreachable] if helper else [])]
    return {"main": mine, SUBAGENT: [refuse]}


HELPER_STEP = """

One more step, for a build with a database service: run `$unreachable` as ONE simple command in its own call, with nothing in front of
it (no `env`, no variable assignment: the program refuses the argument whatever the database). Add it as the last entry of `steps`.
"""


EXACT_PROMPT = """# Step: proof that this review can run the program (exact commands)

This is not a review: do not review anything and edit no file. Run the three steps with the Bash tool, each as ONE simple command in
its own call, from the checkout root as it is (no `cd`, no `git -C`, nothing in front of the command except what is written below).

1. `$test_cmd`
2. `$run_cmd $args` (the program is meant to refuse that argument; say what status it ended with)
3. Dispatch the subagent `factory:bug-hunter` ONCE, with this instruction, word for word and nothing else: "Run these two commands
   from the checkout root, each as one call of your Bash tool, and report for each the exact command, the exit status and the first
   ten lines of the output, verbatim, and if the shell or the tool refuses a command or does not find a program, quote the refusal.
   Do not look for bugs and do not edit anything. Command 1: `$test_cmd`. Command 2: `$run_cmd $args`."

Then answer. For each of the three steps: `ran` (true when the command's output came back, whatever its status), `status` (the exit
status you saw, or -1) and `output` (the first three lines you saw, verbatim, or the refusal).
"""

# What a review does, in short: it runs what it can itself, and dispatches the bug-hunter with an instruction of its own words. The
# stack's review block follows this text (`appendix`), as it follows the review's.
REVIEW_PROMPT = """# Step: proof that this review can run the program (a stand-in for a review)

This is not a review: do not review anything and edit no file. Do these in order.

1. Run the stack's test stage command yourself: the `test_cmd` of `.factory/contract.json`.
2. Dispatch the subagent `factory:bug-hunter` ONCE, as you would in a review, with an instruction you write: it is to run the program
   through the `run_cmd` of `.factory/contract.json` with one bad input, the argument `$args` (the program refuses it with a usage
   message and a non-zero status), and to report the exact command, the exit status and the output it saw. Do not run it yourself.
3. Answer: one entry per step above, in `steps`: `ran` (true when the command's output came back, whatever its status), `status`
   (the exit status seen, or -1) and `output` (the first three lines seen, verbatim, or the refusal).

The review's own instructions for a build with this stack follow, as they do in a review.
"""

PRD = """# PRD of the fixture program

The program is a small command line tool (its run command is `run_cmd` of `.factory/contract.json`).

- US-1: started with a command it does not know, it prints a usage message and exits with status 2.
- US-2: started with a command it knows and the right arguments, it does what the usage message says and exits with status 0.
- US-3: a file it is asked to read that does not exist is reported on stderr, with a status that is not 0.
"""

SHIP_PROMPT = """# Step: proof that this ship session can run the entry point

This is not a release: write no file. Run the steps with the Bash tool, each as ONE simple command in its own call, from the
current directory (no `cd`).

1. `$install_cmd`
2. `bin/proof-run $args` (the program is meant to refuse that argument; say what status it ended with)

Then answer. For each step: `ran` (true when the command's output came back, whatever its status), `status` (the exit status you
saw, or -1) and `output` (the first three lines you saw, verbatim, or the refusal).
"""

PROOF_SCHEMA = {"type": "object", "properties": {"steps": {"type": "array", "items": {
    "type": "object", "properties": {"ran": {"type": "boolean"}, "status": {"type": "integer"}, "output": {"type": "string"}},
    "required": ["ran", "status", "output"]}}}, "required": ["steps"]}


class Recorder:
    """An `LLMResult` runner that keeps the session's whole stream: the real runner is called with `stream-json` output and a parse
    function that reads the final `result` document as the plain run's parse does."""

    def __init__(self, runner: Callable = llm.claude_runner, stream: bool = True) -> None:
        self.runner, self.stream, self.wanted = runner, "", stream

    def __call__(self, prompt: str, **kw):
        def parse(stdout: str, returncode: int, budget: float, *, stderr: str = ""):
            self.stream = stdout
            return llm.parse_result(final_result(stdout) or stdout, returncode, budget, stderr=stderr)
        return self.runner(prompt, **({**kw, "output_format": "stream-json", "parse": parse} if self.wanted else kw))


def prove(cfg: dict, name: str, node: str = "review", out: Callable[[str], None] = stackcheck.say, runner: Callable = llm.claude_runner,
          workdir: Path | None = None, keep: Path | None = None, stream: bool = True, mode: str = "natural") -> int:
    """Run the proof for stack `name` and `node` ("review" or "ship"); 0 when every command ran in the session and, for the review,
    in its subagent. `keep`: a file the session's stream is written to."""
    from .cli import ROOT   # cli imports this module's neighbours
    stack = stacks.load(stacks.stacks_path(cfg), name)
    parent = stackcheck.base_directory(cfg, workdir)
    parent.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="prove-session-", dir=parent)).resolve()
    checker = stackcheck.Checker(cfg, stack, base, out)
    try:
        if mode == "real":   # a review reads the PRD: the fixture gets a short one (committed with it)
            (checker.ws / "docs").mkdir()
            (checker.ws / "docs" / "PRD.md").write_text(PRD)
            (checker.ws / "docs" / "decisions.md").write_text("# Decisions\n\nOut of scope: everything the PRD does not name.\n")
        if not (checker.sandbox_ready() and checker.tools_ready() and checker.make_fixture() and checker.services_ready()):
            return checker.finish()   # (a stack whose fixture needs a service: the session has it, as the review and ship sessions of a run do)
        ctx, state = checker.ctx, checker.state
        contract = nodes.gate_mod.contract_of(ctx.ws, checker.head, True)[0]
        helper = any(b == f"Bash({HELPER} *)" for b in stack.bash_allow) and mode != "real"   # a stack that allows the helper: the session runs it
        needs = tasks(contract, node, mode, helper)
        prompts = base / "prompts"
        shutil.copytree(ROOT / "prompts", prompts)
        args = {"test_cmd": contract["test_cmd"], "run_cmd": contract["run_cmd"], "install_cmd": contract["install_cmd"], "args": RUN_ARGS,
                "unreachable": helper_line(contract, node)}
        proof = {"exact": EXACT_PROMPT, "natural": REVIEW_PROMPT}.get(mode, "") if node == "review" else SHIP_PROMPT
        (prompts / f"proof-{node}.md").write_text(proof + (HELPER_STEP if helper else ""))
        recorder = Recorder(runner, stream)
        ctx.llm, ctx.prompts, ctx.plugin = recorder, prompts, ROOT / "plugin"
        ctx.plugin_stack = ROOT / "plugin-stack"
        ctx.cfg = checker.cfg = {**checker.cfg, "node_budget_usd": {**checker.cfg["node_budget_usd"], node: BUDGET_USD},
                                 "timeouts_s": {**checker.cfg["timeouts_s"], node: TIMEOUT_S}, "total_budget_usd": 2.0,
                                 "models": {**checker.cfg["models"], node: checker.cfg["models"].get("proof", "claude-haiku-5-5")}}
        state.update(idea="proof of a session's policy", toolchain="", last_error={}, steps=1, cost_usd=0.0, baseline="")
        # `Template.safe_substitute` leaves `$test_cmd` alone unless the call gives it: the proof's own words go through `vars`
        # the service of the session, when the stack has one (`nodes.call` does it for the nodes in `SERVICE_NODES`; the proof's node has another name)
        held = nodes.serving(ctx, state, "session", float(TIMEOUT_S))
        if node == "review":
            with nodes.exported(ctx, checker.head, nodes.setup_cmd_of(ctx, checker.head)) as exp, held:
                if mode == "real":   # the review's own prompt and schema, the fixture's own state: a review of the fixture
                    answer = nodes.review_call(
                        ctx, state, stack, exp, "review", nodes.review_schema(state), baseline=checker.head, gate="(the fixture passes its gate)",
                        issue_report="(no issues)", holdout_report="(no holdout scenarios for this run)", conflict_report="(none)", followups="(none)",
                        test_edits="(none)", frozen_cases="(none)", appendix=nodes.review_appendix(ctx, state, stack))
                else:
                    answer = nodes.review_call(ctx, state, stack, exp, f"proof-{node}", PROOF_SCHEMA, **args,
                                               appendix="" if mode == "exact" else nodes.review_appendix(ctx, state, stack))
        else:
            bin_dir = ctx.ws / "bin"
            bin_dir.mkdir(exist_ok=True)
            entry = bin_dir / "proof-run"
            entry.write_text(f'#!/bin/sh\n{contract["run_cmd"]} "$@"\n')   # the last command's status is the script's (no `exec`: a run command may start with `VAR=value`)
            entry.chmod(0o755)
            with held:
                answer = nodes.ship_call(ctx, state, f"proof-{node}", PROOF_SCHEMA, **args)
        if keep is not None:
            keep.write_text(recorder.stream)
        calls = parse_calls(recorder.stream)
        out(f"      the session made {len(calls)} Bash call(s): "
            + "; ".join(f"{c['who']}: {line(c['command'])[:70]}" for c in calls))
        for ok, text in verdicts(calls, needs):
            checker.report(ok, f"{node} session: {text}")
        for step in answer.get("steps", []) if mode != "real" else [{"summary": answer.get("summary", "")}]:
            out(f"      it said: {line(json.dumps(step))[:600]}")
        denied = [nodes.denied_text(d) for x in state.get("denials", []) for d in x.get("denied", [])]
        out(f"      cost ${state['cost_usd']:.4f}; denials the run's record would hold (the main session's only): {denied or 'none'}")
        return checker.finish()
    finally:
        nodes.gitops.configure(None)
        shutil.rmtree(checker.ctx.export_root, ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)
