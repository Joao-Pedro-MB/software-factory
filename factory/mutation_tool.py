"""A stack's own mutation tool (`[mutation] tool` in stack.toml), the alternative to the factory's text-level changes (`mutate.py`).

The stack names a command of its toolbox with `{files}` where the changed source files go, and a regex whose named groups `killed` and `total` read
the count from its output. The command runs once, in the same sandbox as the stack's other commands (network off), in the set-up export, over the
files the attempt changed (the files that match the stack's `[mutation] paths` and have lines added against HEAD; all of them when none has). What
comes back is a `gate.MutationResult` of the same shape as the built-in check's, so the gate, the state (`mutation_last`), the bench rows and the
review's "Changes no test noticed" see no difference. A tool whose output the pattern cannot read (it did not run, its count is 0) gives
`None`, and the built-in changes are made instead: a stack that declares a tool never has a weaker check than one that declares none. Standard library only;
it runs nothing of the build's code outside `gate.run_cmd`."""
from __future__ import annotations

import math
import re
import shlex
import time
from pathlib import Path
from typing import Callable, Mapping

from . import stacks


def changed_files(sources: Mapping[str, str], added: Mapping[str, set[str]]) -> list[str]:
    """The files of `sources` the attempt added lines to (`added`: path -> lines), or every file when it changed none of them."""
    chosen = sorted(p for p in sources if added.get(p))
    return chosen or sorted(sources)


def command(tool: stacks.MutationTool, files: list[str]) -> str:
    """The tool's command with `{files}` replaced by the quoted paths."""
    return tool.cmd.replace("{files}", " ".join(shlex.quote(f) for f in files))


def run_tool(directory: Path, *, stack: stacks.Stack, sources: Mapping[str, str], added: Mapping[str, set[str]], timeout: int, floor: float,
             sandbox=None, path_first: Path | None = None, env: Mapping[str, str] | None = None,
             before: Callable[[], None] | None = None, fallback: Callable[[str], None] | None = None):
    """The result of the stack's tool over the changed files, or None when the built-in check is to be used (no tool, no file, a tool that exited non-zero, an output
    that gives no count or fewer than `gate.MIN_COUNTED` changes). When it is None because the tool ran and gave nothing to rest a verdict on, `fallback`
    (if given) is called once with a one-line reason, so that the built-in check's result can say the tool failed. Red below `floor` percent, with the survivors the tool printed in the reason, as the built-in check's."""
    from . import gate   # (gate imports this module lazily: the other way would be a cycle)
    m = stack.mutation
    tool = m.tool if m is not None else None
    files = changed_files(sources, added)
    if tool is None or not files:
        return None
    def give_up(why: str) -> None:
        if fallback is not None:
            fallback(f"the stack's mutation tool `{tool.cmd.split()[0][:60]}` gave no usable result ({why}); the built-in mutator was used")
        return None

    started = time.monotonic()
    cap = min(timeout, tool.timeout_s)
    cmd_str = command(tool, files)
    try:
        code, out = gate.run_cmd(cmd_str, directory, cap, sandbox, label="mutation tool run", path_first=path_first, env=env,
                                 **gate._hook(before))
    except OSError as e:
        return give_up(f"OS error launching tool: {e.strerror or type(e).__name__}")
    finally:
        if sandbox is None:   # in place: whatever the tool wrote to the sources is undone, as after the built-in changes
            for path, text in sources.items():
                dst = directory / path
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(text, encoding="utf-8", newline="")
    counts = list(re.finditer(tool.pattern, out, re.MULTILINE))
    if len(counts) != 1:   # no line, or two (whatever a test printed could be the second): not a count to rest a verdict on
        return give_up(f"exit {code}, {'no count line' if not counts else 'more than one count line'}")
    if not gate.read_ok(out, tool.pattern, counts):   # a cut output that may have had more count lines: not a count to rest a verdict on either
        return give_up(f"exit {code}, the output was cut ({gate.cut_bytes(out)} bytes left out) and the count line cannot be trusted")
    try:
        killed, total = int(counts[0].group("killed")), int(counts[0].group("total"))
    except (TypeError, ValueError):
        return give_up(f"exit {code}, a count that is not a number")
    if code != 0 or total < gate.MIN_COUNTED or not 0 <= killed <= total:   # a crashed tool, or too few changes to rest a verdict on: the built-in changes
        return give_up(f"exit {code}, {total} changes counted" if code == 0 else f"exit {code}")
    seconds = time.monotonic() - started
    survivors: tuple[str, ...] = ()
    if tool.survivor:
        lines = [gate._plain(x.group(0).strip())[:gate.MAX_SOURCE_SHOWN * 2] for x in re.finditer(tool.survivor, out, re.MULTILINE)]
        survivors = tuple(lines[:gate.MAX_SURVIVORS_KEPT])
    score = 100.0 * killed / total
    facts = dict(counted=total, noticed=killed, seconds=seconds, survivors=survivors, sites=total, cap=total,
                 needed=math.ceil(total * floor / 100.0 - 1e-9))
    note = f"tool: {total} counted, {killed} noticed, {seconds:.0f}s" + ""
    if score + 1e-9 >= floor:
        return gate.MutationResult(True, note=note, score=round(score, 1), **facts)
    shown = [f"  {s}" for s in survivors[:gate.MAX_SURVIVORS_SHOWN]]
    reason = (f"mutation check: the tests noticed {killed} of {total} changes to the code ({score:.0f}%, minimum {floor:g}%).\n"
              f"The stack's mutation tool (`{tool.cmd.split()[0]}`) changed the code in {len(files)} file(s) and no test failed for {total - killed} of the changes"
              + (":\n" + "\n".join(shown) if shown else ".") +
              "\nNo test failed when each of these changed: add a test for the behaviour that depends on it (assert what the code returns "
              "or stores, not that it ran), or remove the code if nothing depends on it.")
    return gate.MutationResult(False, reason, note, score=round(score, 1), **facts)
