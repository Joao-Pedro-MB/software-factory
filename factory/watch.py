"""The unattended queue (`factory watch DIR`): every `.md` or `.txt` file of a directory is one piece of work, run by itself under an exclusive lock.

A spec is a new project unless its first lines say otherwise:

    ---
    kind: bug              # new (the default without a repository), feature or bug
    repo: ~/code/shop      # the project to change (feature, bug); `--repo` names it for the whole queue
    ---
    The total is wrong when a cart has two coupons...

The other keys are `base`, `test_cmd`, `red_baseline`, `issue` (an issue of the project, read with `gh` or `glab`), `ai_rules_read` (true: the project's
rules about AI-written contributions were read, so `--open-pr` may open its pull request), `stack` (new) and `budget`.

What this module promises whoever is away: a spec is judged once and its outcome and reason are kept (`.watch-state.json`); a run that a crash or a reboot
cut off is taken up where it was, not started again; a fault of the machine (a login, the sandbox, a service, a configuration that is refused) is nobody's
failure: the spec stays, and the queue waits longer each time (a single pass tries the next spec, and ends after two such faults in a row); and with `--max-spend` a spec is started only when all it may cost still fits."""
from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from . import change, safefs, sandbox, solve, stacks, webhook
from .graph import END, FAILED, reopen

SPEC_SUFFIXES = (".md", ".markdown", ".txt")
STATE_FILE = ".watch-state.json"
LOCK_FILE = ".watch.lock"
KINDS = ("new", "feature", "bug")
KEYS = ("kind", "repo", "base", "test_cmd", "red_baseline", "issue", "ai_rules_read", "stack", "budget")
CHANGE_KEYS = ("repo", "base", "test_cmd", "red_baseline", "issue", "ai_rules_read")   # they say nothing of a new project
OK, PARTIAL, FAILURE, PAUSED, MACHINE, BLOCKED, RUNNING = "ok", "partial", "failed", "paused", "machine", "blocked", "running"
MAX_ATTEMPTS = 3          # runs of a failed spec under `--retry-failed`, the first included
MAX_FAULTS = 5            # faults of the machine on one spec, each with another spec that ran since the one before, before it is set aside (`blocked`); also the times the queue may be killed while one spec runs
BACKOFF_S = (60.0, 1800.0)   # the first wait after a fault of the machine, and the longest
SETTLE_S = 2.0            # a file changed this recently may still be being written
EXIT_MACHINE = 75         # `--once` had a fault of the machine: nothing is wrong with the specs, run it again (EX_TEMPFAIL)
EXIT_CEILING = 4
EXIT_STOPPED = 130        # `--once` was interrupted (Ctrl-C, SIGTERM): not every spec was looked at


@dataclass(frozen=True)
class Outcome:
    """How one run of a spec ended. `final`: running it again as it is cannot end otherwise. `told`: the run has notified the operator itself."""
    status: str
    reason: str = ""
    slug: str = ""
    result: str = ""          # the branch, the pull request or the workspace
    cost_usd: float = 0.0
    final: bool = False
    told: bool = False
    done: bool = False        # the change itself is finished: only its pull request is missing, which says nothing of the next spec
    ai_rules_unread: bool = False   # refused only for its pull request: a queue without `--open-pr` runs it


@dataclass(frozen=True)
class WatchSummary:
    processed: tuple[str, ...]
    succeeded: tuple[str, ...]
    failed: tuple[str, ...]
    gc_runs: int
    partial: tuple[str, ...] = ()
    stopped: str = ""         # MACHINE: a spec of a single pass had a fault of the machine; "ceiling" or "signal": the queue ended before its specs did

    @property
    def exit_code(self) -> int:
        """75 when a single pass had a fault of the machine and 130 when it was interrupted, else 1 when a spec failed, else what `stopped` says, else 2 when one is partial, else 0."""
        if self.stopped in (MACHINE, "signal"):
            return EXIT_MACHINE if self.stopped == MACHINE else EXIT_STOPPED
        if self.failed:
            return 1
        return {"ceiling": EXIT_CEILING}.get(self.stopped) or (2 if self.partial else 0)


