"""The toolbox: the judges of a stack (linters, a type checker) installed by the operator into a directory the factory owns.

A stack's `[toolbox]` (`stacks.Toolbox`) says how to install them (`install`, run on the host with the network on), how to tell
that they work (`check`) and which directory of the toolbox goes first on PATH (`bin`). The directory is
`<toolbox_dir>/<stack>-<digest>` (`path_of`): the digest covers the table and the files the install names, so a changed definition is
a new directory and the old one is left where it is. `toolbox_dir` is one directory for every run of this factory checkout, outside
`[sandbox] state_dir` (whose subdirectories are the builds', one per slug: a build named `toolbox` would share it).

Nothing here is done by a run: `install` is `factory stacks install <name>`, an explicit command of the operator, and a run only
finds the toolbox there (`nodes.tools_problem` asks `problem`) and binds it read-only into the sandboxes. The agent never writes it:
it is not under a build's workspace or private home, and every sandbox sees it read-only.

A half-installed toolbox never has its final name. `install` builds in a temporary directory beside the final one, runs `check`
there, renames it into place, and runs `check` again at the final path (a toolbox that remembers where it was installed does not
survive the rename: the install of a stack must make it relocatable). `--force` moves what was there aside first and puts it back
when the new one does not pass.
"""
from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from . import export, gate, procio, safefs, stacks
from . import sandbox as sb

DEFAULT_DIR = "~/.local/state/software-factory/toolbox"
INSTALL_TIMEOUT_S = 1800   # `toolbox_install_timeout_s` in the configuration, when it is not set
CHECK_TIMEOUT_S = 120      # one `check`, on the host or in a sandbox
TAIL_CHARS = 3000


def root(cfg: dict) -> Path:
    """The directory that holds every toolbox: `toolbox_dir`, or `toolbox` next to the sandbox's `state_dir`."""
    if cfg.get("toolbox_dir"):
        return Path(cfg["toolbox_dir"]).expanduser()
    if state := (cfg.get("sandbox") or {}).get("state_dir"):
        return Path(state).expanduser().parent / "toolbox"
    return Path(DEFAULT_DIR).expanduser()


def check_config(cfg: dict) -> str | None:
    """A problem with `toolbox_dir` (a non-empty path), or None."""
    if "toolbox_dir" in cfg and (not isinstance(cfg["toolbox_dir"], str) or not cfg["toolbox_dir"].strip() or "\0" in cfg["toolbox_dir"]):
        return "toolbox_dir must be a path (the directory the factory's toolboxes are installed in)"
    return None


def path_of(cfg: dict, stack: stacks.Stack) -> Path | None:
    """The directory of `stack`'s toolbox, installed or not (None when the stack has none)."""
    return None if stack.toolbox is None else root(cfg) / stack.toolbox.dirname(stack.name)


def install_command(stack: stacks.Stack) -> str:
    """The command the operator runs to install the toolbox of `stack`."""
    return f"bin/factory stacks install {stack.name}"


def private_problem(path: Path) -> str | None:
    """Why `path` is not a directory only this user can change (a link, not a directory, another user's, or writable by group or
    others: whoever can write it can replace a judge), or None. Looked at without following a link."""
    try:
        st = os.lstat(path)
    except OSError as e:
        return f"{path} cannot be looked at ({e.strerror})"
    if not stat.S_ISDIR(st.st_mode):
        return f"{path} is not a plain directory (a link, or not a directory)"
    if st.st_uid != os.getuid():
        return f"{path} is owned by someone else"
    if st.st_mode & 0o022:
        return f"{path} can be written by others (chmod go-w it)"
    return None


def _host(cmd: str, timeout: int, cwd: Path | None = None) -> tuple[int, str]:
    """Run `cmd` through `sh -c` on the host with the network on (the environment is the operator's, secrets scrubbed as for a
    build); (exit code, output). A timeout is 124. What the command left running does not outlive it, and what it writes later than
    `procio.EXIT_GRACE` after the command exited is not read."""
    proc = subprocess.Popen(["sh", "-c", cmd], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                            env=sb.scrub_env(dict(os.environ)))
    sink = gate.Output()   # capped, head and tail (an install can print without end)
    try:
        procio.pump(proc, [proc.stdout], [sink], None, timeout)
    except subprocess.TimeoutExpired:
        gate.kill_and_drain(proc, sink)
        return 124, sink.text() + f"\n[factory] timed out after {timeout}s"
    except BaseException:   # Ctrl-C and the like: the command (an install, a check) must not outlive the orchestrator
        procio.kill_group(proc)
        raise
    procio.kill_group(proc)   # what the command left running ends with it (its exit status is already read); closes the pipe
    return proc.returncode, sink.text()


