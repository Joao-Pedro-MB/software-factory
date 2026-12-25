"""The tool sets and Bash allow-lists a session is given, and the review result schema.
Constants that say what a session may use, and the small functions that pick them for a node."""
from __future__ import annotations

import copy
from typing import Iterable
from .claims import idea_claims_on
from . import experiments, stacks


# ---------------------------------------------------------------- tool sets

READ = ["Read", "Glob", "Grep"]
WRITE = READ + ["Write", "Edit"]
RESEARCH = WRITE + ["WebSearch", "WebFetch"]
CODE = WRITE + ["Bash", "WebSearch", "WebFetch"]

# Bash the coding agents may run unattended. Anything else is denied (and logged).
CODE_BASH = [
    "Bash(python3 *)", "Bash(python *)", "Bash(.venv/bin/*)", "Bash(pip *)", "Bash(uv *)", "Bash(pytest*)",
    "Bash(ruff *)", "Bash(mypy *)",
    "Bash(node *)", "Bash(npm *)", "Bash(npx *)", "Bash(cargo *)", "Bash(go *)", "Bash(golangci-lint *)",
    "Bash(./gradlew *)", "Bash(gradle *)", "Bash(mvn *)", "Bash(java *)", "Bash(make *)",
    "Bash(printf *)", "Bash(echo *)", "Bash(ls*)", "Bash(cat *)", "Bash(head *)", "Bash(tail *)", "Bash(wc *)", "Bash(mkdir *)",
    "Bash(touch *)", "Bash(cp *)", "Bash(mv *)", "Bash(grep *)", "Bash(find *)", "Bash(chmod +x *)",
    "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)", "Bash(git show*)",
]
RM_NODES = ("scaffold", "implement", "ship")   # the sessions that write in the workspace with a Bash allowlist of their own; a change run's survey keeps its list


def rm_allowed(cfg: dict, node: str) -> bool:
    """Whether a session of `node` may run `rm`: the sandbox is on (its write bounds are what contain it) and the node is one of `RM_NODES`. Never a review, a judge or
    any read-only session, and never with the sandbox off."""
    return experiments.sandbox_on(cfg) and node in RM_NODES


REVIEW_BASH = [b for b in CODE_BASH if not b.startswith(("Bash(pip", "Bash(uv ", "Bash(npm i", "Bash(mv", "Bash(cp",
                                                                 "Bash(touch", "Bash(mkdir", "Bash(chmod"))]
# What a build with a stack adds. The review session runs in a set-up export (`.venv`, vendor/ and the like are there) and may run
# the application on inputs it writes into the view, which dies with the session: a `cd`, a `mkdir`, a variable in front of a command
# (`PYTHONPATH=... python3 -m app`, with or without `env`) and a read-only `git -C <checkout>` are the forms the first real build's
# reviewer wrote and was refused; a stack's own entries (its judges, its tools) come with them, except an installer. The ship session
# runs the entry point the build wrote (`bin/<name>`) to check the README it writes.
REVIEW_STACK_BASH = ["Bash(cd *)", "Bash(mkdir *)", "Bash(touch *)",
                     "Bash(git -C * diff*)", "Bash(git -C * log*)", "Bash(git -C * show*)", "Bash(git -C * status*)",
                     "Bash(PYTHONPATH=* python3 *)", "Bash(PYTHONPATH=* python *)", "Bash(PYTHONPATH=* .venv/bin/*)",
                     "Bash(env PYTHONPATH=* python3 *)", "Bash(env PYTHONPATH=* python *)", "Bash(env PYTHONPATH=* .venv/bin/*)"]
REVIEW_STACK_REFUSED = ("Bash(uv ", "Bash(pip", "Bash(npm i")
# `command -v gradle`, `which go`: the first thing a session (and the plugin's bug-hunter, whose own text says to check what the checkout has)
# does before it runs a tool. A denied `command -v` read as "the tool is not installed" in the two builds of the last pass.
INTROSPECT_BASH = ["Bash(command -v *)", "Bash(which *)", "Bash(type *)"]
SHIP_STACK_BASH = ["Bash(bin/*)", "Bash(./bin/*)"]   # the entry point the build wrote (the README tells to run it from a fresh clone)
REVIEW_STACK_BASH += SHIP_STACK_BASH                 # the review runs it as well

