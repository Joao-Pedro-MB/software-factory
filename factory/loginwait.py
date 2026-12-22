"""A stored login that is about to lapse is waited out, not failed.

The CLI renews the stored OAuth login (8 hours) only once it HAS lapsed: a call made before leaves the expiry where it was. So for the
length of a session (and a margin) before every lapse no session may start (`sandbox.require_login`: it would refresh a copy of the login and
throw the rotated token away), and nothing the operator does helps. An unattended run waits instead: it sleeps until the login has lapsed (never
longer than the session bound plus `SLACK_S`), renews it with one minimal call of the CLI made outside the sandbox with the operator's own
environment, reads the expiry again, and goes on when it is good. The login is looked at again before the sleep, between its pieces and
after it: one that is good (another process or the operator renewed it) ends the wait, and with it the call. Processes that wait for the
same lapse wake a few seconds apart (`offset_s`). A login that is still short ends the run as it always did, with what was
tried. Only a stored login is waited for: a token or an API key in the environment never raises `LoginExpiring`. `login_wait = false` is the old
behaviour. The wait is `timings["wait"]["login"]`, a renewal's cost is `cost_by_node["login_renew"]`, the events are `login_wait` and
`login_renewed`. A kill during the wait leaves the node to run again from its start, as a kill during a session does."""
from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import limits, models, procio, safefs, timings

MARGIN_S = 60            # slept past the lapse
SLACK_S = 300            # the wait is never longer than the session bound plus this
MAX_PER_NODE = 3         # waits of one node in a row (a login that does not hold after a renewal must not loop)
RENEW_TIMEOUT_S = 90
LOCK_WAIT_S = RENEW_TIMEOUT_S + 30   # another process's renewal takes up to its timeout (and the reading of the result): that long is waited for it
LOCK_POLL_S = 0.5
LOCK_NAME = "login-renew.lock"
RENEW_BUDGET_USD = 0.05
RENEW_PROMPT = "Reply with the single word: ok"
DEFAULT_MODEL = limits.PROBE_MODEL


def offset_s() -> int:
    """Seconds added to the wake time, 5 to 60, from the process id: factory processes that wait for the same lapse do not all renew at the
    same instant (the same process always gets the same one)."""
    return 5 + os.getpid() % 56


def renew_model(cfg: dict) -> str:
    """The cheapest (`models.weight`) of the Claude models the configuration names, the default when it names none the factory can price. The call renews the
    stored Claude login and goes to the `claude` CLI, so only a Claude model is asked (a model of another provider could not run on that login), and under the name
    the CLI takes: `anthropic/<name>` is passed on as `<name>`."""
    named = [m for m in (cfg.get("models") or {}).values() if isinstance(m, str) and models.tier(m) is not None and models.weight(m, cfg) is not None]
    best = min(named, key=lambda m: models.weight(m, cfg)) if named else DEFAULT_MODEL
    return best.strip()[len("anthropic/"):] if best.strip().lower().startswith("anthropic/") else best


def enabled(cfg: dict) -> bool:
    """`login_wait` is true: `cli.load_config` always sets it (true by default), so a configuration that does not have it (a test's) never waits."""
    return cfg.get("login_wait") is True


def within(cfg: dict, node: str | None = None) -> float:
    """The login a session of `node` needs (the longest session when no node is named) to outlast, as `sessionrecords.preflight` asks."""
    from . import sandbox
    timeouts = cfg.get("timeouts_s", {})
    longest = timeouts.get(node, timeouts.get("default", 0)) if node else max([*timeouts.values(), 0])
    return longest + sandbox.LOGIN_MARGIN_S


def renew(model: str, timeout: float = RENEW_TIMEOUT_S) -> tuple[float, str]:
    """One minimal CLI call, outside the sandbox with this process's own environment, in an empty temporary directory (no project instructions),
    no tools, no plugin, no settings of the operator's, nothing kept: (the cost to charge, what happened, in a few words). The cost is what the
    CLI reports, held between 0 and `RENEW_BUDGET_USD`; a call that ran and reported nothing usable (it timed out, or its output is not JSON
    with a cost) is charged the whole budget, as a probe is (`limits._ask`); a call that could not run, 0. Never raises."""
    from . import llm
    try:
        cmd = llm.build_cmd(model=model, effort=None, schema=None, tools=[], allowed=[], budget=RENEW_BUDGET_USD, isolation="project", persist=False)
        with tempfile.TemporaryDirectory(prefix="login-renew-") as cwd:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd, env=dict(os.environ),
                                    start_new_session=True)   # its own process group: a timeout or an interrupt ends what the CLI started too
            try:
                out, err = proc.communicate(RENEW_PROMPT, timeout=timeout)
            except BaseException:
                procio.kill_group(proc)
                raise
            done = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        return RENEW_BUDGET_USD, f"the CLI call timed out after {timeout:g} s"
    except (OSError, ValueError) as e:
        return 0.0, f"the CLI call could not run ({type(e).__name__})"
    try:
        got = limits._number(json.loads(done.stdout).get("total_cost_usd"))
    except (ValueError, AttributeError, RecursionError):
        got = None
    cost = RENEW_BUDGET_USD if got is None else min(max(got, 0.0), RENEW_BUDGET_USD)
    return cost, f"the CLI call ended with exit code {done.returncode}"


def lock_path(cfg: dict) -> Path:
    """The file that orders the renewals of every factory process of this user: in the factory's state directory (`[sandbox] state_dir`)."""
    from . import sandbox
    return Path((cfg.get("sandbox") or {}).get("state_dir", sandbox.DEFAULT_STATE_DIR)).expanduser() / LOCK_NAME


