"""A queue of tickets: `factory change --queue DIR [PATH]` runs the files of DIR one after another as ordinary change runs on the same repository.

A ticket is a text or markdown file (`*.md`, `*.markdown`, `*.txt`; no front matter; name order). The whole text is the request; the title shown in
the queue is the first heading, else the first line. Each ticket is a change run in its own workspace (`<queue>-<NN>`), started on top of the commit
the previous ticket delivered, and only when that one ended `complete` and was delivered. Why: a partial branch has known gaps, and work stacked on it
would hide them under later tickets; the owner decides first. `--continue-on-partial` is that decision made for the queue: the next ticket starts
from the last branch that was complete (or the commit the queue began at) instead, and the partial branch stays a branch of its own.

The record of a queue is two files in `<builds_dir>/queues/<name>/` (outside the owner's repository and the tickets' directory): `queue.json`
(what a resume reads: one entry per ticket with its hash, run, status, outcome, branch, cost and the path of its write-up) and `SUMMARY.md` (what the
owner reads: the same, with the git commands for the chain). Nothing is merged into the owner's branches and nothing is pushed: the result is a chain
of local branches. One ticket runs at a time.

The spend ceiling is a hard cap on what the queue spends in all (`--max-spend`; by default every ticket's whole budget): a ticket is started only when
its whole budget still fits in what is left, so the ceiling is never passed.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Callable

from . import change, changereview, gates, gitops, safefs, sandbox
from .graph import END, STOPPED

SUFFIXES = (".md", ".markdown", ".txt")
MAX_TICKETS = 200
MAX_TITLE = 100
NAME_RE = re.compile(r"[^A-Za-z0-9]+")


class QueueError(Exception):
    """A queue that cannot be started or continued: the message says why and what to do (printed, exit status 1, nothing is spent)."""


def queue_name(directory: Path) -> str:
    """`q-<directory name>-<six hex of the resolved path>`: the same directory is the same queue, and the name is a slug a run's name can start with."""
    stem = NAME_RE.sub("-", directory.name).strip("-").lower()[:14] or "tickets"
    return f"q-{stem}-{hashlib.sha256(str(directory).encode()).hexdigest()[:6]}"


def record_dir(cfg: dict, name: str) -> Path:
    return Path(cfg["builds_dir"]).expanduser() / "queues" / name