class SpecError(Exception):
    """A spec that cannot be run as it is written: the message says what to change."""


@dataclass(frozen=True)
class Spec:
    name: str
    text: str                 # the request, without the front matter
    sha: str
    kind: str = "new"
    explicit: bool = False    # the spec itself says its kind
    repo: str = ""
    base: str | None = None
    test_cmd: str | None = None
    red_baseline: bool = False
    issue: str = ""
    stack: str | None = None
    budget: float | None = None
    queue: str = ""           # the directory the spec was read from
    ai_rules_read: bool = False


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def _spec_sha(path: Path) -> str:
    try:
        return _sha(path.read_bytes())
    except OSError:
        return ""


def _value(text: str) -> str:
    """The value of a key: what one pair of quotes around it holds, or the text up to a comment (` # ...`; `issue: #12` has none)."""
    text = text.strip()
    if m := re.fullmatch(r"""(["'])(.*?)\1(?:\s+#.*)?""", text):
        return m.group(2)
    return re.split(r"(?:^|\s)#(?=\s|$)", text)[0].strip()


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    """(`key: value` lines, the rest) of a text that begins with a `---` block with at least one key of `KEYS`; ({}, text) for any other: a document
    may have front matter of its own. A key that is not known is refused beside one that is: a misspelt `budget` must not be ignored."""
    lines = text.lstrip("\ufeff").splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines or lines[0].strip() != "---" or "---" not in (rest := [ln.strip() for ln in lines[1:]]):
        return {}, text
    end = rest.index("---")
    found: dict[str, str] = {}
    for ln in rest[:end]:
        key, colon, value = ln.partition(":")
        if colon and key.strip():
            found[key.strip().lower().replace("-", "_")] = _value(value)
    if not set(found) & set(KEYS):
        return {}, text
    if unknown := sorted(set(found) - set(KEYS)):
        raise SpecError(f"unknown key(s) {', '.join(unknown)} (the keys are {', '.join(KEYS)})")
    return found, "\n".join(lines[end + 2:])