def _usable(stack: stacks.Stack, directory: Path) -> tuple[bool, str]:
    """(whether `check` exits 0 for the toolbox at `directory`, run on the host, its output)."""
    code, out = _host(stack.toolbox.fill(stack.toolbox.check, directory, None), CHECK_TIMEOUT_S)
    return code == 0, out


def _load(cfg: dict, name: str, out: Callable[[str], None]) -> stacks.Stack | None:
    try:
        stack = stacks.load(stacks.stacks_path(cfg), name)
    except stacks.StackError as e:
        out(f"FAILED: {e}")
        return None
    if stack.toolbox is None:
        out(f"FAILED: stack {name} has no [toolbox]: nothing to install")
        return None
    return stack


def _tail(text: str) -> str:
    return "\n".join("    | " + line for line in text.strip()[-TAIL_CHARS:].splitlines())


def install(cfg: dict, name: str, *, force: bool = False, out: Callable[[str], None] = print) -> int:
    """`factory stacks install <name>`: install the toolbox of the stack into `path_of`, and report it on `out`. 0 when it is
    installed (now, or already: an existing directory whose `check` passes is left alone unless `force`), 1 when it is not."""
    stack = _load(cfg, name, out)
    if stack is None:
        return 1
    box, final = stack.toolbox, path_of(cfg, stack)
    parent = final.parent
    try:
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError as e:
        out(f"FAILED: the toolbox directory {parent} cannot be made ({e.strerror})")
        return 1
    if problem := private_problem(parent):
        out(f"FAILED: the toolbox directory must be a private directory of this user: {problem}")
        return 1
    if os.path.lexists(final):
        if (problem := private_problem(final)):
            out(f"FAILED: {problem}; remove it and install again")
            return 1
        if not force and _usable(stack, final)[0]:
            out(f"already installed: {final}")
            return 0
    out(f"installing the {name} toolbox into {final} (digest {box.digest[:16]})")
    work = Path(tempfile.mkdtemp(prefix=f".{box.dirname(name)}-", dir=parent))
    aside = None
    try:
        code, text = _host(box.fill(box.install, work, stacks.stacks_path(cfg) / name), cfg.get("toolbox_install_timeout_s", INSTALL_TIMEOUT_S), work)
        if code != 0:
            out(f"FAILED: the install exited {code}\n{_tail(text)}")
            return 1
        ok, text = _usable(stack, work)
        if not ok:
            out(f"FAILED: the install exited 0 but the check does not pass:\n{_tail(text)}")
            return 1
        if os.path.lexists(final):   # a toolbox that is broken, or `--force`: moved aside, put back if the new one does not pass
            aside = Path(tempfile.mkdtemp(prefix=f".{box.dirname(name)}-old-", dir=parent))
            os.rename(final, aside / "toolbox")
        try:
            os.rename(work, final)
        except OSError as e:
            if e.errno not in (errno.ENOTEMPTY, errno.EEXIST) or not os.path.lexists(final):
                raise
            # another `stacks install` of the same toolbox put its directory there first (the digest names the directory, so it is the
            # same one): this install lost the rename. What is there is checked, not trusted, and not replaced.
            if (bad := private_problem(final)) is not None or not (ok := _usable(stack, final))[0]:
                out(f"FAILED: another install put {final} there first, and it is not usable"
                    + (f": {bad}" if bad else f":\n{_tail(ok[1])}") + "\nrun this command again with --force")
                return 1
            out(f"already installed: {final} (another install finished first)")
            return 0
        ok, text = _usable(stack, final)
        if not ok:   # it does not survive the rename: leave nothing under the final name
            os.rename(final, work)
            if aside is not None:
                os.rename(aside / "toolbox", final)
            out(f"FAILED: the check passed in the temporary directory but not at {final} (the toolbox must be relocatable):\n{_tail(text)}")
            return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if aside is not None:
            if not os.path.lexists(final) and (aside / "toolbox").exists():
                os.rename(aside / "toolbox", final)
            shutil.rmtree(aside, ignore_errors=True)
    out(f"installed: {final}")
    return 0