def safe(text: object, n: int = 300) -> str:
    """Text for a line the owner reads or an agent may act on: one line, no character that is not printable (a newline, a terminal escape, a Unicode line
    separator), bounded. A name or a note can never start a line of its own."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())[:n]


def cell(text: object) -> str:
    """`safe`, for a cell of a Markdown table: a bar and a backslash are escaped."""
    return safe(text, 160).replace("\\", "\\\\").replace("|", "\\|")


def title_of(text: str) -> str:
    for ln in text.splitlines():
        ln = safe(ln.strip().lstrip("#"), MAX_TITLE)
        if ln:
            return ln
    return ""


def read_tickets(directory: Path) -> list[dict]:
    """The tickets of DIR in name order: {file, text, sha256, title}. A usage error (QueueError) for a missing or empty directory and for a ticket that
    cannot be a request."""
    if not directory.is_dir():
        raise QueueError(f"--queue {directory}: not a directory")
    out = []
    for p in sorted(directory.iterdir(), key=lambda q: q.name):
        if p.name.startswith(".") or p.suffix.lower() not in SUFFIXES or p.is_symlink() or not p.is_file():
            continue
        if not p.name.isprintable():   # a name with a newline or an escape in it would forge lines of what is printed, which an agent may run
            raise QueueError(f"ticket {p.name!r} has a character in its name that is not printable (a newline, a control character): rename it")
        raw = p.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise QueueError(f"ticket {p.name} is not UTF-8 text") from None
        if not text.strip() or "\0" in text:
            raise QueueError(f"ticket {p.name} is empty" if not text.strip() else f"ticket {p.name} holds a NUL byte")
        if len(text.strip()) > change.MAX_REQUEST:
            raise QueueError(f"ticket {p.name} is {len(text.strip())} characters; the limit of a request is {change.MAX_REQUEST}")
        out.append({"file": p.name, "text": text, "sha256": hashlib.sha256(raw).hexdigest(), "title": title_of(text)})
    if not out:
        raise QueueError(f"--queue {directory}: no ticket in it (a ticket is a file ending in {', '.join(SUFFIXES)})")
    if len(out) > MAX_TICKETS:
        raise QueueError(f"--queue {directory}: {len(out)} tickets; the limit is {MAX_TICKETS}")
    return out


def new_entry(t: dict, name: str, index: int, runs: int = 0) -> dict:
    return {"file": t["file"], "sha256": t["sha256"], "title": t["title"], "slug": f"{name}-{index + 1:02d}" + (f"r{runs}" if runs else ""), "runs": runs,
            "status": "waiting", "outcome": None, "branch": None, "sha": None, "cost": 0.0, "review": None, "base": None, "note": ""}


def refresh_costs(cfg: dict, q: dict) -> None:
    """What a ticket whose run began has spent is the run's own record (`cost_usd` of its state), not what the queue last wrote down: a run that was
    interrupted, crashed, or finished by the owner with `factory resume` was never collected, and its entry says 0."""
    for t in q["tickets"]:
        if t["status"] not in ("running", "stopped"):
            continue
        state_file = sandbox.run_dir(cfg, Path(cfg["builds_dir"]).expanduser() / t["slug"]) / "state.json"
        try:
            cost = float(json.loads(state_file.read_text()).get("cost_usd") or 0.0)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        t["cost"] = max(float(t.get("cost") or 0.0), round(cost, 4))


def load(rdir: Path) -> dict | None:
    try:
        data = json.loads((rdir / "queue.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("tickets"), list) else None


def save(rdir: Path, q: dict) -> None:
    rdir.mkdir(parents=True, exist_ok=True)
    safefs.atomic_write(rdir / "queue.json", json.dumps(q, indent=2))
    (rdir / "SUMMARY.md").write_text("\n".join(summary_lines(q)) + "\n")


def find(cfg: dict, target: str) -> tuple[Path, dict] | None:
    """The queue a `factory status` target names: a queue's name, or the directory of its tickets."""
    for name in {target, queue_name(Path(target).expanduser().resolve()) if Path(target).expanduser().is_dir() else target}:
        if re.fullmatch(r"q-[a-z0-9-]{1,40}", name) and (q := load(record_dir(cfg, name))) is not None:
            return record_dir(cfg, name), q
    return None


# ---------------------------------------------------------------------------------------------------------------------------------- the words

def word(t: dict) -> str:
    """The state of a ticket, and its outcome when it has one: `done complete`, `stopped partial`, `running`, `waiting`."""
    return f"{t['status']} {t['outcome']}" if t.get("outcome") and t["status"] in ("done", "stopped") else t["status"]


def spent(q: dict) -> float:
    return round(float(q.get("carried") or 0.0) + sum(float(t.get("cost") or 0.0) for t in q["tickets"]), 4)   # `carried`: what runs the queue set aside (--rerun-changed) cost


def command(q: dict, *flags: str, max_spend: float | None = None) -> str:
    """The command that goes on with the queue: the one that started it (its repository and the settings every ticket is run with) and `flags`."""
    argv = ["factory", "change", "--queue", q["dir"], q["target"]]
    if q.get("profile"):
        argv += ["--profile", q["profile"]]
    if q.get("budget") is not None:
        argv += ["--budget", f"{q['budget']:g}"]
    if q.get("red_baseline"):
        argv.append("--red-baseline")
    if q.get("test_cmd"):
        argv += ["--test-cmd", q["test_cmd"]]
    if max_spend is not None:
        argv += ["--max-spend", f"{max_spend:g}"]
    elif q.get("ceiling_given"):
        argv += ["--max-spend", f"{q['ceiling']:g}"]
    return shlex.join([*argv, *flags])