def read_spec(path: Path, default_repo: str = "") -> Spec:
    """The spec of a file. SpecError when it says something that cannot be followed."""
    try:
        raw = path.read_bytes()
        keys, body = _front_matter(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise SpecError(f"cannot be read: {e}") from None
    repo = keys.get("repo", "")
    kind = keys.get("kind", "").lower() or ("feature" if repo or default_repo else "new")
    if kind not in KINDS:
        raise SpecError(f"kind {kind!r} is not one of {', '.join(KINDS)}")
    if kind == "new" and (odd := [k for k in CHANGE_KEYS if keys.get(k)]):
        raise SpecError(f"{', '.join(odd)} is for a feature or a bug of a project that exists, and this is a new one")
    if kind != "new" and keys.get("stack"):
        raise SpecError("stack is for a new project: a project that exists keeps its own tools")
    if kind != "new":
        if not (repo := repo or default_repo):
            raise SpecError(f"a {kind} needs the project it is for: `repo: PATH` in the spec, or --repo")
        try:
            where = Path(repo).expanduser()
            repo = str((where if where.is_absolute() else path.parent / where).resolve())
            found = Path(repo).is_dir()
        except (OSError, RuntimeError, ValueError) as e:   # no such ~user, a name that is too long, a null byte
            raise SpecError(f"repo {repo!r} cannot be read: {e}") from None
        if not found:
            raise SpecError(f"repo {repo} is not a directory")
    if not body.strip() and not keys.get("issue"):
        raise SpecError("there is no request in it")
    budget = None
    if keys.get("budget"):
        try:
            budget = float(keys["budget"].lstrip("$"))
        except ValueError:
            budget = 0.0
        if not 0 < budget < float("inf"):
            raise SpecError(f"budget {keys['budget']!r} is not a positive number of dollars")
    said = {}
    for key in ("red_baseline", "ai_rules_read"):
        value = keys.get(key, "").lower()
        if value not in ("", "true", "false", "yes", "no"):
            raise SpecError(f"{key} {value!r} is not true or false")
        said[key] = value in ("true", "yes")
    return Spec(path.name, body.strip(), _sha(raw), kind, "kind" in keys, repo, keys.get("base") or None, keys.get("test_cmd") or None, said["red_baseline"],
                keys.get("issue", ""), keys.get("stack") or None, budget, str(path.parent), said["ai_rules_read"])


def _clone_mark(spec: Spec, slug: str) -> Path:
    """The file of the queue's directory that says a clone for `slug` is being made: it holds the workspace's path."""
    return Path(spec.queue) / f".watch-clone-{slug}"


class Runner:
    """Runs a spec as the command that a person would have typed for it (`factory new`, `factory solve`), or takes up the run it already has.
    `run` is the command line's own (`cli.run`): it refuses with SystemExit, before anything is spent, what this machine or its configuration cannot do."""

    def __init__(self, load_cfg: Callable[[], dict], run: Callable[..., int], slugify: Callable[[str, int], str], *, profile: str | None = None,
                 repo: str = "", budget: float | None = None, open_pr: bool = False):
        self.load_cfg, self.run, self.slugify = load_cfg, run, slugify
        self.profile, self.repo, self.budget, self.open_pr = profile, repo, budget, open_pr

    def config(self) -> dict:
        """The configuration as it is now, without its gates (nobody is there to answer one) and with its notifications."""
        cfg = dict(self.load_cfg())
        table = cfg.get("gates") if isinstance(cfg.get("gates"), dict) else {}
        cfg["gates"] = {k: v for k, v in table.items() if k in ("notify_cmd", "notify_webhook")}
        if self.budget is not None:
            cfg["total_budget_usd"] = cfg["change_budget_usd"] = self.budget
        return cfg

    def _cap(self, spec: Spec, cfg: dict) -> float:
        return spec.budget or float(cfg["total_budget_usd"] if spec.kind == "new" else cfg.get("change_budget_usd", cfg["total_budget_usd"]))

    def find(self, spec: Spec, cfg: dict) -> tuple[str, dict | None]:
        """(slug, state) of the run this spec already has, or the first free slug and None. A slug that another text or another run has is left alone."""
        stem = self.slugify(Path(spec.name).stem or spec.text, 30)
        for slug in (stem, f"{stem[:21]}-{hashlib.sha256(f'{spec.name}{spec.sha}'.encode('utf-8', 'surrogateescape')).hexdigest()[:8]}"):
            ws = Path(cfg["builds_dir"]).expanduser() / slug
            try:
                state = json.loads((sandbox.run_dir(cfg, ws.resolve()) / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = None
                mark = _clone_mark(spec, slug)
                if spec.kind != "new" and mark.is_file() and mark.read_text(encoding="utf-8") == safefs.text(ws) and (ws / ".git").is_dir():
                    safefs.remove_tree(sandbox.run_dir(cfg, ws.resolve()))   # this queue's own clone, cut off before it had a state: made again
                    safefs.remove_tree(ws)
            if isinstance(state, dict):
                mine = state.get("watch") if isinstance(state.get("watch"), dict) else None
                if (mine or {}).get("sha") == spec.sha and mine.get("spec") == safefs.text(spec.name) or (mine is None and spec.kind == "new" and state.get("idea") == spec.text):
                    return slug, state
            elif not ws.exists() or (ws.is_dir() and not any(ws.iterdir())):
                return slug, None
        raise SpecError(f"the names {stem} and its variant are taken in {cfg['builds_dir']}: rename the file")

    def need(self, path: Path) -> float:
        """The most this spec can still cost, for the ceiling: 0 for one that will be refused or is already finished."""
        try:
            spec, cfg = read_spec(path, self.repo), self.config()
            _, state = self.find(spec, cfg)
        except (SpecError, SystemExit):   # nothing is spent on either: `__call__` says what it is
            return 0.0
        if state is None:
            return self._cap(spec, cfg)
        return 0.0 if state.get("node") == END else max(0.0, float(state.get("budget_usd") or self._cap(spec, cfg)) - float(state.get("cost_usd") or 0.0))

    def __call__(self, path: Path) -> Outcome:
        try:
            spec = read_spec(path, self.repo)
            try:
                cfg = self.config()
            except SystemExit as e:   # edited while the queue runs, and refused
                return Outcome(MACHINE, str(e.code))
            slug, state = self.find(spec, cfg)
            if spec.stack and state is None and (problem := stacks.check_only(cfg, [spec.stack])):
                raise SpecError(problem)
        except SpecError as e:
            return Outcome(FAILURE, str(e), final=True)
        ws = Path(cfg["builds_dir"]).expanduser() / slug
        try:
            if state is None:
                try:
                    ws, state = self.begin(spec, slug, ws, cfg)
                except change.NotCloned as e:
                    return Outcome(MACHINE, str(e), slug)
                except solve.AiRulesUnread as e:   # said in the queue's own words: `watch` has no `--ai-rules-read`
                    return Outcome(FAILURE, f"this project has rules about AI-written contributions ({e.files}): read them, then put `ai_rules_read: true` in the spec's "
                                   "`---` block, or run the queue without --open-pr; nothing was spent", slug, final=True, ai_rules_unread=True)
                except (change.Refused, ValueError) as e:   # what was asked cannot be done, whenever it is asked
                    return Outcome(FAILURE, str(e), slug, final=True)
                except (RuntimeError, OSError, solve.subprocess.TimeoutExpired) as e:   # the forge, the remote, the sandbox's configuration
                    return Outcome(MACHINE, str(e), slug)
            elif state.get("node") == FAILED:
                reopen(state)
            pr_pending = state.get("node") == END and bool((state.get("solve") or {}).get("forge_failed"))
            if state.get("node") != END:
                state.pop("gates", None)
                cfg["total_budget_usd"] = state["budget_usd"]
            code = self.run(ws.resolve(), state, cfg)
        except SystemExit as e:
            return Outcome(MACHINE, str(e.code), slug, cost_usd=_cost(state))
        except sandbox.EnvironmentFailed as e:
            return Outcome(MACHINE, sandbox.machine_line(e), slug, cost_usd=_cost(state))
        except Exception as e:   # what the run spent before it is not lost, and an OSError (a full disk) is the machine's
            return Outcome(MACHINE if isinstance(e, OSError) else FAILURE, f"{type(e).__name__}: {e}", slug, cost_usd=_cost(state))
        out = self.outcome(code, slug, ws, state)
        if pr_pending and out.status == OK:   # the run said "shipped" when it ended; the pull request that was still to be opened is told here, once
            out = replace(out, told=False)
        return out

    def begin(self, spec: Spec, slug: str, ws: Path, cfg: dict) -> tuple[Path, dict]:
        mark = {"spec": safefs.text(spec.name), "sha": spec.sha}
        if spec.kind == "new":
            ws.mkdir(parents=True, exist_ok=True)
            state = {"slug": slug, "idea": spec.text, "profile": self.profile, "cost_usd": 0.0, "budget_usd": self._cap(spec, cfg), "watch": mark}
            return ws, state | ({"stack": spec.stack} if spec.stack else {})
        claim = _clone_mark(spec, slug)   # before the clone, so that what a kill leaves of it is known for this queue's own
        Path(cfg["builds_dir"]).expanduser().mkdir(parents=True, exist_ok=True)
        safefs.atomic_write(claim, safefs.text(ws))
        got = None
        try:
            got = solve.prepare(cfg, Path(spec.repo), request=spec.text, issue_ref=spec.issue, slug=slug, profile_name=self.profile, budget=self._cap(spec, cfg),
                                test_cmd=spec.test_cmd, base_branch=spec.base, red_baseline=spec.red_baseline, open_pr=self.open_pr,
                                ai_rules_read=spec.ai_rules_read, bug=spec.kind == "bug" if spec.explicit else None)
            got["state"]["watch"] = mark
            run_dir = sandbox.run_dir(cfg, got["ws"].resolve())   # now, not at the first checkpoint: what is refused or killed before that must find its own clone again
            run_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            safefs.atomic_write(run_dir / "state.json", json.dumps(got["state"], indent=2))
        except Exception:
            if got:   # cloned, and its state could not be written: nothing of it may keep the name
                safefs.remove_tree(sandbox.run_dir(cfg, got["ws"].resolve()))
                safefs.remove_tree(got["ws"])
            claim.unlink(missing_ok=True)
            raise
        claim.unlink(missing_ok=True)
        return got["ws"], got["state"]

    def outcome(self, code: int, slug: str, ws: Path, state: dict) -> Outcome:
        ended = state.get("node")
        todo, delivered = state.get("solve") or {}, (state.get("change") or {}).get("delivered") or {}
        result = todo.get("pr_url") or str(delivered.get("ref") or "").removeprefix("refs/heads/") or str(ws)
        common = {"slug": slug, "result": result, "cost_usd": _cost(state), "told": ended in (END, FAILED)}
        if ended == END and todo.get("forge_failed") and state.get("outcome") != "partial":   # the change is complete and delivered; what is left is the pull request
            return Outcome(MACHINE, "; ".join(str(p) for p in todo.get("problems") or ["the pull request could not be opened"]), **{**common, "told": False}, done=True)
        if code == 0 and state.get("change") and not delivered.get("ref"):
            return Outcome(PARTIAL, f"no branch was delivered: {change.undelivered(state) or 'no reason is recorded'}", **{**common, "told": False}, final=True)
        if code == 0:
            return Outcome(OK, **common)
        if ended == FAILED:
            why = str(state.get("failure") or "failed")
            spent = common["cost_usd"] >= float(state.get("budget_usd") or 0) > 0
            if state.get("failure_machine") is True:
                return Outcome(MACHINE, why, **common)
            return Outcome(FAILURE, why, **common, final=spent or change.NOT_REPRODUCED in why)
        if ended == END:
            reasons = state.get("partial_reasons") or todo.get("problems") or ["partial"]
            return Outcome(PARTIAL, "; ".join(str(r) for r in reasons[:5]), **common, final=True)
        return Outcome(PAUSED if code == 3 else FAILURE, f"the run ended at {ended or 'its start'} with exit status {code}", **common)


def _cost(state: dict | None) -> float:
    cost = (state or {}).get("cost_usd")
    return round(float(cost), 4) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else 0.0


def _load_done(queue_dir: Path) -> dict[str, dict]:
    path = queue_dir / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:   # forgetting what was done would run, and pay for, everything again
        raise RuntimeError(f"{path} cannot be read ({e}): repair it, or remove it to run every spec again") from None
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} is not a record of this queue: remove it to run every spec again")
    out: dict[str, dict] = {}
    for k, v in data.items():
        if isinstance(v, str):   # migrate v1 string format ("ok" | "failed")
            out[k] = {"status": v, "sha": "", "attempts": 1}
        elif isinstance(v, dict) and isinstance(v.get("status"), str):
            out[k] = v
    return out


def _save_done(queue_dir: Path, done: dict[str, dict]) -> None:
    try:
        safefs.atomic_write(queue_dir / STATE_FILE, json.dumps(done, indent=2, sort_keys=True) + "\n")
    except OSError as e:   # going on would pay for work that nothing records; the record on disk is whole, as it was
        raise RuntimeError(f"{queue_dir / STATE_FILE} cannot be written ({e}): the queue stops; mend that and start it again") from None


def _written_again(rec: dict, path: Path) -> bool:
    """A spec that was refused for good before anything was spent, and whose text has changed since."""
    return rec.get("status") == FAILURE and bool(rec.get("final")) and not rec.get("cost_usd") and rec.get("sha") != _spec_sha(path)


def pending_specs(
    queue_dir: Path,
    done: dict[str, dict],
    *,
    retry_failed: bool = False,
    rerun_changed: bool = False,
    max_attempts: int = MAX_ATTEMPTS,
    settled_before: float | None = None,
    open_pr: bool = True,
) -> list[Path]:
    """Sorted list of spec files in `queue_dir` eligible to run. `settled_before`: a file changed after this time (epoch seconds) may still be being written.
    `open_pr`: whether pull requests are wanted; without them, what was held for a project's rules about AI is run."""
    if not queue_dir.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(queue_dir.iterdir()):
        if not (p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SPEC_SUFFIXES):
            continue
        try:
            if settled_before is not None and p.stat().st_mtime > settled_before:
                continue
        except OSError:
            continue
        rec = done.get(p.name)
        if rec is None or rec.get("status") in (MACHINE, RUNNING):
            out.append(p)
        elif _written_again(rec, p) or (rec.get("ai_rules_unread") and rec.get("status") == FAILURE and not open_pr):   # not once set aside
            out.append(p)
        elif rerun_changed and rec.get("sha") and rec.get("sha") != _spec_sha(p):
            out.append(p)
        elif retry_failed and rec.get("status") == FAILURE and not rec.get("final") and int(rec.get("attempts") or 0) < max_attempts:
            out.append(p)
    return out


def _acquire_lock(queue_dir: Path) -> int:
    lock_path = queue_dir / LOCK_FILE
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            raise RuntimeError(f"another `factory watch` process already holds {lock_path}") from None
        raise
    os.ftruncate(fd, 0)
    os.write(fd, f"{os.getpid()}\n".encode())
    return fd


def _spent(done: dict[str, dict]) -> float:
    """What the record says was spent, with the whole of what a spec that was cut off (`RUNNING`) could still have spent."""
    return sum(float(r.get("cost_usd") or 0.0) + float(r.get("earlier_usd") or 0.0) + float(r.get("reserved_usd") or 0.0) for r in done.values())


def _record(prev: dict, sha: str, out: Outcome) -> dict:
    """The entry of a spec after `out`. A fault of the machine is no attempt; the cost of an earlier run (another text of the same file) stays counted."""
    fault = out.status == MACHINE
    if fault and not out.slug and prev.get("slug"):   # it never came to the run: what is known of that stays
        out = replace(out, slug=prev["slug"], cost_usd=float(prev.get("cost_usd") or 0.0), result=str(prev.get("result") or ""))
    earlier = float(prev.get("earlier_usd") or 0.0) + (float(prev.get("cost_usd") or 0.0) if prev.get("slug") and prev["slug"] != out.slug else 0.0)
    same = prev.get("sha") == sha
    return {"status": out.status, "sha": sha, "attempts": (int(prev.get("attempts") or 0) if same or not prev.get("sha") else 0) + (0 if fault else 1),
            "faults": int(prev.get("faults") or 0) + 1 if fault and same else int(fault), "reason": safefs.text(out.reason)[:1000], "slug": out.slug,
            "result": out.result, "cost_usd": out.cost_usd, "earlier_usd": round(earlier, 4), "final": out.final,
            **({"ai_rules_unread": True} if out.ai_rules_unread else {})}


def watch_queue(
    queue_dir: Path,
    process_one: Callable[[Path], "Outcome | bool"],
    *,
    poll_s: float = 10.0,
    once: bool = False,
    retry_failed: bool = False,
    rerun_changed: bool = False,
    max_attempts: int = MAX_ATTEMPTS,
    max_spend: float | None = None,
    need: Callable[[Path], float] | None = None,
    gc_fn: Callable[[], None] | None = None,
    webhook_url: str = "",
    sleep_fn: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda text: None,
    open_pr: bool | None = None,
) -> WatchSummary:
    """Supervise `queue_dir` under an exclusive `flock`. `process_one(path)` runs one spec and says how it ended (`Outcome`, or a bool); an exception of its own fails that
    spec and never the queue. `gc_fn` runs at the start and after a failure. After a fault of the machine the other specs are not tried on the same broken machine: the queue
    waits (`BACKOFF_S`, doubled each time) and goes on with the next one; with `once` it tries each spec at most once and ends after such a fault on two specs in a row. `max_spend` is a ceiling on everything the queue's record says was
    spent, and `need(path)` the most a spec can still cost. `open_pr`: whether pull requests are wanted; left out, `process_one` says it (`Runner`)."""
    if open_pr is None:
        open_pr = bool(getattr(process_one, "open_pr", True))
    say = log
    log = lambda text: say(safefs.text(text))   # a file name need not be text
    queue_dir = Path(queue_dir)
    queue_dir.mkdir(parents=True, exist_ok=True)
    lock_fd = _acquire_lock(queue_dir)
    ended: dict[str, str] = {}   # what this call ran, by its last outcome
    gc_runs, faults, in_a_row, stopped = 0, 0, 0, ""
    running = ""                 # the spec whose run is under way
    odd: dict[str, int] = {}     # per spec: its faults, each with another spec that ran since the one before. An outage of the machine makes none
    since: dict[str, bool] = {}  # per spec that had a fault: whether another one has run to an outcome of its own since

    def run_gc() -> None:
        nonlocal gc_runs
        if gc_fn is not None:
            try:
                gc_fn()
            except Exception as e:
                log(f"clean-up of services failed: {safefs.text(str(e))[:200]}")
            gc_runs += 1

    try:
        done = _load_done(queue_dir)
        if retry_failed:   # once for each start of the queue, or it would never be set aside again
            for rec in done.values():
                if rec["status"] == BLOCKED:
                    rec["status"] = MACHINE
        run_gc()
        last = ""
        while not stopped:
            specs = pending_specs(queue_dir, done, retry_failed=retry_failed, rerun_changed=rerun_changed, max_attempts=max_attempts,
                                  settled_before=None if once else time.time() - SETTLE_S, open_pr=open_pr)
            if once:   # each at most once in a pass, and it ends after two faults in a row: the specs that had one come last, so that they never keep the others from running
                specs = [p for p in specs if p.name not in ended]
                specs.sort(key=lambda p: int((done.get(p.name) or {}).get("faults") or 0) if (done.get(p.name) or {}).get("status") == MACHINE else 0)
            elif faults:   # after a fault: the specs after the one that had it first
                specs = [p for p in specs if p.name > last] + [p for p in specs if p.name <= last]
            for spec in specs:
                sha, prev = _spec_sha(spec), done.get(spec.name) or {}
                apart = "reserved_usd" in prev and prev.get("sha") == sha   # what it may spend was set apart when it started
                unfit = None
                try:
                    most = float(prev["reserved_usd"] or 0.0) if apart else need(spec) if need is not None else 0.0
                except Exception as e:   # its own to answer for: it is not run, and the queue goes on
                    most, unfit = 0.0, e
                killed = apart and prev.get("status") == RUNNING
                cuts = int(prev.get("cuts") or 0) + (not prev.get("interrupted")) if killed else 0   # an orderly stop is no kill
                if cuts >= MAX_FAULTS:
                    why = f"the queue itself was killed {cuts} times while this spec ran (out of memory? a restart?): `--retry-failed` takes it up again"
                    done[spec.name] = {**prev, "status": BLOCKED, "cuts": 0, "reason": why}
                    _save_done(queue_dir, done)
                    ended[spec.name] = BLOCKED
                    log(f"{spec.name}: blocked: {why}")
                    if webhook_url:
                        webhook.send_webhook(webhook_url, "failed", {"spec": safefs.text(spec.name), "attempts": prev.get("attempts", 0), "status": BLOCKED, "reason": why})
                    continue
                if max_spend is not None and not apart and most > max_spend - _spent(done) + 1e-9:
                    log(f"{spec.name}: not started: it may cost ${most:.2f} and ${max(0.0, max_spend - _spent(done)):.2f} is left of the ceiling of ${max_spend:.2f}")
                    stopped = "ceiling"
                    break
                if "reserved_usd" in prev and not apart:   # another text of the file was cut off: its run is over, and what it spent is not known
                    prev = {**prev, "earlier_usd": round(float(prev.get("earlier_usd") or 0.0) + float(prev.get("reserved_usd") or 0.0), 4)}
                log(f"{spec.name}: " + ("its text has changed since it was refused: taken up again" if _written_again(prev, spec) else "started"))
                prev.pop("interrupted", None)
                done[spec.name] = {"attempts": 0, "faults": 0, "cost_usd": 0.0, **prev, "status": RUNNING, "cuts": cuts, "reserved_usd": round(most, 4), "sha": sha}
                _save_done(queue_dir, done)
                running = spec.name
                try:
                    if unfit:
                        raise unfit
                    out = process_one(spec)
                    if not isinstance(out, Outcome):
                        out = Outcome(OK if out else FAILURE)
                except (Exception, SystemExit) as e:
                    out = Outcome(MACHINE if isinstance(e, OSError) else FAILURE, f"{type(e).__name__}: {e}")
                rec = _record(prev, sha, out)
                if apart and not out.slug:   # what an earlier, cut off run of it spent is still not known: it stays set apart
                    rec["reserved_usd"] = most
                last = spec.name
                if out.status == MACHINE:
                    faults += 1
                    if since.get(spec.name, True):
                        odd[spec.name] = odd.get(spec.name, 0) + 1
                    since[spec.name] = False
                    if odd[spec.name] >= MAX_FAULTS:   # the machine runs the others: it is something about this one
                        rec["status"] = BLOCKED
                else:
                    faults = in_a_row = 0
                    since.update((name, True) for name in since if name != spec.name)
                done[spec.name] = rec
                running = ""
                _save_done(queue_dir, done)
                ended[spec.name] = rec["status"]
                log(f"{spec.name}: {rec['status']}" + (f" (${out.cost_usd:.2f})" if out.cost_usd else "") + (f": {rec['reason'][:300]}" if rec["reason"] else "")
                    + (f" -> {out.result}" if out.result and rec["status"] in (OK, PARTIAL) else ""))
                if webhook_url and not out.told and (rec["status"] != MACHINE or rec["faults"] in (1, MAX_FAULTS)):
                    event = {OK: "shipped", PARTIAL: "partial", PAUSED: "paused"}.get(rec["status"], "failed")
                    webhook.send_webhook(webhook_url, event, {"spec": safefs.text(spec.name), "attempts": rec["attempts"], "status": rec["status"], "reason": rec["reason"][:500]})
                if rec["status"] in (FAILURE, BLOCKED, MACHINE):
                    run_gc()
                if rec["status"] == MACHINE:
                    if once:
                        in_a_row = in_a_row + (not out.done)
                        if in_a_row >= 2:   # two different specs: it is the machine
                            stopped = MACHINE
                    else:
                        wait = min(BACKOFF_S[1], BACKOFF_S[0] * 2 ** (faults - 1))
                        log(f"a fault of the machine, not of the spec: the queue waits {wait:.0f} s")
                        sleep_fn(wait)
                    break   # the directory is read again, also after a wait
            else:
                if once:
                    break
                sleep_fn(poll_s)
        if once and MACHINE in ended.values():   # also when the ceiling ended the pass
            stopped = MACHINE
    except KeyboardInterrupt:
        stopped = "signal" if once else stopped
        if running:
            done[running]["interrupted"] = True
            _save_done(queue_dir, done)
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)

    def names(*statuses: str) -> tuple[str, ...]:
        return tuple(n for n, s in ended.items() if s in statuses)
    return WatchSummary(processed=tuple(ended), succeeded=names(OK), failed=names(FAILURE, BLOCKED), gc_runs=gc_runs, partial=names(PARTIAL, PAUSED), stopped=stopped)