def list_stacks(cfg: dict, out: Callable[[str], None] = print) -> int:
    """`factory stacks list`: one line per stack of `stacks_dir`: whether `[quality] stacks` allows it, its tools, its toolbox."""
    base = stacks.stacks_path(cfg)
    allowed = (cfg.get("quality") or {}).get("stacks") or []
    names = sorted(p.parent.name for p in base.glob("*/stack.toml")) if base.is_dir() else []
    if not names:
        out(f"no stacks in {base}")
        return 0
    for name in names:
        try:
            stack = stacks.load(base, name)
        except stacks.StackError as e:
            out(f"{name:<10} cannot be used: {safefs.text(str(e))[:200]}")
            continue
        if stack.toolbox is None:
            box = "no toolbox"
        else:
            path = path_of(cfg, stack)
            installed = path.is_dir() and private_problem(path) is None and _usable(stack, path)[0]
            box = f"toolbox installed: {path}" if installed else f"toolbox not installed: {install_command(stack)}"
        out(f"{name:<10} {'allowed' if name in allowed else 'not allowed'}; tools: {', '.join(stack.tools) or '-'}; {box}")
    return 0


def problem(ctx, stack: stacks.Stack, resume: bool = True) -> str:
    """Why the run `ctx` cannot use the toolbox of `stack`, "" when it can (and always for a stack without one, which also clears
    what an earlier stack's toolbox left in `ctx`: `ctx.set_toolbox`). The toolbox must be a private directory that is installed
    and its `check` must exit 0 where the stages will run: inside the command sandbox, in a throwaway view, with the stage
    environment (the toolbox bound read-only, its `bin` first on PATH). Run before any session is paid for, and at every resume. What
    to do ends the text (`resume`: with `factory resume <run> --retry`, for a run that exists; without, for the operator who is told at the start of a
    run what a build goes without). The check never installs anything: that is an operator's command."""
    ctx.set_toolbox(stack)
    box = stack.toolbox
    if box is None:
        return ""
    path = path_of(ctx.cfg, stack)
    then = f", then `factory resume {ctx.ws.name} --retry`" if resume else ""
    again = f"`{install_command(stack)}`{then}"
    if not os.path.lexists(path):
        return f"stack {stack.name} needs its toolbox ({path}) and it is not installed: run {again}"
    if bad := private_problem(path.parent) or private_problem(path):
        return f"stack {stack.name}'s toolbox cannot be trusted: {bad}"
    if not (path / box.bin).is_dir():   # a directory that is there and has no `bin/` (a install that was cut short, or by hand): say so here,
        return (f"stack {stack.name}'s toolbox ({path}) has no {box.bin}/ directory, so no tool of it could be found: "   # not as a ValueError
                f"install it again with `{install_command(stack)} --force`{then}")
    policy = export.view(ctx.command_sandbox, ctx.ws)
    scratch = ctx.export_root
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".probe-", dir=scratch) as empty:   # the view masks the workspace: run in an empty directory
        try:
            code, out = gate.run_cmd(box.fill(box.check, path, None), Path(empty), CHECK_TIMEOUT_S, policy, label="toolbox check",
                                     path_first=ctx.host_path_first)
        except ValueError as e:   # a sandbox policy that does not fit (a deny_read path that covers the toolbox, ...): the operator's to fix
            return f"stack {stack.name}'s toolbox ({path}) cannot be used in the sandbox: {safefs.text(str(e))[:300]}"
    if code == 0:
        return ""
    where = "inside the sandbox" if policy is not None else "on the host"
    hint = ("If it needs an interpreter or a library that lives under your home, list that directory in [sandbox] home_readable. "
            if policy is not None else "")
    return (f"stack {stack.name}'s toolbox is installed ({path}) but its check does not pass {where} (exit {code}):\n{_tail(out)}\n"
            f"{hint}Install it again with `{install_command(stack)} --force`{then}.")