# ---------------------------------------------------------------- schemas

DONE = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}
PLAN_REVIEW = {
    "type": "object",
    "properties": {"approved": {"type": "boolean"},
                   "problems": {"type": "array", "items": {"type": "string"}}},
    "required": ["approved", "problems"],
}
IMPLEMENT = {
    "type": "object",
    "properties": {"done": {"type": "boolean"}, "summary": {"type": "string"},
                   "conflict": {"type": "object",
                                "properties": {"criterion": {"type": "string"}, "explanation": {"type": "string"},
                                               "evidence": {"type": "string"}},
                                "required": ["explanation", "evidence"]}},
    "required": ["done", "summary"],
}
REVIEW = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["ship", "changes"]},
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {
            "type": "object",
            "properties": {"severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
                           "title": {"type": "string"}, "detail": {"type": "string"},
                           "evidence": {"type": "string"},
                           "holdout_ids": {"type": "array", "items": {"type": "string"}},
                           "prd_lines": {"type": "array", "items": {"type": "string"}, "description": "only when the finding's subject is docs/PRD.md itself: two or "
                                         "more `docs/PRD.md:<line>` references to lines of the PRD that cannot both hold. The finding is then repaired by amending the PRD "
                                         "from the brief and no issue is filed for it"},
                           "idea_quote": {"type": "string", "description": "only when docs/PRD.md disagrees with the brief (never for a defect of the code): one whole "
                                          "sentence or line of docs/IDEA.md, copied exactly, with at least one `docs/PRD.md:<line>` in `prd_lines` that disagrees "
                                          "with it (one is enough here). At any severity the finding is then decided by the amendment of the PRD and no implement "
                                          "issue is filed for it"},
                           "done_when": {"type": "string", "description": "one line, at most 600 characters: what can be run or read to see this "
                                         "finding closed (asked for on a blocker or major)"},
                           "reopens": {"type": "string", "description": "the file name of an earlier issue (shown to you) that this finding reports "
                                       "as not closed"}},
            "required": ["severity", "title", "detail", "evidence"]}},
        "holdout_disputes": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "reason": {"type": "string"}, "evidence": {"type": "string"}},
            "required": ["id", "reason", "evidence"]}},
        "conflict_verdicts": {"type": "array", "items": {
            "type": "object",
            "properties": {"issue": {"type": "string"}, "confirmed": {"type": "boolean"},
                           "reason": {"type": "string"}, "evidence": {"type": "string"},
                           "cause": {"type": "string", "enum": ["prd", "issue", "test"], "description": "for a confirmed conflict, what clashes: `prd` (two places "
                                     "of docs/PRD.md cannot both hold: name both), `issue` (the issue asks for something docs/PRD.md does not say, or says "
                                     "otherwise: the PRD decides; cite it in `evidence` as docs/PRD.md:<line>) or `test` (an earlier test pins something the PRD "
                                     "does not require or contradicts: name it in `test`)"},
                           "test": {"type": "string", "description": "for cause `test`: the earlier test, as path:line"}},
            "required": ["issue", "confirmed", "reason", "evidence"]}},
        "followups": {"type": "array", "items": {
            "type": "object",
            "properties": {"issue": {"type": "string"}, "closed": {"type": "boolean"}, "evidence": {"type": "string"}},
            "required": ["issue", "closed", "evidence"]}},
    },
    "required": ["verdict", "summary", "findings"],
}
FROZEN_VERDICTS_SCHEMA = {"type": "array", "items": {
    "type": "object",
    "properties": {"issue": {"type": "string"}, "verdict": {"type": "string", "enum": ["sound", "weakened"]}, "reason": {"type": "string"}},
    "required": ["issue", "verdict", "reason"]}}

REVIEW_KINDS = ("fix", "refactor")   # what a finding of a build with a stack may be (see `review_schema`)