def stop_lines(q: dict) -> list[str]:
    s = q.get("stopped")
    if not isinstance(s, dict):
        return []
    return [f"stopped:   ticket {s['index'] + 1} ({safe(s['file'], 120)}): {safe(s['why'])}", *[f"{label}: {safe(text, 2000)}" for label, text in s.get("then", [])]]


def summary_lines(q: dict) -> list[str]:
    done = sum(t["status"] == "done" for t in q["tickets"])
    out = [f"# Ticket queue: {q['name']}", "",
           f"- Tickets: {q['dir']} ({len(q['tickets'])} files)", f"- Repository: {q['target']}",
           f"- Delivered complete: {done} of {len(q['tickets'])}",
           f"- Spent: ${spent(q):.2f} of the ceiling ${q['ceiling']:.2f} (each ticket's budget: ${q['ticket_budget']:.2f})", ""]
    if q.get("stopped"):
        out += ["## The queue stopped", "", *[f"- {ln}" for ln in stop_lines(q)], ""]
    out += ["## Tickets", "", "| # | Ticket | Title | State | Branch | Cost | Write-up |", "|---|---|---|---|---|---|---|"]
    for i, t in enumerate(q["tickets"], 1):
        out.append(f"| {i} | {cell(t['file'])} | {cell(t['title'])} | {cell(word(t))} | {cell(t['branch'] or '-')} | ${float(t.get('cost') or 0):.2f} | {cell(t['review'] or '-')} |")
    out.append("")
    chain = [t for t in q["tickets"] if t["status"] == "done" and t["branch"]]
    if chain:
        t, base = shlex.quote(q["target"]), q.get("base_rev") or ""
        out += ["## The chain", "", "Each branch is on top of the one before it; nothing is merged and nothing is pushed. Merging the last merges them all.", "", "```"]
        out += [f"git -C {t} log --oneline {base}..{chain[-1]['branch']}", f"git -C {t} merge {chain[-1]['branch']}"]
        out += ["", "# or throw the chain away"] + [f"git -C {t} branch -D {c['branch']}" for c in reversed(chain)] + ["```", ""]
    return out


def status_lines(q: dict, rdir: Path) -> list[str]:
    out = [f"\n{q['name']}: QUEUE {sum(t['status'] == 'done' for t in q['tickets'])} of {len(q['tickets'])} delivered",
           f"  tickets:   {q['dir']}", f"  target:    {q['target']}", f"  cost:      ${spent(q):.2f} of the ceiling ${q['ceiling']:.2f}"]
    for i, t in enumerate(q["tickets"], 1):
        out.append(f"  {i:>3} {word(t):<17} {safe(t['file'], 120)}  {safe(t['branch'] or '-')}  ${float(t.get('cost') or 0):.2f}  {safe(t['title'])}")
    out += [f"  {ln}" for ln in stop_lines(q)]
    out.append(f"  summary:   {rdir / 'SUMMARY.md'}")
    return out


# ---------------------------------------------------------------------------------------------------------------------------------- the queue

def reconcile(q: dict, found: list[dict], rerun: bool) -> list[str]:
    """Bring the record in line with the files now in DIR, in place. A ticket that has not begun takes the file's present text, and so does a file that
    came after the last ticket that began (it runs after them). A ticket whose run began and whose file changed (or went) is refused: the files are
    returned and the record is left as it was; with `rerun` it is made waiting again, with every ticket after it (a new run of its own: `r1`, `r2`, ...)."""
    tickets, by = q["tickets"], {t["file"]: t for t in found}
    began = [i for i, t in enumerate(tickets) if t["status"] != "waiting"]
    last = began[-1] + 1 if began else 0
    changed = [i for i, t in enumerate(tickets[:last]) if by.get(t["file"]) is None or by[t["file"]]["sha256"] != t["sha256"]]
    if changed and not rerun:
        return [tickets[i]["file"] + (" (removed)" if tickets[i]["file"] not in by else "") for i in changed]
    last = changed[0] if changed else last
    kept, prior = tickets[:last], {t["file"]: t for t in tickets}
    q["carried"] = round(float(q.get("carried") or 0.0) + sum(float(t.get("cost") or 0.0) for t in tickets[last:]), 4)
    names = {t["file"] for t in kept}
    rest = []
    for t in found:
        if t["file"] in names:
            continue
        old = prior.get(t["file"])
        runs = (old["runs"] + 1 if old["status"] != "waiting" else old["runs"]) if old else 0
        rest.append(new_entry(t, q["name"], last + len(rest), runs))
    q["tickets"] = [*kept, *rest]
    return []


