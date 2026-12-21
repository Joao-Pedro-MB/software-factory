"""A stack's files in the build: pinning, placing and reading what the stack contract names.
Helpers over a stack's files and the setup command; loading a stack stays in nodes."""
from __future__ import annotations

import contextlib
import os
from . import export, gate as gate_mod, gitops, safefs, services, stacks
from .gate import GateResult, failure_signature
from .graph import NodeError, RunStopped
from .gatehelpers import quality_cfg


def pin_stack(ctx, state: dict, stack: stacks.Stack) -> None:
    """Make `stack` (as `load_stack` read it from the factory's repository) the stack of this run: its definition, guide and
    files (bytes and modes) are kept in `state["stack_def"]` and the git blob id of each file in `state["stack_files"]`. This is
    the only place a run's stack is pinned: from here on the run is placed, judged and reported by what it kept (`run_stack`),
    so an edit of the factory's repository in the middle of the run changes nothing."""
    ids = {f.path: gitops.blob_id(ctx.ws, f.data) for f in stack.files}
    state["stack"], state["stack_files"], state["stack_def"] = stack.name, ids, stacks.snapshot(stack)
    state.pop("stack_none", None)


def stack_file_ids(state: dict, stack: stacks.Stack) -> dict[str, str]:
    """The ids the run's stack files were pinned to. A run that has a stack and no pins is not pinned again from the files the
    factory has now (that would judge the build by whatever they are today): it stops (RunStopped)."""
    ids = state.get("stack_files")
    if (not isinstance(ids, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in ids.items())
            or set(ids) != set(stack.file_paths)):
        raise RunStopped(f"this run has stack {stack.name} but not the ids its files were pinned to (state[\"stack_files\"] is "
                         "missing or damaged): it cannot be judged against them, and they are never pinned again from the "
                         "factory's repository in the middle of a run. Start a new run")
    return ids


def place_stack_files(ctx, state: dict, stack: stacks.Stack) -> None:
    """Write the stack's files into the workspace, over whatever is there (at every scaffold attempt, so one an earlier
    attempt changed is restored). The bytes are the run's own (`stack` is `run_stack`'s: they are in its state) and each must
    be the one the run was pinned to, else the run stops: no gate could judge a build against anything else. The factory's
    repository is not read."""
    ids = stack_file_ids(state, stack)
    for f in stack.files:
        if gitops.blob_id(ctx.ws, f.data) != ids.get(f.path):
            raise RunStopped(f"stack file {f.path} of stack {stack.name} is not the file this run was pinned to (its state is "
                             "damaged, or the run began before definitions were kept and the factory's file has been edited "
                             "since). Start a new run")
        try:
            safefs.write(ctx.ws, f.path, f.data)
            os.chmod(ctx.ws / f.path, 0o755 if f.executable else 0o644)
        except OSError as e:
            raise NodeError(f"stack file {f.path} cannot be written: {e.strerror or type(e).__name__}") from None


def stack_file_problems(ctx, state: dict, stack: stacks.Stack, tree: str) -> str:
    """"" when every file of the stack is in `tree` as the run was pinned to it (`gate_mod.stack_file_problems` compares)."""
    ids = stack_file_ids(state, stack)
    return gate_mod.stack_file_problems(stack, ids, gitops.tree_blob_ids(ctx.ws, tree, list(ids)))


def signature_of(g: GateResult) -> str:
    """The failure signature of a red result: what it said and printed, and which stage of a stack's gate it came from."""
    return failure_signature(g.reason, g.output_tail, g.stage)


def contract_of_head(ctx) -> dict:
    """The contract of HEAD ({} when it has no usable one)."""
    try:
        return gate_mod.contract_of(ctx.ws, gitops.head_tree(ctx.ws), bool(quality_cfg(ctx).get("stacks")), bool(services.configured(ctx.cfg)))[0]
    except ValueError:
        return {}


def setup_cmd_of(ctx, tree: str) -> str | None:
    """The `setup_cmd` of the contract `tree` holds (None when it has none or no usable contract)."""
    try:
        return gate_mod.contract_of(ctx.ws, tree, bool(quality_cfg(ctx).get("stacks")), bool(services.configured(ctx.cfg)))[0].get("setup_cmd")
    except ValueError:
        return None


@contextlib.contextmanager
def exported(ctx, tree: str, setup_cmd: str | None = None):
    """An export of `tree` for ONE use (the gate, the scenarios, a judging session). With the sandbox on it is the export
    cached for that tree and stays; with it off it is built afresh and deleted afterwards, whatever happens. A `setup_cmd`
    is for orchestrator-run commands (tests, scenarios) and for the review session of a build with a stack: the judging
    sessions of a build without one are always given the plain export. When the `setup_cmd` fails the use gets the plain
    export instead (the gate has said `setup failed`)."""
    # a build with a stack has its failed setup run once more, as the gate's is (`export.prepared_retrying`: the network step of a gate)
    exp, setup = (export.prepared_retrying if getattr(ctx, "stack_plugin", False) and setup_cmd else export.prepared)(ctx, tree, setup_cmd=setup_cmd)
    if not setup.ok:
        exp, _ = export.prepared(ctx, tree, setup_cmd=None)
    try:
        yield exp
    finally:
        if ctx.command_sandbox is None:
            export.dispose(exp)


# The ignore rules the factory writes when the project has none. Everything that can be anchored is anchored to the
# repository root: an unanchored `target/` or `build/` would also ignore `tests/target/test_zz.py`, which git would then
# not track and the export the tests run on would not hold.
DEFAULT_GITIGNORE = (
    ".factory/logs/\n.factory/state.json\n.factory/lock\n.factory/holdout/\n.factory/errors.log\n.factory/events.jsonl\n"   # a slash inside: root
    "/.venv/\n/node_modules/\n/dist/\n/build/\n/target/\n/.env\n"
    "# a commit never holds bytecode (the tree check refuses __pycache__, *.pyc and *.pyo at any depth), so these two stay\n"
    "# unanchored: python writes them in every package\n"
    "__pycache__/\n*.pyc\n")


def ignore_stack_outputs(ctx, state: dict, stack: "stacks.Stack | None") -> None:
    """Keep what the stack's own tools write in the workspace (coverage data, caches, build output: `stack.gitignore`) out of the commit. A product
    build gets the lines it lacks appended to its `.gitignore` (a session that rewrites the file loses them: this runs again after every session);
    a change run does not touch the owner's `.gitignore`: the lines go to `.git/info/exclude`, which is no part of any tree. Never fatal."""
    if stack is None or not stack.gitignore:
        return
    try:
        if state.get("change"):
            for pattern in stack.gitignore:
                # a project that tracks what the pattern names (a committed `vendor/`) keeps tracking it: new files there must be staged too
                if not gitops.git(ctx.ws, "ls-files", "-z", "-c", "-i", f"--exclude={pattern}", check=False, strip=False, raw=True):
                    gitops.exclude(ctx.ws, pattern)
            return
        try:
            current = safefs.read(ctx.ws, ".gitignore", 1024 * 1024).decode("utf-8", "replace")
        except (FileNotFoundError, safefs.NotRegular):
            current = ""
        if lacking := [x for x in stack.gitignore if x not in current.splitlines()]:
            lead = "\n" if current and not current.endswith("\n") else ""
            safefs.write(ctx.ws, ".gitignore", lead + "# what the stack's own tools write (the stack's `gitignore`)\n" + "\n".join(lacking) + "\n", append=True)
    except (OSError, ValueError, safefs.Unsafe, RuntimeError):
        pass