def review_schema(state: dict, frozen: bool = False, kinds: bool = False) -> dict:
    """The schema of a review session: `REVIEW`, and for a build with a stack a finding may also say its `kind`. `fix` (the default)
    is a defect, `refactor` a change of structure that keeps behaviour: the issue made from it is of that kind (`file_refactors`).
    A build without a stack is asked for exactly `REVIEW`. With `frozen` (a build whose earlier tests are frozen) a finding may also list
    `revises`: the done issues whose tests the issue made from the finding may change, and `tests`: the test ids or files it means to change (`review_revises`
    grants only the issues that froze one of those), and the review is asked for
    `frozen_verdicts`: one `sound` or `weakened` per attempt whose earlier tests could not all be run again (`frozen_cases`)."""
    if not state.get("stack") and idea_claims_on(state):
        return REVIEW
    schema = copy.deepcopy(REVIEW)
    if not idea_claims_on(state):
        schema["properties"]["findings"]["items"]["properties"].pop("idea_quote")
    if state.get("change"):   # a change run's review also says which criteria it confirmed itself (`change.confirmed_ids`); a build's schema is as it was
        schema["properties"]["criteria_confirmed"] = {"type": "array", "items": {
            "type": "object", "properties": {"id": {"type": "string"}, "evidence": {"type": "string"}}, "required": ["id", "evidence"]}}
    if (state.get("change") or {}).get("kind_of_change") == "refactor":   # a refactoring must keep behaviour: each finding says whether it did not (`change.ask_behaviour`)
        from . import change
        change.ask_behaviour(schema)
    if state.get("change") and (state["change"].get("altered") or state["change"].get("altered_sound")):   # asked only when an edit of an old test is to be judged
        schema["properties"]["altered_verdicts"] = {"type": "array", "items": {
            "type": "object", "properties": {"path": {"type": "string"}, "verdict": {"type": "string", "enum": ["sound", "weakened"]}, "reason": {"type": "string"}},
            "required": ["path", "verdict", "reason"]}}
    if not state.get("stack") and not kinds:   # `kinds`: a change run whose red check is on (`finding_kinds_on`) asks for the kind too
        return schema
    schema["properties"]["findings"]["items"]["properties"]["kind"] = {"type": "string", "enum": list(REVIEW_KINDS)}
    if frozen:
        schema["properties"]["findings"]["items"]["properties"]["revises"] = {"type": "array", "items": {"type": "string"}}
        schema["properties"]["findings"]["items"]["properties"]["tests"] = {"type": "array", "items": {"type": "string"}}
        schema["properties"]["frozen_verdicts"] = FROZEN_VERDICTS_SCHEMA
    return schema


def code_bash(stack: stacks.Stack | None, extra: Iterable[str] = ()) -> list[str]:
    """The Bash entries a session that writes code may use: the usual ones and, with a stack, the stack's own. `extra`: what a change run's survey
    adds (the project's own test and setup commands, as they stand); nothing for a build, whose list is then the one it always was."""
    return [*(CODE_BASH if stack is None else [*CODE_BASH, *INTROSPECT_BASH, *stack.bash_allow]), *extra]


def review_bash(stack: stacks.Stack | None, extra: Iterable[str] = ()) -> list[str]:
    """The Bash entries the review session may use: `REVIEW_BASH` and, with a stack, what `REVIEW_STACK_BASH` and the stack's own
    entries add (no installer). Without a stack it is `REVIEW_BASH`, as it always was. `extra` as for `code_bash`."""
    if stack is None:
        return [*REVIEW_BASH, *extra]
    return [*REVIEW_BASH, *extra, *REVIEW_STACK_BASH, *INTROSPECT_BASH, *(b for b in stack.bash_allow if not b.startswith(REVIEW_STACK_REFUSED))]


def change_bash(state: dict) -> tuple[str, ...]:
    """What a change run's survey added to the allow-lists of the sessions that write code and review (`change.bash_extra`); `()` for a build."""
    if not state.get("change"):
        return ()
    from . import change
    return change.bash_extra(state)


def ship_bash(stack: stacks.Stack | None) -> list[str]:
    """The Bash entries the ship session may use: what the sessions that write code may, and with a stack the entry point
    the build wrote under `bin/` (the README's examples are run to check them)."""
    return code_bash(stack) if stack is None else [*code_bash(stack), *SHIP_STACK_BASH]