def commit_of(given: str | None, where: str, rev: str | None) -> str:
    """The full id of the commit the queue is built on, `rev` (`--from`) or the project's HEAD, read once at the first start: a branch name kept as typed
    would be read again by every ticket, and a ticket after a partial one would be built on wherever that name points by then. A usage error for what
    is not a directory, a repository, or a commit."""
    if not Path(where).is_dir():
        raise QueueError(f"{safe(given if given is not None else where, 80)!r} is not a directory: with --queue the tickets are the requests and the one "
                         "positional is the project (`factory change --queue DIR PATH`); for one request, leave --queue out")
    code, out, err = gitops.host_git(Path(where), "rev-parse", "--verify", "-q", f"{rev or 'HEAD'}^{{commit}}")
    sha = out.decode(errors="replace").strip()
    if code != 0 or not re.fullmatch(r"[0-9a-f]{40,64}", sha):
        raise QueueError(f"{safe(where, 200)} is not a git repository with " + (f"the commit {safe(rev, 80)!r} (--from)" if rev else "a commit to start from") + (f": {safe(err, 200)}" if err else ""))
    return sha


@contextlib.contextmanager
def locked(rdir: Path):
    """The queue's lock, held for a whole invocation: two at once would make a ticket's clone twice, set the first one's fresh workspace aside as a run that
    never began, and write the record over each other. A second invocation is refused with the holder's pid (the file is the lock; the pid is only a note)."""
    rdir.mkdir(parents=True, exist_ok=True)
    with open(rdir / "lock", "a+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.seek(0)
            pid = safe(f.read(), 20) or "unknown"
            raise QueueError(f"another `factory change --queue` is working on this queue (pid {pid}); wait for it, or stop it, and run this again") from None
        f.seek(0)
        f.truncate()
        f.write(str(os.getpid()))
        f.flush()
        yield


def run(cfg: dict, directory: str, target: str | None, **kw) -> int:
    """`_run` under the queue's lock. What is wrong with the directory is said before the lock (and before anything is made)."""
    d = Path(directory).expanduser().resolve()
    read_tickets(d)
    with locked(record_dir(cfg, queue_name(d))):
        return _run(cfg, directory, target, **kw)


def _run(cfg: dict, directory: str, target: str | None, *, rev: str | None, profile: str | None, budget: float | None, max_spend: float | None,
        continue_on_partial: bool, rerun_changed: bool, red_baseline: bool, test_cmd: str | None,
        prepare: Callable[..., tuple[Path, dict]], runner: Callable[[Path, dict, dict], int], read_state: Callable[[Path, dict], dict],
        say: Callable[[str], None] = print) -> int:
    """Run the queue of the tickets in `directory`; the exit status is 0 when every ticket was delivered complete, 2 when the queue stopped for a decision
    (a partial or undelivered ticket, the ceiling, a ticket still waiting at a gate) and 1 when a ticket's run failed or was refused. `prepare`,
    `runner` and `read_state` are `change.prepare`, the CLI's `run` and its reader of a run's state."""
    d = Path(directory).expanduser().resolve()
    if not str(d).isprintable():
        raise QueueError("the directory's path has a character in it that is not printable (a newline, a control character): the commands printed for it could not be trusted")
    found = read_tickets(d)
    name = queue_name(d)
    rdir = record_dir(cfg, name)
    each = float(budget if budget is not None else cfg.get("change_budget_usd", 10.0))
    if not each > 0:
        raise QueueError("--budget must be above 0")
    if max_spend is not None and not max_spend > 0:
        raise QueueError("--max-spend must be above 0")
    where = str(Path(target).expanduser().resolve()) if target else str(Path.cwd())
    if not where.isprintable():
        raise QueueError("the project's path has a character in it that is not printable (a newline, a control character)")
    q = load(rdir)
    if q is not None:
        refresh_costs(cfg, q)   # before anything is set aside or counted
    if q is None:
        q = {"name": name, "dir": str(d), "target": where, "base_rev": commit_of(target, where, rev), "tickets": [new_entry(t, name, i) for i, t in enumerate(found)],
             "profile": profile, "budget": budget, "red_baseline": bool(red_baseline), "test_cmd": test_cmd, "ceiling_given": max_spend is not None,
             "ceiling": float(max_spend if max_spend is not None else each * len(found)), "ticket_budget": each}
    else:
        if where != q["target"] and target:
            if any(t["status"] != "waiting" for t in q["tickets"]):
                raise QueueError(f"the queue of {d} was started on {safe(q['target'], 200)}, not {safe(where, 200)}: use that repository, or move the tickets to a new directory")
            q["target"], q["base_rev"] = where, commit_of(target, where, rev)   # nothing has begun: the project may still be named again
        if refused := reconcile(q, found, rerun_changed):
            raise QueueError(f"ticket {safe(', '.join(refused), 300)} changed after its run began, and its run was built on the text that is no longer there. "
                             f"Put the file back, or run it and the tickets after it again with: {command(q, '--rerun-changed')}")
        if max_spend is not None:
            q["ceiling"], q["ceiling_given"] = float(max_spend), True
        elif not q.get("ceiling_given"):
            q["ceiling"] = each * len(q["tickets"])
        q["ticket_budget"] = each
        q.update(profile=profile, budget=budget, red_baseline=bool(red_baseline), test_cmd=test_cmd)   # what this invocation runs with: the printed command carries it
    refresh_costs(cfg, q)
    q.pop("stopped", None)
    total = len(q["tickets"])
    say(f"queue {name}: {total} ticket(s) of {d} on {q['target']}; each may spend up to ${each:.2f}; the queue's ceiling is ${q['ceiling']:.2f}"
        f"{'' if q['ceiling_given'] else ' (every ticket in full)'}; spent so far ${spent(q):.2f}")
    save(rdir, q)
    texts = {t["file"]: t["text"] for t in found}
    for i, t in enumerate(q["tickets"]):
        if t["status"] == "done":
            continue
        if t["status"] == "stopped":   # a partial or an undelivered ticket of an earlier go: left as it is when the owner has decided to go on without it
            if not continue_on_partial:
                return _stop(q, rdir, i, f"it ended {t['outcome']}: {t.get('note') or 'see its write-up'}", 2, _then_for(q, t), say)
            continue
        if t["status"] == "running":
            ws0 = Path(cfg["builds_dir"]).expanduser() / t["slug"]
            if not (sandbox.run_dir(cfg, ws0) / "state.json").is_file():   # its clone was made and its run never began: the clone is the queue's own, and is made again
                shutil.rmtree(ws0, ignore_errors=True)
                t.update(status="waiting", base=None)
        if t["status"] == "waiting":
            prev = q["tickets"][i - 1] if i else None
            if prev is not None and prev["status"] != "done" and not continue_on_partial:
                return _stop(q, rdir, i, f"the ticket before it ({prev['file']}) ended {prev['outcome'] or prev['status']}, so nothing is built on it", 2, _then_for(q, prev), say)
            left = q["ceiling"] - spent(q)
            if left + 1e-9 < each:
                return _stop(q, rdir, i, f"${left:.2f} of the ceiling ${q['ceiling']:.2f} is left, and a ticket's whole budget is ${each:.2f}", 2,
                             [("continue", command(q, max_spend=round(spent(q) + each, 2)))], say)
            say(f"ticket {i + 1}/{total} {safe(t['file'], 120)}: {safe(t['title'])}")
            try:
                ws, state = prepare(cfg, texts[t["file"]], q["target"], rev=_base_for(q, i), slug=t["slug"], profile=q.get("profile"), budget=each,
                                    red_baseline=bool(q.get("red_baseline")), test_cmd=q.get("test_cmd"), to_owner=True)
            except change.Refused as e:
                t["note"] = str(e)[:300]
                return _stop(q, rdir, i, f"it was refused: {e}", 1, [("continue", command(q))], say)
            except sandbox.EnvironmentFailed as e:   # the machine's: nothing was made, the ticket stays waiting and the queue is run again
                t["note"] = "the sandbox wrapper could not start a command"
                return _stop(q, rdir, i, sandbox.machine_line(e), 1, [("continue", command(q))], say)
            t.update(status="running", base=state["change"]["target_rev"])
            q["base_rev"] = q.get("base_rev") or state["change"]["target_rev"]
            save(rdir, q)
        else:   # running: its run was interrupted or failed, and goes on where it was
            ws = Path(cfg["builds_dir"]).expanduser() / t["slug"]
            state = read_state(ws, cfg)
            if state.get("node") == STOPPED:   # the owner ended it at a gate: nothing was delivered, and it is left as any ticket that delivers nothing is
                t.update(status="stopped", outcome="undelivered", note="its run was stopped at a gate", cost=round(float(state.get("cost_usd") or 0.0), 4))
                save(rdir, q)
                if not continue_on_partial:
                    return _stop(q, rdir, i, "its run was stopped at a gate: nothing was delivered", 2, _then_for(q, t), say)
                continue
            if gates.waiting(state):
                return _stop(q, rdir, i, f"its run waits at the gate {gates.waiting(state)['gate']}", 2, _gate_then(q, t, state), say)
            if state.get("node") == "FAILED":
                return _stop(q, rdir, i, "its run failed", 1, _run_then(q, t, state), say)
            say(f"ticket {i + 1}/{total} {safe(t['file'], 120)}: going on with {t['slug']}")
        try:
            if state.get("node") != END:
                runner(ws.resolve(), state, {**cfg, "total_budget_usd": state["budget_usd"]})
        except SystemExit as e:   # the run's own refusal (a stack, a sandbox): the ticket waits for its cause to be fixed
            t["note"] = (str(e.code) if isinstance(e.code, str) else f"exit {e.code}")[:300]
            refresh_costs(cfg, q)
            begun = (sandbox.run_dir(cfg, ws.resolve()) / "state.json").is_file()   # a run that never began has nothing to resume: the queue makes it again
            return _stop(q, rdir, i, f"its run stopped: {t['note']}", 1, _run_then(q, t, None) if begun else [("continue", command(q))], say)
        state = read_state(ws, cfg)
        _collect(q, t, state, ws)
        save(rdir, q)
        if gates.waiting(state):   # `[gates]` of config.toml applies to a queue's runs too: the owner decides, then the queue goes on
            return _stop(q, rdir, i, f"its run waits at the gate {gates.waiting(state)['gate']}", 2, _gate_then(q, t, state), say)
        if state.get("node") != END:
            return _stop(q, rdir, i, f"its run is {state.get('node')} and not finished", 1, _run_then(q, t, state), say)
        if t["status"] == "stopped":
            if not continue_on_partial:
                return _stop(q, rdir, i, f"it ended {t['outcome']}: {t.get('note') or 'see its write-up'}", 2, _then_for(q, t), say)
            say(f"ticket {i + 1} ended {t['outcome']}; the queue goes on from the last complete branch (--continue-on-partial)")
    q.pop("stopped", None)
    save(rdir, q)
    left_out = [t for t in q["tickets"] if t["status"] != "done"]
    say(f"queue {name}: " + (f"all {total} ticket(s) delivered complete" if not left_out else
                             f"{total - len(left_out)} of {total} delivered complete; left out, each a branch of its own for you to look at: "
                             + ", ".join(f"{safe(t['file'], 120)} ({t['outcome']})" for t in left_out)) + f"; ${spent(q):.2f} spent")
    say(f"summary:   {rdir / 'SUMMARY.md'}")
    return 2 if left_out else 0


def _gate_then(q: dict, t: dict, state: dict) -> list[tuple[str, str]]:
    """The commands that move a run waiting at a gate, as `factory status` prints them, and then the queue's own."""
    slug = t["slug"]
    if gates.waiting(state)["gate"] == "before_ship":
        moves = [f"factory approve {slug}", f"factory another-round {slug}", f"factory stop {slug}"]
    else:
        moves = [f"factory approve {slug}", f"factory reject {slug} --feedback \"...\""]
    return [("continue", " or ".join(moves)), ("then", command(q))]


def _run_then(q: dict, t: dict, state: dict | None) -> list[tuple[str, str]]:
    """What the owner does for a ticket whose run did not finish: `factory resume` for the run (`--retry` when it failed), then the queue again."""
    retry = state is None or state.get("node") == "FAILED"
    return [("continue", f"factory resume {t['slug']}" + (" --retry" if retry else "")), ("then", command(q))]


def _base_for(q: dict, i: int) -> str | None:
    """The commit ticket `i` starts from: what the nearest ticket before it that is `done` delivered, else the commit the queue began at (None: HEAD)."""
    for t in reversed(q["tickets"][:i]):
        if t["status"] == "done" and t.get("sha"):
            return t["sha"]
    return q.get("base_rev")


def _then_for(q: dict, t: dict) -> list[tuple[str, str]]:
    """After a ticket that ended partial or undelivered: its write-up, and the command that goes on without it (the owner's decision)."""
    return [*([("write-up", t["review"])] if t.get("review") else []), ("continue", command(q, "--continue-on-partial"))]


def _collect(q: dict, t: dict, state: dict, ws: Path) -> None:
    """What a ticket's finished run says, into its entry: the outcome, the branch and the commit that were delivered, the cost and the write-up."""
    ch = state.get("change") if isinstance(state.get("change"), dict) else {}
    t["cost"] = round(float(state.get("cost_usd") or 0.0), 4)
    if (ws / changereview.WHERE).is_file():
        t["review"] = str(ws / changereview.WHERE)
    if state.get("node") != END:
        t.update(status="running")
        return
    delivered = ch.get("delivered") if isinstance(ch.get("delivered"), dict) else None
    reasons = state.get("partial_reasons") if isinstance(state.get("partial_reasons"), list) else []
    if state.get("outcome") == "complete" and delivered:
        t.update(status="done", outcome="complete", branch=delivered["ref"][len("refs/heads/"):], sha=delivered["sha"], note="")
    elif delivered:
        t.update(status="stopped", outcome="partial", branch=delivered["ref"][len("refs/heads/"):], sha=delivered["sha"], note=str(reasons[0])[:200] if reasons else "")
    else:
        why = ch.get("delivery_refused", {}).get("reason") if isinstance(ch.get("delivery_refused"), dict) else ch.get("not_delivered")
        t.update(status="stopped", outcome="undelivered", branch=None, sha=None, note=str(why or (reasons[0] if reasons else "nothing was delivered"))[:200])


def _stop(q: dict, rdir: Path, i: int, why: str, code: int, then: list[tuple[str, str]], say: Callable[[str], None]) -> int:
    t = q["tickets"][i]
    q["stopped"] = {"index": i, "file": t["file"], "why": why, "then": [[a, b] for a, b in then]}
    save(rdir, q)
    say(f"queue {q['name']}: {sum(x['status'] == 'done' for x in q['tickets'])} of {len(q['tickets'])} delivered, ${spent(q):.2f} spent")
    for ln in stop_lines(q):
        say(ln)
    say(f"summary:   {rdir / 'SUMMARY.md'}")
    return code