@contextlib.contextmanager
def renewing(cfg: dict, *, wait_s: float | None = None, log: Callable[[str], None] | None = None):
    """Hold the exclusive lock of the renewal (`flock`, so a killed process frees it) and yield True; yield False when it could not be had within
    `wait_s` seconds (another process is still renewing: only EWOULDBLOCK and EAGAIN mean that); yield True too, unlocked, when the lock file cannot
    be made at all or its filesystem has no locks (ENOLCK, EOPNOTSUPP, EINVAL: as before this lock; `log`, stderr when none, says so once). Two processes that both found the login short would otherwise both run the CLI, and the second rotation of the refresh token leaves one
    of them holding a dead one: whoever gets the lock looks at the login again before it renews."""
    wait_s = LOCK_WAIT_S if wait_s is None else wait_s
    fd = None
    try:
        path = lock_path(cfg)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError:
        fd = None
    got = True
    try:
        if fd is not None:
            end = time.monotonic() + wait_s
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as e:
                    if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):   # not held: there are no locks here, and a renewal must not wait for ever for one
                        (log or (lambda m: print(m, file=sys.stderr)))(
                            f"  note: the filesystem of {path} does not support file locks ({e.strerror or e}): renewing the login without one")
                        break
                    if time.monotonic() >= end:
                        got = False
                        break
                    time.sleep(LOCK_POLL_S)
        yield got
    finally:
        if fd is not None:
            os.close(fd)   # closing releases the lock


def settle(ctx, state: dict | None, node: str, *, limit: float) -> str | None:
    """Sleep until the stored login lapses, renew it, and look again. None: the login now outlasts `limit` seconds (at once when it already does:
    nothing is slept, nothing is called). Else a one-line account of what was tried (for the run's failure). Raises only KeyboardInterrupt, from the sleep."""
    from . import sandbox
    clock = getattr(ctx, "clock", None) or time.time

    def good() -> bool:
        return sandbox.login_problem(within=limit, now=clock) is None
    if good():   # renewed by another process or by the operator since the refusal
        return None
    now = clock()
    exp = sandbox.login_expiry()
    wait = 0.0 if exp is None or exp <= now else min(exp - now + MARGIN_S + offset_s(), limit + SLACK_S)
    until = now + wait
    ctx.log(f"  the stored Claude login lapses at {limits.when(exp) if exp else 'an unknown time'} and is renewed only after that: waiting "
            f"{round(wait / 60)} minutes, then renewing it with one small call of the CLI, and going on with {node}")
    hook = getattr(ctx, "event", None)
    if hook is not None:
        hook("login_wait", node=node, wait_s=round(wait), until=round(until), lapses=round(exp) if exp else None)
    if wait > 0:
        with timings.waiting(ctx, state, "login"):
            limits.sleep_until(ctx, until, clock, stop=good)   # the login is read again between the pieces
    cost, note, renewed = 0.0, "", False
    if not good():
        with renewing(ctx.cfg, log=ctx.log) as got:
            if not got:   # another process was still renewing when the wait ended: no second call, the login is read again below (this process renewed nothing)
                cost, note = 0.0, "another factory process was renewing it and did not finish"
            elif not good():   # looked at again under the lock: the process that held it before may have renewed
                renewed = True
                try:
                    cost, note = (getattr(ctx, "renew_login", None) or renew)(renew_model(ctx.cfg))
                except Exception as e:   # a renewal that fails is a login that is still short
                    cost, note = 0.0, f"the renewal call failed ({type(e).__name__})"
    if isinstance(state, dict) and isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
        state["cost_usd"] = state.get("cost_usd", 0.0) + cost
        by_node = state.setdefault("cost_by_node", {})
        by_node["login_renew"] = round(by_node.get("login_renew", 0.0) + cost, 4)
    problem = sandbox.login_problem(within=limit, now=clock)
    if hook is not None:
        hook("login_renewed", node=node, ok=problem is None, renewed=renewed, cost_usd=round(cost, 4) if isinstance(cost, (int, float)) else 0)
    if problem is None:
        ctx.log("  the stored Claude login is " + ("renewed" if renewed else "good again (renewed elsewhere)") + "; going on")
        return None
    return f"{problem}. Waited for the login to lapse and renewed it with one call of the CLI ({safefs.text(note)[:200]}), and it is still short"


def wanted(ctx, state: dict, node: str, error: Exception) -> bool:
    """Whether `error` is a lapsing stored login this run waits for: the setting is on and this node has not waited `MAX_PER_NODE` times in a row."""
    return bool(getattr(error, "waitable", False)) and enabled(ctx.cfg) and state.get("login_waits", {}).get(node, 0) < MAX_PER_NODE


def handle(ctx, state: dict, node: str, error: Exception | None = None) -> str:
    """Wait the lapse out and renew (`settle`): "retry" (run the node again) or the message that ends the run. The login must outlast what the
    refused session needed (`error.valid_for`; the graph node's own timeout when the error does not say)."""
    book = state.setdefault("login_waits", {})
    book[node] = book.get(node, 0) + 1
    need = getattr(error, "valid_for", None)
    limit = float(need) if isinstance(need, (int, float)) and not isinstance(need, bool) and need > 0 else within(ctx.cfg, node)
    bad = settle(ctx, state, node, limit=limit)
    return "retry" if bad is None else bad
