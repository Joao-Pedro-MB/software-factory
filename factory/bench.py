"""`factory bench run`: build the owner's ideas as ordinary runs and grade each result with scenarios the owner wrote.

Layout of the bench directory (`bench_dir`, hidden from every sandboxed process):

    ideas/<id>/idea.md          the idea, handed to the build as its idea text
    ideas/<id>/scenarios.json   the grading scenarios, in the holdout format (`holdout.validate`)
    ideas/<id>/bench.toml       optional: `stack = "go"` (the stack the idea is built in) and `services = ["postgres"]`
    variants/<name>.toml        an overlay on the configuration (see `variants.py` for what it may set)

A sweep lives in `<builds_dir>/bench/<sweep>/`: `manifest.json` (what the sweep is and how each trial stands) and
`results.jsonl` (one row per trial, written as each trial ends), and one workspace per trial. Each trial is an ordinary
build whose slug is `bench.<sweep>.<idea>.<variant>.t<k>`: the sweep id is new every time and an ordinary `--slug`
may not begin with `bench.`, so a trial's workspace, run state and holdout store belong to nobody else.

Grading runs the way a run's own hidden scenarios do (`nodes.run_scenarios`): in an export of the tagged tree (HEAD when the
run did not ship), after the contract's `setup_cmd` and the stack's `[run] prepare` (once, not once per scenario), with the
command sandbox (offline) and the stack's tools and `env`, never in the build's workspace. `{app}` in a scenario's `cmd` is
replaced, as text, by the graded tree's contract `run_cmd`. A run that never scaffolded scores zero. Every trial produces a
row, whatever happened to it.

The owner's scenarios are graders and as secret as holdouts: nothing of one but its id and pass/fail is ever written to
a trial's workspace, state, prompt, event or to the rows."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shlex
import sys
import time
import tomllib
from pathlib import Path
from typing import Callable

from . import gitops, holdout, nodes, revision, safefs, sandbox, services, stacks, stats, variants
from .graph import END, FAILED, reopen

MAX_IDEA_CHARS = 20_000
BASE_VARIANT = variants.BASE   # the configuration as it is; `bench/variants/<name>.toml` are overlays beside it
PREFIX = "bench."          # the start of every trial's slug; `factory new` refuses it
MANIFEST, RESULTS = "manifest.json", "results.jsonl"
STATUSES = ("pending", "running", "done")   # a trial is done when its row is written; running = begun, no row yet
SWEEP_RE = re.compile(r"s\d{8}T\d{6}-[0-9a-f]{4}")
OUTCOME_RE = re.compile(r"[a-z_-]{1,20}")
CRASHED_RE = re.compile(r"crashed \(([a-z_]{1,20})\)")   # a trial that ended without finishing: where it stopped (`outcome_of`)


def valid_outcome(v: object) -> bool:
    """Whether `v` is an outcome a row or a manifest item may hold: a word (`shipped`, `failed`, `stopped`, `error`...) or `crashed (<node>)`."""
    return isinstance(v, str) and bool(OUTCOME_RE.fullmatch(v) or CRASHED_RE.fullmatch(v))


def resumable(row: dict) -> bool:
    """Whether a row says its trial did not finish for a reason that is not the idea's, so that `bench resume` runs it again from its saved state: it
    crashed at a node (`crashed (implement)`), or the factory stopped it (`stopped`: the machine, see `graph.MachineStopped`). A trial that failed
    or shipped is finished; one whose state could not be read (`error`) is for the operator."""
    return row.get("outcome") == "stopped" or bool(CRASHED_RE.fullmatch(str(row.get("outcome"))))
MAX_TRIALS, MAX_IDEAS, MAX_VARIANTS, MAX_USD = 1000, 200, 20, 100_000.0   # bounds on a manifest read back from disk
MAX_MANIFEST, MAX_RESULTS = 1 << 20, 64 << 20
MAX_OUTCOMES = 20
MAX_WHY = 200   # characters of the first line of the failure a trial that could not be graded ended with (its row, and the console line)
TAG_RE = re.compile(r"v\d+\.\d+\.\d+(-partial)?")
NAME_RE = holdout.ID_RE
BASE_ROW_KEYS = ("sweep", "idea", "variant", "trial", "slug", "outcome", "graded_from", "passed", "total", "pass_fraction",
                 "success", "failing", "cost_usd", "wall_s", "ho_passed", "ho_total")   # what every row has, old ones included
NEW_ROW_KEYS = ("stack", "services", "factory_commit", "coverage", "mutation", "partial_reasons", "red_checks", "frozen_checks",
                "gate_s", "holdout_s", "session_s", "sessions", "denials", "why")   # C.3: rows written before it lack them, and stay valid
ROW_KEYS = BASE_ROW_KEYS + NEW_ROW_KEYS   # what a row written now has
META, MAX_META = "bench.toml", 4096
META_KEYS = ("stack", "services")
APP = "{app}"   # in a scenario's `cmd`: the program under test, as the graded tree's contract `run_cmd` starts it


class BenchError(Exception):
    """The command cannot go on; the message is for the terminal."""


def ideas_dir(cfg: dict) -> Path:
    return sandbox.bench_path(cfg) / "ideas"


def load_meta(d: Path, name: str) -> dict:
    """{stack, services} of `ideas/<name>/bench.toml`: `stack` is the stack the idea is built in (default None: the run decides) and
    `services` the services its scenarios need (default none). An idea without the file has neither. Anything else is refused."""
    none = {"stack": None, "services": []}
    try:
        raw = safefs.read(d, META, MAX_META)
    except FileNotFoundError:
        return none
    except OSError:
        raise BenchError(f"idea {name}: {META} is not a plain file of at most {MAX_META} bytes") from None

    def refuse(why: str):
        raise BenchError(f"idea {name}: {META}: {why}")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        refuse(f"not valid TOML ({e})")
    if unknown := sorted(set(data) - set(META_KEYS)):
        refuse(f"unknown key {unknown[0]!r} (keys: {', '.join(META_KEYS)})")
    stack, wanted = data.get("stack"), data.get("services", [])
    if stack is not None and not (isinstance(stack, str) and stacks.NAME_RE.fullmatch(stack)):
        refuse("stack must be the name of a stack (lower case letters, digits, - and _)")
    if not (isinstance(wanted, list) and len(wanted) <= len(services.KNOWN)
            and all(isinstance(w, str) and w in services.KNOWN for w in wanted) and len(set(wanted)) == len(wanted)):
        refuse(f"services must be a list of service names, each one of: {', '.join(services.KNOWN)}")
    if wanted and not stack:
        refuse("services need a stack: say which one with stack = \"...\"")
    return {"stack": stack, "services": list(wanted)}


def load_idea(cfg: dict, name: str) -> dict:
    """{id, text, scenarios, stack, services} of `ideas/<name>`, with the scenarios checked by the holdout validator and `bench.toml`
    (when there is one) by `load_meta`. `stack` is None when the idea names none."""
    if not NAME_RE.fullmatch(name):
        raise BenchError(f"idea name {name!r} must match {NAME_RE.pattern}")
    d = ideas_dir(cfg) / name
    if not d.is_dir():
        raise BenchError(f"no idea {name!r} in {ideas_dir(cfg)}")
    try:
        text = safefs.read(d, "idea.md", MAX_IDEA_CHARS * 4).decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        raise BenchError(f"idea {name}: idea.md is missing, not a plain UTF-8 file, or too large") from None
    if not text or len(text) > MAX_IDEA_CHARS:
        raise BenchError(f"idea {name}: idea.md must hold 1-{MAX_IDEA_CHARS} characters")
    try:
        raw = json.loads(safefs.read(d, holdout.FILE, holdout.MAX_FILE).decode("utf-8"))
        n = len(raw.get("scenarios", [])) if isinstance(raw, dict) and isinstance(raw.get("scenarios"), list) else 1
        data = holdout.validate(raw, max(n, 1))   # the cap is the file's own size: the owner's scenarios are never cut
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as e:
        why = str(e) if isinstance(e, ValueError) and not isinstance(e, UnicodeDecodeError) else "not a plain UTF-8 JSON file of at most 1 MB"
        raise BenchError(f"idea {name}: {holdout.FILE}: {why}") from None
    return {"id": name, "text": text, "scenarios": data["scenarios"], **load_meta(d, name)}


def with_stack(idea: dict, override: str | None) -> dict:
    """The idea as a sweep builds it: `--stack` replaces the stack of an idea that names one (the ideas whose scenarios are written
    with `{app}`, so that any stack can build them). An idea that names none (`wordcount`: no `bench.toml`) is built as it always was."""
    return {**idea, "stack": override} if override and idea.get("stack") else idea


def services_refusal(cfg: dict, idea: dict) -> str | None:
    """Why `idea` cannot be built and graded now (None when it can): it needs a service (`nodes.run_scenarios` starts it for the scenario run),
    and the service is not configured, or its image is not here. A sweep asks this before anything is spent."""
    for name in idea.get("services") or []:
        lead = f"this idea needs the service {name}"
        if name not in services.configured(cfg):
            return f"{lead}: add a [services.{name}] table to config.toml, then run bin/factory services pull {name}"
        if problem := services.image_problem(cfg, name, resume=False):   # a sweep has no `factory resume <slug>` to run
            return f"{lead}: {problem}"
    return None


def check_ideas(cfg: dict, ideas: list[dict]) -> None:
    """Everything a sweep needs of the ideas as it will build them, checked before anything is spent: the stack is one the configuration
    allows and that loads (as `factory new --stack` asks), and the services are available. BenchError with the one reason."""
    allowed = (cfg.get("quality") or {}).get("stacks") or []
    for idea in ideas:
        if idea.get("services") and not idea.get("stack"):
            raise BenchError(f"idea {idea['id']}: services need a stack: this sweep builds it with none")
        if stack := idea.get("stack"):
            if stack not in allowed:
                raise BenchError(f"idea {idea['id']}: " + stacks.not_allowed(stack, allowed, f"stack {stack!r}")
                                 + " (add it to [quality] stacks in config.toml)")
            if problem := stacks.check_only(cfg, [stack]):
                raise BenchError(f"idea {idea['id']}: {problem}")
            offered = getattr(stacks.load(stacks.stacks_path(cfg), stack), "services", None)   # a stack's `services` key
            if offered is not None and (missing := [w for w in idea.get("services") or [] if w not in offered]):
                raise BenchError(f"idea {idea['id']}: stack {stack} does not offer service {missing[0]} (it offers: {', '.join(offered) or 'none'})")
        if why := services_refusal(cfg, idea):
            raise BenchError(f"idea {idea['id']}: {why}")


def list_ideas(cfg: dict) -> list[str]:
    try:
        return sorted(n for n, _ in safefs.listdir(ideas_dir(cfg)) if NAME_RE.fullmatch(n) and (ideas_dir(cfg) / n).is_dir())
    except OSError:
        return []


def new_sweep_id() -> str:
    return f"s{time.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(2)}"


def trial_slug(sweep: str, idea: str, variant: str, k: int) -> str:
    return f"{PREFIX}{sweep}.{idea}.{variant}.t{k}"


def ceiling(ideas: int, trials: int, variants: int, budget_usd: float) -> float:
    return ideas * trials * variants * budget_usd


def zero(why: str) -> dict:
    return {"from": "none", "results": None, "why": why}


_SIMPLE_WORD = r"[A-Za-z0-9_@%+=:,./-]+"
_SIMPLE_CMD = re.compile(rf"(?:{_SIMPLE_WORD}[ \t]+)*{_SIMPLE_WORD}")


def app_command(run_cmd: str) -> str:
    """The text that stands for `{app}` in a scenario. A `run_cmd` that is a plain command line (words, optional `NAME=value` words in
    front: `PYTHONPATH=src .venv/bin/python -m app`, `factory-go-run orders`, `sh gradle/gate.sh run`) goes in as it is, so that it composes
    with whatever surrounds `{app}` in the scenario: a `VAR=x ` prefix in front, `$( )`, `&` and `|` after it. Anything else (a quote,
    `&&`, `;`, a redirect) would change meaning there, so it goes in as `sh -c '<run_cmd> "$@"' sh`, which a scenario uses the same way."""
    run_cmd = run_cmd.strip()
    if _SIMPLE_CMD.fullmatch(run_cmd):
        return run_cmd
    wrapped = shlex.quote(run_cmd + ' "$@"')
    return f"sh -c {wrapped} sh"


def app_problem(run_cmd: str) -> str:
    """Why the arguments of a scenario cannot follow `run_cmd` ("" when they can): one that ends in a control operator (`;`, `&`, `|`) would run
    them as a command of their own, and one with a comment (an unquoted `#`) would have them dropped. Such a program is not run with them:
    the scenarios that use `{app}` fail with this reason, and nothing else is run in their place."""
    text, quote, i = run_cmd.strip(), "", 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t;&|("):
            return "the run_cmd of the contract holds a comment (`#`), so the arguments a scenario gives the program would be dropped"
        i += 1
    if text[-1:] in (";", "&", "|"):
        return f"the run_cmd of the contract ends in `{text[-1]}`, so the arguments a scenario gives the program would be run as a command of their own"
    return ""


def substitute(cmd: str, run_cmd: str) -> str:
    """`cmd` with every `{app}` replaced, as text, by `app_command(run_cmd)`."""
    return cmd.replace(APP, app_command(run_cmd)) if APP in cmd else cmd


def grade(cfg: dict, ws: Path, state: dict, scenarios: list[dict], wanted: dict | None = None) -> dict:
    """{from, results}: the owner's scenarios run as a run's own hidden ones do (`nodes.run_scenarios`: in an export of the tagged tree, or of
    HEAD when the run did not ship, after the contract's `setup_cmd` and the stack's `[run] prepare`, which is done once and not once per
    scenario, with the sandbox, the toolbox and the stack's `env`). `{app}` in a scenario is replaced by the tree's contract `run_cmd`; a
    contract with none fails the scenarios that use it. `results` is None when there was nothing to grade (the run never scaffolded).
    `state` is the trial's final state: the stack it was built with, and the services. `wanted` (the idea) says what a state that is gone
    would have had."""
    from .cli import ROOT, Ctx   # cli imports this module
    gstate = dict(state)   # `nodes.run_scenarios` pins what it loads into the state it is given: not the trial's
    for key in META_KEYS:
        if not gstate.get(key) and (wanted or {}).get(key):
            gstate[key] = list(wanted[key]) if isinstance(wanted[key], list) else wanted[key]
    if gstate.get("services") and (why := services.state_problem(cfg, gstate)):   # what intake and a resume ask: configured, the pinned image is the configuration's and is here
        raise BenchError(why)   # (it pins `service_images` into `gstate` when the state has none, as for a trial whose state is gone); `nodes.run_scenarios` starts the service
    ctx = Ctx(ws=ws, cfg=cfg, llm=None, prompts=ROOT / "prompts", quiet=True)
    ctx.set_release(nodes.release_env_of(state), str(state.get("release_cutoff", "")))
    gitops.configure(ctx.git_sandbox, required=(cfg.get("sandbox") or {}).get("mode", "off") == "bwrap", note=ctx.record_note)
    if not (ws / ".git").exists():
        return zero("no repository")
    tag = state.get("tag") if state.get("node") == END else None
    if isinstance(tag, str) and TAG_RE.fullmatch(tag):
        tree, source = gitops.git(ws, "rev-parse", "--verify", "-q", f"{tag}^{{tree}}", check=False), "tag"
    else:
        tree, source = gitops.head_tree(ws), "head"
    if not re.fullmatch(r"[0-9a-f]{40}", tree or ""):
        return zero("no tree")
    try:
        contract = nodes.gate_mod.contract_of(ws, tree, bool(nodes.quality_cfg(ctx).get("stacks")))[0]
    except ValueError:
        return zero("no contract")   # the run failed before scaffold finished
    run_cmd = contract.get("run_cmd")
    run_cmd = run_cmd.strip() if isinstance(run_cmd, str) else ""
    problem = app_problem(run_cmd) if run_cmd else ""   # a run command that cannot take arguments: the scenarios that use it fail, with this reason
    runnable = [{**sc, "cmd": substitute(sc["cmd"], run_cmd)} if APP in sc["cmd"] and run_cmd else sc
                for sc in scenarios if (run_cmd and not problem) or APP not in sc["cmd"]]
    ran = {r["id"]: bool(r["ok"]) for r in nodes.run_scenarios(ctx, gstate, tree, runnable)} if runnable else {}
    return {"from": source, "results": [{"id": sc["id"], "ok": ran.get(sc["id"], False)} for sc in scenarios], "why": problem}


def _count(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _money(v: object) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else 0.0


def outcome_of(state: dict, crashed: bool) -> str:
    """A trial's outcome word. A trial whose run raised before it saved a state is `error`; one that ended at a node that is not the end is
    `crashed (<node>)` (it says where, so the sweep can be reported and resumed); one the factory stopped itself (`failure_machine`: the login, a
    service, a tool or an image that is not here) is `stopped`, counted apart and not the idea's failure; the rest are `stats.outcome_of`'s."""
    if crashed and not state:
        return "error"
    out = stats.outcome_of(state)
    if out == "failed" and state.get("failure_machine") is True:
        return "stopped"
    if out.startswith("running ("):
        m = re.fullmatch(r"running \(([a-z_]{1,20})\)", out)
        return f"crashed ({m.group(1) if m else 'unknown'})"
    return out if valid_outcome(out) else "unknown"   # a word a state made up that no reader accepts is `unknown`, which the report counts apart


ROOT = Path(__file__).resolve().parent.parent
factory_commit = revision.factory_commit   # moved to `revision`, which the CLI and `stats` can use too; a row keeps the field and its meaning


# What `nodes.partial_reasons` says, by the start of each sentence, as the short code a row keeps (a row never holds the sentence).
PARTIAL_CODES = (("unfixed_findings", r"\d+ serious finding\(s\) of the review left unfixed"), ("idea_claim_unsettled", r"\d+ claim\(s\) that the PRD disagrees with the idea"),
                 ("prd_contradiction_unsettled", r"\d+ contradiction\(s\) inside the PRD"), ("idea_contradicted", r"\d+ statement\(s\) of the idea that the PRD contradicts"),
                 ("holdout_fail", r"\d+ holdout scenario\(s\) fail"), ("holdout_skipped", r"holdout scenarios were switched on but none ran"),
                 ("amended_unchecked", r"\d+ amended criteria have no hidden check"),
                 ("spec_conflict", r"\d+ issue\(s\) blocked by a claimed spec conflict"), ("dependency", r"\d+ issue\(s\) blocked by a dependency"),
                 ("blocked", r"\d+ issue\(s\) blocked$"), ("open", r"\d+ issue\(s\) open$"), ("deferred", r"\d+ issue\(s\) deferred$"),
                 ("unclaimed", r"\d+ acceptance criteria claimed by no issue"), ("review_cap", r"the review ended at its round cap"),
                 ("review_budget", r"the review stopped for budget"),
                 ("undiscriminated", r"\d+ change criteria have no hidden check"), ("bug_unfixed", r"the reproduction of the bug (?:still fails|is not run)"), ("no_regression_suite", r"the change keeps behaviour but nothing checked"),
                 ("dropped_edits", r"\d+ change\(s\) to files of the owner's that this run cannot deliver"), ("clean_scenarios", r"\d+ hidden scenario\(s\) pass on the work branch and fail on the delivered tree"),
                 ("clean_red", r"the delivered tree does not pass the project's tests"), ("clean_unsound", r"the delivered tree is not sound"))
PARTIAL_NAMES = frozenset({"other", *(c for c, _ in PARTIAL_CODES)})


def partial_codes(state: dict) -> list[str]:
    """The reasons a build is partial (`state["partial_reasons"]`), as codes, each once, in order; a sentence no pattern knows is `other`."""
    reasons = state.get("partial_reasons")
    out: list[str] = []
    for r in reasons if isinstance(reasons, list) else []:
        code = next((c for c, pat in PARTIAL_CODES if isinstance(r, str) and re.match(pat, r)), "other")
        if code not in out:
            out.append(code)
    return out[:len(PARTIAL_NAMES)]


def outcome_counts(state: dict, key: str) -> dict[str, int]:
    """How many times each outcome happened in `state[key]` (a dict of issue name to the list of that issue's outcomes, as `red_checks` is)."""
    counts: dict[str, int] = {}
    per = state.get(key)
    for outcomes in per.values() if isinstance(per, dict) else []:
        for o in outcomes if isinstance(outcomes, list) else []:
            if isinstance(o, str) and OUTCOME_RE.fullmatch(o):
                counts[o] = counts.get(o, 0) + 1
    return dict(sorted(counts.items())[:MAX_OUTCOMES])


def _figure(v: object, top: float = 1e9) -> float | None:
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= top else None


def row_extras(state: dict) -> dict:
    """The C.3 fields of a row, from the trial's own final state ({} gives the empty values): the stack and services it was built with,
    the factory commit, the quality the gate measured (`quality["coverage"]`; the mutation score is the check's `mutation_last["score"]`),
    why a partial build is partial, how often the red check and the frozen-test check found what, the seconds of the gates, the hidden
    scenarios and the sessions, and the sessions' number and denied calls (as `factory stats` counts them)."""
    quality = state.get("quality") if isinstance(state.get("quality"), dict) else {}
    last = state.get("mutation_last") if isinstance(state.get("mutation_last"), dict) else {}
    seconds = state.get("node_seconds") if isinstance(state.get("node_seconds"), dict) else {}
    split = {k: round(sum(_figure(per.get(k)) or 0.0 for per in seconds.values() if isinstance(per, dict)), 1) for k in ("gate", "holdout", "session")}
    sessions = [x for x in (state.get("sessions") if isinstance(state.get("sessions"), list) else []) if isinstance(x, dict)]
    wanted = state.get("services")
    return {"stack": state["stack"] if isinstance(state.get("stack"), str) and stacks.NAME_RE.fullmatch(state["stack"]) else None,
            "services": [w for w in wanted if isinstance(w, str) and w in services.KNOWN] if isinstance(wanted, list) else [],
            "factory_commit": factory_commit(), "coverage": _figure(quality.get("coverage")), "mutation": _figure(last.get("score")),
            "partial_reasons": partial_codes(state), "red_checks": outcome_counts(state, "red_checks"),
            "frozen_checks": outcome_counts(state, "frozen_checks"), "gate_s": split["gate"], "holdout_s": split["holdout"],
            "session_s": split["session"], "sessions": len(sessions), "denials": sum(_count(x.get("denials")) or 0 for x in sessions)}


def make_row(sweep: str, idea: dict, variant: str, k: int, slug: str, state: dict, graded: dict, wall_s: float,
             crashed: bool = False, why: str = "") -> dict:
    """One trial's row. Only ids and counts of the scenarios; the figures are the run's own."""
    total = len(idea["scenarios"])
    res = graded["results"] or []
    passed = sum(r["ok"] for r in res)
    ho = state.get("holdout") if isinstance(state.get("holdout"), dict) else {}
    return {"sweep": sweep, "idea": idea["id"], "variant": variant, "trial": k, "slug": slug,
            "outcome": outcome_of(state, crashed), "graded_from": graded["from"], "why": why or "",
            "passed": passed, "total": total, "pass_fraction": round(passed / total, 4) if total else 0.0,
            "success": bool(total) and passed == total,
            "failing": [r["id"] for r in res if not r["ok"]] if res else [s["id"] for s in idea["scenarios"]],
            "cost_usd": round(_money(state.get("cost_usd")), 4), "wall_s": round(wall_s, 1),
            "ho_passed": _count(ho.get("passed")), "ho_total": _count(ho.get("total")), **row_extras(state)}


def _write_manifest(sweep_dir: Path, manifest: dict) -> None:
    safefs.atomic_write(sweep_dir / MANIFEST, json.dumps({k: v for k, v in manifest.items() if k != "unreadable"}, indent=2))   # what the reader found unreadable is not kept


def _append(sweep_dir: Path, row: dict) -> None:
    path = sweep_dir / RESULTS
    lead = ""
    try:
        with open(path, "rb") as f:   # a row torn by a crash must not swallow the next one
            f.seek(0, 2)
            if f.tell():
                f.seek(-1, 2)
                lead = "" if f.read(1) == b"\n" else "\n"
    except OSError:
        pass
    with open(path, "a") as f:
        f.write(lead + json.dumps(row, sort_keys=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def refuse_unsafe(cfg: dict) -> None:
    if (cfg.get("sandbox") or {}).get("mode", "off") != "bwrap":
        raise BenchError("refusing to start: the sandbox is off. The bench scenarios are only secret from a build while "
                         "[sandbox] mode = \"bwrap\"")
    if reason := sandbox.available():
        raise BenchError(f"refusing to start: bwrap is not usable: {reason}")
    home = Path.home().resolve()
    if not sandbox._covers(home, ROOT):   # the sandbox hides the home and not the rest of the disk: `.git` of a checkout, and the worktrees beside it, hold the scenarios
        raise BenchError(f"refusing to start: the factory's checkout ({ROOT}) is outside the home directory ({home}) that the sandbox hides from a build, "
                         "so its git history and its other worktrees, which hold the owner's scenarios and references, would be readable by one. "
                         "Run the bench from a checkout under the home")


def fingerprint(idea: dict) -> str:
    """A hash of an idea's text and scenarios: a resumed sweep must grade with what it began with. It stays in the
    sweep directory, which no build can read, and is not reversible to a scenario. What `bench.toml` says counts (as the idea declares it,
    not as `--stack` changed it: the sweep's manifest keeps that). A ticket case (`benchchange`) hashes as its own."""
    if idea.get("kind") == "change":
        from . import benchchange
        return benchchange.fingerprint(idea)
    parts: list = [idea["text"], idea["scenarios"]]
    if meta := {k: idea[k] for k in META_KEYS if idea.get(k)}:   # an idea without a `bench.toml` hashes as it always did
        parts.append(meta)
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def bench_root(cfg: dict) -> Path:
    return Path(cfg["builds_dir"]).expanduser() / "bench"


def _plan_of(ideas: list[str], names: list[str], trials: int) -> list[tuple[str, str, int]]:
    return [(i, v, k) for i in ideas for v in names for k in range(1, trials + 1)]


def _number(v: object, top: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= top


def read_manifest(sweep_dir: Path, sweep: str, reading: bool = False) -> dict:
    """The manifest of `sweep`, checked: it is a file on disk that anything may have changed, so every field is bounded
    and the trial list must be exactly the one the ideas and the trial count imply. BenchError when it is not.
    `reading=True` (the report) also takes a manifest written before the idea fingerprints existed: it is only read, never
    resumed from."""
    def refuse(why: str):
        raise BenchError(f"sweep {sweep}: {MANIFEST} {why}")
    try:
        m = json.loads(safefs.read(sweep_dir, MANIFEST, MAX_MANIFEST).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        refuse("is missing, too large or not JSON")
    if not isinstance(m, dict) or m.get("sweep") != sweep:
        refuse("is not this sweep's")
    profile, trials, ideas = m.get("profile"), m.get("trials"), m.get("ideas")
    if profile is not None and not (isinstance(profile, str) and 0 < len(profile) <= 64):
        refuse("has a bad profile")
    if not (isinstance(trials, int) and not isinstance(trials, bool) and 1 <= trials <= MAX_TRIALS):
        refuse("has a bad trial count")
    if not (isinstance(ideas, list) and 1 <= len(ideas) <= MAX_IDEAS and all(isinstance(i, str) and NAME_RE.fullmatch(i) for i in ideas)
            and len(set(ideas)) == len(ideas)):
        refuse("has bad idea names")
    if m.get("stack") is not None and not (isinstance(m["stack"], str) and stacks.NAME_RE.fullmatch(m["stack"])):
        refuse("has a bad stack")
    if m.get("kind") not in (None, "change"):
        refuse("has a bad kind")
    names, vprints = m.get("variants"), m.get("variant_prints", {})
    if not (isinstance(names, list) and 1 <= len(names) <= MAX_VARIANTS and len(set(map(str, names))) == len(names)
            and all(isinstance(v, str) and (v == BASE_VARIANT or variants.NAME_RE.fullmatch(v)) for v in names)):
        refuse("has bad variant names")
    if not (isinstance(vprints, dict) and set(vprints) == set(names) - {BASE_VARIANT}
            and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in vprints.values())):
        refuse("has bad variant fingerprints")
    if not (_number(m.get("budget_usd"), MAX_USD) and _number(m.get("ceiling_usd"), MAX_USD * MAX_TRIALS * MAX_IDEAS)):
        refuse("has a bad budget")
    prints = m.get("fingerprints")
    older = reading and "fingerprints" not in m
    if not older and not (isinstance(prints, dict) and set(prints) == set(ideas)
                          and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in prints.values())):
        refuse("has bad idea fingerprints")
    plan, items = _plan_of(ideas, names, trials), m.get("items")
    if not (isinstance(items, list) and len(items) == len(plan)):
        refuse("does not list the trials it should")
    unreadable: list[str] = []
    for item, (idea, variant, k) in zip(items, plan, strict=True):   # len(items) == len(plan), checked above
        if not (isinstance(item, dict) and item.get("idea") == idea and item.get("variant") == variant
                and item.get("trial") == k and item.get("slug") == trial_slug(sweep, idea, variant, k)):
            refuse("lists a trial that is not what the sweep plans")
        if item.get("status") not in STATUSES or not (item.get("outcome") is None or valid_outcome(item["outcome"])):
            # the identity of the item is the plan's; its status or outcome is a field a crash or an edit may have spoiled: that item is read as
            # not begun and said so, and the trials around it are still reported and resumed
            unreadable.append(f"{item['slug']}: status {stats.line(item.get('status'))[:30]!r}, outcome {stats.line(item.get('outcome'))[:40]!r}")
            item["status"], item["outcome"] = "pending", None
    m["unreadable"] = unreadable
    return m


def _row_ok(row: object, item: dict) -> bool:
    if isinstance(row, dict) and row.get("kind") == "change":   # a ticket sweep's row (`benchchange`)
        from . import benchchange
        return benchchange.row_ok(row, item)
    if not (isinstance(row, dict) and set(BASE_ROW_KEYS) <= set(row) <= set(ROW_KEYS)):   # a row of before C.3 has no new key
        return False
    if not (row["slug"] == item["slug"] and row["idea"] == item["idea"] and row["variant"] == item["variant"]
            and row["trial"] == item["trial"]):
        return False
    failing = row["failing"]
    return (valid_outcome(row["outcome"])
            and _count(row["passed"]) is not None and _count(row["total"]) is not None
            and isinstance(failing, list) and len(failing) <= 10_000 and all(isinstance(f, str) and len(f) <= 100 for f in failing)
            and isinstance(row["success"], bool) and _number(row["cost_usd"], 1e9) and _number(row["wall_s"], 1e9)
            and _number(row["pass_fraction"], 1) and isinstance(row["graded_from"], str) and len(row["graded_from"]) <= 10
            and all(row[k] is None or _count(row[k]) is not None for k in ("ho_passed", "ho_total")) and _extras_ok(row))


def _extras_ok(row: dict) -> bool:
    """The C.3 fields a row has, each checked (a row is a line of a file anything may have changed); a row without them is fine."""
    def has(key: str, ok: Callable[[object], bool]) -> bool:
        return key not in row or ok(row[key])
    names = lambda v: (isinstance(v, list) and len(v) <= 10 and all(isinstance(x, str) and stacks.NAME_RE.fullmatch(x) for x in v))
    counts = lambda v: (isinstance(v, dict) and len(v) <= MAX_OUTCOMES
                        and all(isinstance(k, str) and OUTCOME_RE.fullmatch(k) and _count(n) is not None for k, n in v.items()))
    return (has("why", lambda v: isinstance(v, str) and len(v) <= MAX_WHY) and has("stack", lambda v: v is None or (isinstance(v, str) and bool(stacks.NAME_RE.fullmatch(v)))) and has("services", names)
            and has("factory_commit", lambda v: v is None or (isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{40}(\+dirty)?", v))))
            and has("coverage", lambda v: v is None or _number(v, 1e9)) and has("mutation", lambda v: v is None or _number(v, 1e9))
            and has("partial_reasons", lambda v: isinstance(v, list) and len(v) <= len(PARTIAL_NAMES) and all(x in PARTIAL_NAMES for x in v))
            and has("red_checks", counts) and has("frozen_checks", counts)
            and all(has(k, lambda v: _number(v, 1e9)) for k in ("gate_s", "holdout_s", "session_s"))
            and all(has(k, lambda v: _count(v) is not None) for k in ("sessions", "denials")))


def read_rows(sweep_dir: Path, manifest: dict, repair: bool = True, unreadable: list[str] | None = None) -> dict[str, dict]:
    """Each trial's first valid row, by slug. Anything else in the file (a torn last line, a row of another sweep, a
    second row for a trial) is data to ignore, and the file is rewritten without it so that every later reader sees
    one row per trial. `repair=False` (the report) only reads: a sweep may be running, and the file is not its reader's to
    rewrite."""
    items = {i["slug"]: i for i in manifest["items"]}
    try:
        raw = safefs.read(sweep_dir, RESULTS, MAX_RESULTS, clip=True).decode("utf-8", "replace")
    except FileNotFoundError:
        return {}
    except OSError:
        raise BenchError(f"sweep {manifest['sweep']}: {RESULTS} is not a regular file") from None
    rows: dict[str, dict] = {}
    lines = raw.splitlines()
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            if unreadable is not None and line.strip():   # a row torn by a crash, or text that is no row: said, with what it holds
                unreadable.append(f"a line of {RESULTS} that is not JSON: {stats.line(line)[:60]!r}")
            continue
        slug = row.get("slug") if isinstance(row, dict) else None
        if isinstance(slug, str) and slug in items and slug not in rows and _row_ok(row, items[slug]):
            rows[slug] = row
        elif unreadable is not None and isinstance(slug, str) and slug in items and slug not in rows:
            unreadable.append(f"the row of {slug}: {stats.line(line)[:60]!r}")   # of a trial the sweep plans, and not a row this reader accepts
    if repair and (len(rows) != len(lines) or (raw and not raw.endswith("\n"))):
        safefs.atomic_write(sweep_dir / RESULTS, "".join(json.dumps(r) + "\n" for r in rows.values()))
    return rows


class _SweepLock:
    """One process at a time works on a sweep: `cli.Lock`, the kernel's lock on the open file, which a killed process releases at once (the pid in the file is only a note)."""

    def __init__(self, sweep_dir: Path):
        from .cli import Lock   # cli imports this module
        self.lock = Lock(sweep_dir, sweep_dir)

    def __enter__(self):
        try:
            self.lock.__enter__()
        except SystemExit as e:
            raise BenchError(f"refusing to start: {e.code}") from None

    def __exit__(self, *exc):
        self.lock.__exit__(*exc)


def _run_trial_once(cfg: dict, sweep: str, sweep_dir: Path, item: dict, idea: dict, profile: str | None, budget: float,
                    run_trial: Callable[[Path, dict, dict], int], out: Callable[[str], None] = lambda text: None) -> dict:
    """Build (or finish building) one trial, grade it, return its row. A trial that ended (shipped or failed) is only
    graded; one that stopped midway continues from its saved state; one that never saved a state starts again."""
    if idea.get("kind") == "change":   # a ticket case: a queue of change runs, graded by the owner's checkers
        from . import benchchange
        return benchchange.run_trial(cfg, sweep, sweep_dir, item, idea, profile, budget, run_trial, out)
    slug, k, variant = item["slug"], item["trial"], item["variant"]
    ws = sweep_dir / slug
    crashed, build = False, True
    try:
        state = stats.read_state(sandbox.run_dir(cfg, ws.resolve()), "state.json")
        if state.get("slug") != slug:
            raise ValueError("another run's state")
        if state.get("node") == FAILED and state.get("failure_machine") is True and isinstance(state.get("failed_at"), str):
            reopen(state)   # stopped by the machine (the factory's failure, not the idea's): it goes on at the node it failed at
        build = state.get("node") not in (END, FAILED)   # a failed trial is finished: its failure is the result
    except ValueError as e:
        if str(e) == "no state file":
            state = {"slug": slug, "idea": idea["text"], "profile": profile, "cost_usd": 0.0, "budget_usd": budget}
            if idea.get("stack"):
                state["stack"] = idea["stack"]   # as `factory new --stack` sets it: fixed for the run, intake pins its definition and probes its tools
            if idea.get("services"):
                state["services"] = list(idea["services"])   # as `factory new --service` does, pinned to the image config.toml names now
                state["service_images"] = services.pinned_images(cfg, state["services"])
                state["service_specs"] = services.pinned_specs(cfg, state["services"])
            if ws.exists():
                safefs.remove_tree(ws)
            ws.mkdir()
        else:
            state, build, crashed = {}, False, True   # unreadable: recorded as an error, not repaired or dropped
    started = time.monotonic()
    cause = ""
    if build:
        try:
            state.pop("gates", None)   # a trial runs unattended: whatever the configuration or the state says, no gate stops it
            run_trial(ws.resolve(), state, {**cfg, "gates": {}, "retro": {}})   # nor does a trial run a retro: the owner switches that on for real runs only
        except (Exception, SystemExit) as e:   # a trial that cannot even run is a failed trial, not a missing one
            crashed = True
            cause = stats.line(str(e.code).splitlines()[0] if isinstance(e, SystemExit) and isinstance(e.code, str) and e.code.strip()
                               else type(e).__name__)   # a refusal's own words (`sys.exit(message)`); an exception only by its name: its text could name the bench directory
    wall = time.monotonic() - started
    try:
        final = stats.read_state(sandbox.run_dir(cfg, ws.resolve()), "state.json")
    except ValueError:
        final = {}
    unfinished = False
    try:
        graded = grade(cfg, ws.resolve(), final, idea["scenarios"], wanted=idea)
    except sandbox.EnvironmentFailed:   # the sandbox wrapper could not start a command: the machine's failure, not a product that scores zero
        graded, unfinished = zero("the sandbox wrapper could not start a command, so the build was not graded; `bench resume` grades it again"), True
    except Exception as e:   # the name of the failure only: an exception's text could name the bench directory
        graded = zero(type(e).__name__)
    why = ""
    if graded.get("why"):   # said once, here (the run command that cannot take arguments, why the build could not be graded)
        why = stats.line(graded["why"])
        if graded.get("results") is None and graded.get("from") == "none":   # nothing to grade: say what the run ended with, as its first line
            first = str(final.get("failure") or "").strip().splitlines()[:1]
            ended = stats.line(first[0]) if first else cause
            if ended:
                why = f"{why}; the run ended: {ended}"[:MAX_WHY]
        out(f"  {idea['id']} t{k}: not graded as it should be: {why}")
    row = make_row(sweep, idea, variant, k, slug, final, graded, wall, crashed, why)
    if unfinished:   # as a trial the factory stopped itself: counted apart from the idea's trials (`benchreport.crashed`) and graded again by `bench resume` (`resumable`)
        row["outcome"] = "stopped"
    return row


def _drop_row(sweep_dir: Path, slug: str) -> None:
    """The file of rows without the row of `slug` (a trial that is to be built again: the first valid row of a trial is the one that counts)."""
    path = sweep_dir / RESULTS
    keep = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict) and row.get("slug") != slug:
            keep.append(line)
    safefs.atomic_write(path, "".join(line + "\n" for line in keep))


def benchchange_line(row: dict) -> str:
    from . import benchchange
    return benchchange.line_of(row)


def _drive(cfgs: dict[str, dict], sweep: str, sweep_dir: Path, manifest: dict, ideas: dict[str, dict],
           run_trial: Callable[[Path, dict, dict], int], out: Callable[[str], None], redo: bool = False) -> list[dict]:
    """Every trial of the manifest, in order, until each has a row (`cfgs`: each variant's configuration). The row
    is the record that a trial is finished: a trial with a row is never run again, and the manifest follows the rows, not the other way round."""
    have = read_rows(sweep_dir, manifest)
    try:
        for item in manifest["items"]:
            row = have.get(item["slug"])
            if row is not None and redo and resumable(row):   # it did not finish for a reason that is not the idea's: from its saved state
                out(f"  {item['idea']} t{item['trial']}: was {row['outcome']}: going on")
                _drop_row(sweep_dir, item["slug"])
                have.pop(item["slug"])
                row = None
            if row is None:
                item["status"] = "running"
                _write_manifest(sweep_dir, manifest)
                row = _run_trial_once(cfgs[item["variant"]], sweep, sweep_dir, item, ideas[item["idea"]], manifest["profile"],
                                      manifest["budget_usd"], run_trial, out)
                _append(sweep_dir, row)   # the trial is finished from here, whatever happens to the manifest
                have[item["slug"]] = row
                out(f"  {item['idea']} t{item['trial']}: " + (benchchange_line(row) if row.get("kind") == "change" else
                    f"{row['passed']}/{row['total']} scenarios, {row['outcome']}, ${row['cost_usd']:.2f}, {row['wall_s']:.0f}s"))
            if item["status"] != "done" or item.get("outcome") != row["outcome"]:
                item["status"], item["outcome"] = "done", row["outcome"]
                _write_manifest(sweep_dir, manifest)
    except KeyboardInterrupt:
        out(f"interrupted: finished trials are kept. Continue with: bin/factory bench resume {sweep}")
        raise
    rows = [have[i["slug"]] for i in manifest["items"]]
    out(f"sweep {sweep}: {sum(r['success'] for r in rows)}/{len(rows)} trials passed every {'check' if manifest.get('kind') == 'change' else 'scenario'}; rows in {sweep_dir / RESULTS}")
    return rows


def load_variants(cfg: dict, names: list[str]) -> dict[str, dict]:
    """The checked variant of each non-base name. Anything wrong is a BenchError, before anything is spent."""
    try:
        return {n: variants.load(cfg, n) for n in names if n != BASE_VARIANT}
    except variants.VariantError as e:
        raise BenchError(str(e)) from None


def _variant_cfgs(cfg: dict, names: list[str], loaded: dict[str, dict]) -> dict[str, dict]:
    return {n: variants.apply(cfg, loaded.get(n)) for n in names}


def run_sweep(cfg: dict, idea_names: list[str] | None, trials: int, profile: str | None, max_spend: float | None,
              run_trial: Callable[[Path, dict, dict], int], out: Callable[[str], None] = print,
              variant_names: list[str] | None = None, stack: str | None = None, changes: list[str] | None = None) -> tuple[str, list[dict]]:
    """Build and grade every idea `trials` times under each variant (default: the configuration as it is), one trial
    after another. Returns the sweep id and its rows. `stack` builds every idea that names a stack in this one (a matrix of
    stacks is one sweep of each, compared with `bench report --against`). `changes` (case names, `[]` for every case; `benchchange`) sweeps ticket cases
    in the place of ideas: each trial is a queue of change runs, graded by the owner's checkers; the budget is per ticket."""
    refuse_unsafe(cfg)
    if not 1 <= trials <= MAX_TRIALS:
        raise BenchError(f"--trials must be between 1 and {MAX_TRIALS} (got {trials})")
    kind = "change" if changes is not None else None
    if kind:
        from . import benchchange
        if idea_names or stack is not None:
            raise BenchError("--changes sweeps ticket cases: it takes no ideas and no --stack")
    names = (changes or benchchange.list_cases(cfg)) if kind else (idea_names or list_ideas(cfg))
    if not names:
        raise BenchError(f"no cases in {benchchange.changes_dir(cfg)}" if kind else f"no ideas in {ideas_dir(cfg)}")
    if stack is not None and not stacks.NAME_RE.fullmatch(stack):
        raise BenchError(f"--stack {stack!r} is not the name of a stack (lower case letters, digits, - and _)")
    declared = [benchchange.load_case(cfg, n) if kind else load_idea(cfg, n) for n in dict.fromkeys(names)]   # every idea is checked before anything is spent
    ideas = [with_stack(i, stack) for i in declared]
    check_ideas(cfg, ideas)
    if kind:
        benchchange.check_cases(cfg, ideas)
    vnames = list(dict.fromkeys(variant_names or [BASE_VARIANT]))
    if len(ideas) > MAX_IDEAS:
        raise BenchError(f"too many ideas ({len(ideas)} > {MAX_IDEAS})")
    if len(vnames) > MAX_VARIANTS:
        raise BenchError(f"too many variants ({len(vnames)} > {MAX_VARIANTS})")
    loaded = load_variants(cfg, vnames)
    budget = float(cfg.get("change_budget_usd", 10.0)) if kind else float(cfg["total_budget_usd"])   # a ticket case's budget is per ticket
    limit = max_spend if max_spend is not None else float(cfg.get("bench_max_spend_usd", 50.0))
    if not math.isfinite(budget) or budget < 0 or budget > MAX_USD:
        raise BenchError(f"invalid per-trial budget: {budget!r}")
    if not math.isfinite(limit) or limit < 0:
        raise BenchError(f"--max-spend must be a finite non-negative number (got {limit!r})")
    total = benchchange.ceiling(ideas, trials, len(vnames), budget) if kind else ceiling(len(ideas), trials, len(vnames), budget)
    per = f" x {len(vnames)} variants" if len(vnames) > 1 else ""
    out(benchchange.ceiling_line(ideas, trials, len(vnames), total, limit) if kind else
        f"spend ceiling: {len(ideas)} ideas x {trials} trials{per} x ${budget:.2f} = ${total:.2f} (limit ${limit:.2f})")
    if total > limit:
        raise BenchError(f"refusing to start: the ceiling ${total:.2f} is above --max-spend ${limit:.2f}")
    sweep = new_sweep_id()
    sweep_dir = bench_root(cfg) / sweep
    plan = _plan_of([i["id"] for i in ideas], vnames, trials)
    for idea, variant, k in plan:   # a slug names the run state and the holdout store: nobody else may hold it
        slug = trial_slug(sweep, idea, variant, k)
        if (sweep_dir / slug).exists() or sandbox.run_dir(cfg, sweep_dir / slug).parent.exists():
            raise BenchError(f"refusing to start: {slug} already exists")
    sweep_dir.mkdir(parents=True)
    manifest = {"sweep": sweep, "profile": profile, "trials": trials, "variants": vnames,
                "variant_prints": {n: v["print"] for n, v in loaded.items()},
                "ideas": [i["id"] for i in ideas], "budget_usd": budget, "ceiling_usd": total,
                "fingerprints": {i["id"]: fingerprint(i) for i in declared}, "stack": stack, **({"kind": kind} if kind else {}),
                "items": [{"idea": i, "variant": v, "trial": k, "slug": trial_slug(sweep, i, v, k), "status": "pending"}
                          for i, v, k in plan]}
    _write_manifest(sweep_dir, manifest)
    with _SweepLock(sweep_dir):
        return sweep, _drive(_variant_cfgs(cfg, vnames, loaded), sweep, sweep_dir, manifest, {i["id"]: i for i in ideas},
                             run_trial, out)


def resume_sweep(cfg: dict, sweep: str, run_trial: Callable[[Path, dict, dict], int],
                 out: Callable[[str], None] = print) -> tuple[str, list[dict]]:
    """Finish a sweep that stopped: trials with a row are kept as they are, one that stopped midway continues from its
    saved state, the rest are built. A trial that failed has a row and is not retried. Returns the sweep id and all rows."""
    refuse_unsafe(cfg)
    sweep_dir = bench_root(cfg) / sweep
    if not SWEEP_RE.fullmatch(sweep) or not sweep_dir.is_dir():
        raise BenchError(f"no sweep {sweep!r} in {bench_root(cfg)}")
    with _SweepLock(sweep_dir):
        manifest = read_manifest(sweep_dir, sweep)
        cfg = {**cfg, "total_budget_usd": manifest["budget_usd"]}   # the sweep's own per-trial budget, not today's profile
        unreadable: list[str] = []
        done = read_rows(sweep_dir, manifest, unreadable=unreadable)
        for text in [*manifest.get("unreadable", []), *unreadable]:
            out(f"  not readable, so not counted (the trial is built again if it has no row): {text}")
        left = [i for i in manifest["items"] if i["slug"] not in done or resumable(done[i["slug"]])]
        if manifest.get("kind") == "change":   # a sweep of ticket cases: the fingerprint below is the proof that a case is what it was, so it is not validated again
            from . import benchchange
            ideas = {n: benchchange.load_case(cfg, n, validate=False) for n in manifest["ideas"] if any(i["idea"] == n for i in left)}
        else:
            ideas = {n: load_idea(cfg, n) for n in manifest["ideas"] if any(i["idea"] == n for i in left)}
        for n, idea in ideas.items():
            if fingerprint(idea) != manifest["fingerprints"][n]:
                raise BenchError(f"idea {n} has changed since sweep {sweep} began: results compare only within one version "
                                 f"of the ideas and scenarios. Restore it, or start a new sweep")
        ideas = {n: with_stack(idea, manifest.get("stack")) for n, idea in ideas.items()}   # the sweep's own --stack
        check_ideas(cfg, list(ideas.values()))
        if manifest.get("kind") == "change":
            benchchange.check_cases(cfg, list(ideas.values()))
        need = [v for v in manifest["variants"] if any(i["variant"] == v for i in left)]
        loaded = load_variants(cfg, need)   # a variant is read again, and must be what it was when the sweep began
        for v, var in loaded.items():
            if var["print"] != manifest["variant_prints"][v]:
                raise BenchError(f"variant {v} has changed since sweep {sweep} began (its file, or the prompts or plugin "
                                 f"directory it names): results compare only within one version of the variants. "
                                 f"Restore it, or start a new sweep")
        out(f"resuming sweep {sweep}: {len(manifest['items']) - len(left)} of {len(manifest['items'])} trials are finished")
        return sweep, _drive(_variant_cfgs(cfg, manifest["variants"], loaded), sweep, sweep_dir, manifest, ideas, run_trial, out, redo=True)


def main_resume(load_config: Callable[[str | None], dict], args, run_trial: Callable[[Path, dict, dict], int]) -> int:
    """`factory bench resume <sweep>`: the sweep's own profile is read from its manifest."""
    try:
        cfg = load_config(None)
        profile = None
        sweep_dir = bench_root(cfg) / args.sweep
        if SWEEP_RE.fullmatch(args.sweep) and sweep_dir.is_dir():
            profile = read_manifest(sweep_dir, args.sweep)["profile"]
        if profile:
            cfg = load_config(profile)
        resume_sweep(cfg, args.sweep, run_trial)
    except BenchError as e:
        print(str(e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def main_run(cfg: dict, args, run_trial: Callable[[Path, dict, dict], int]) -> int:
    names = [n for n in (args.ideas or "").split(",") if n] or None
    changes = [n for n in args.changes.split(",") if n] if getattr(args, "changes", None) is not None else None   # `--changes` alone is every case
    try:
        run_sweep(cfg, names, args.trials, args.profile, args.max_spend, run_trial, variant_names=args.variant or None,
                  stack=getattr(args, "stack", None), changes=changes)
    except BenchError as e:
        print(str(e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
