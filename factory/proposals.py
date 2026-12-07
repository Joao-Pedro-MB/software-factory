"""`factory lessons propose` and `factory lessons record`: how a candidate lesson becomes a patch a person can review, and how
the decision about it is kept.

This is the only path by which what a run produced can change the factory's own definition, and a person stands on it.
The text of a run reaches a retro session, the retro writes a lesson, and a lesson asks for a change to a prompt or a
skill that every later build reads. Three things stand between the two, and none of them is a request to a model to
behave:

1. Patch scope, enforced here on the patch itself (`check_patch`), whoever wrote it. A patch is parsed and refused whole
   unless every path it names, old or new, is an existing regular file that is either `prompts/<name>.md`, one of the six blocks `prompts/stack/<node>.md` (`stacks.BLOCK_NODES`) or markdown below
   `plugin/skills/`. Refused: orchestrator code and configuration (`factory/`, `bin/`, `config.toml`, `tests/`, `mcp/`, the
   bench, anything else), a path that climbs (`..`), is absolute or goes through a link, a new, deleted, renamed, copied,
   binary or mode-changed file, a hunk that does not apply to the current tree, and the prompts of the lesson machinery
   itself (`retro`, `propose`). Inside `plugin/` only text a session reads is in scope: a hook, a script, a JSON or
   settings file, an agent definition (its front matter grants tools), the manifest, and a skill's front matter
   (`allowed-tools`, hooks) are not. The decision: allow what a session reads, refuse what it would run or what changes
   its permissions.
2. A person. `propose` writes a patch and a patched copy of the one directory it touches below `proposals/<lesson id>/`,
   and prints how to try it. It never writes `prompts/` or `plugin/`, never touches the git index, and nothing in the
   factory loads the proposals directory. Applying the patch is a person's `git apply`.
3. The bench. A variant whose `prompts_dir` or `plugin_dir` is the patched copy is built and graded against `base` with
   the owner's scenarios; `lessons record` keeps the sweep's own comparison next to the decision and will not record an
   acceptance the comparison shows to be worse.

Who writes the patch text: a private session with no tools, no plugin and no factory rules, in an empty directory, that is
given the lesson (fenced as data) and the target file's current text, and answers with at most a few exact replacements
(`old` text that occurs once, `new` text). The orchestrator makes the patch from those itself with `difflib`, then runs it
through `check_patch` like any other, so the session never names a path and never writes a file. Its output is data until
a person applies it. No target kind can be patched without a session: a lesson is prose, and turning it into a change to a
prompt is the model's job. A `gate_check` or `config` lesson cannot be patched under the scope rule (the gate and the
configuration are not prompts), so `propose` refuses it and names the manual path.

The lessons log (`docs/lessons-log.md`) is a file in the repository that a person reads and edits and that commands only
append to, one entry per decision, in a fixed shape (`render_entry`, `parse_log`). Every text in an entry is one bounded
line after a fixed label, so lesson text cannot start another entry or change a field; an entry is parsed back before it is
written."""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import tempfile
import time
import types
from pathlib import Path
from string import Template

from . import benchreport, retro, safefs, stacks
from .nodes import ROOT, fenced, line

MAX_PATCH = 64 * 1024
MAX_FILE = 64 * 1024
MAX_FILES = 5
MAX_HUNKS = 50
MAX_EDITS, MAX_OLD, MAX_NEW = 5, 2000, 4000
LOCKED = ("retro", "propose")       # the lesson machinery's own prompts are not a target
SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}")
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
GIT_HEADER = re.compile(r"diff --git a/(\S+) b/(\S+)")
WHAT_CHANGES = "prompts/<name>.md, prompts/stack/<node>.md and markdown below plugin/skills/"


class PatchRefused(ValueError):
    """The patch is refused whole; the message says why and never quotes more than a bounded path."""


def shown(path: str) -> str:
    return line(path)[:80]


def scope_problem(path: str) -> str | None:
    """Why `path` (as a patch names it) is outside what a lesson may change, or None."""
    parts = path.split("/")
    bad = (not path or "\\" in path or any(p in ("", ".", "..") for p in parts) or not all(SEGMENT.fullmatch(p) for p in parts))
    if not bad:
        if len(parts) == 2 and parts[0] == "prompts" and parts[1].endswith(".md") and parts[1][:-3] not in LOCKED \
                and SEGMENT.fullmatch(parts[1][:-3]):
            return None
        if len(parts) == 3 and parts[:2] == ["prompts", "stack"] and parts[2].endswith(".md") and parts[2][:-3] in stacks.BLOCK_NODES:
            return None   # the text a build with a stack adds to a node's prompt: a prompt like any other, and a bench variant's `prompts_dir` has it
        if len(parts) >= 4 and parts[0] == "plugin" and parts[1] == "skills" and parts[-1].endswith(".md"):
            return None
    why = ("only text a session reads is in scope in plugin/ (not a hook, script, JSON or settings file, agent or the manifest)"
           if parts[:1] == ["plugin"] else f"a lesson may change only {WHAT_CHANGES}")
    return f"{shown(path)} is outside what a lesson patch may change: {why}"


def read_tree_file(root: Path, rel: str) -> str:
    """The text of `rel` below `root`, which must be an existing regular file reached through no link."""
    here = root
    for part in rel.split("/"):
        here = here / part
        try:
            st = os.lstat(here)
        except FileNotFoundError:
            raise PatchRefused(f"{shown(rel)} is missing from the current tree: a patch may only change files that exist") from None
        except OSError:
            raise PatchRefused(f"{shown(rel)} cannot be read") from None
        if os.path.islink(here):
            raise PatchRefused(f"{shown(rel)} is or is below a link")
    if not os.path.isfile(here) or st.st_size > MAX_FILE:
        raise PatchRefused(f"{shown(rel)} is not a plain text file of at most {MAX_FILE >> 10} KB")
    try:
        fd = os.open(here, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            return f.read(MAX_FILE + 1).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise PatchRefused(f"{shown(rel)} is not readable UTF-8 text") from None


def printable(text: str) -> bool:
    return all(c in "\n\t" or c.isprintable() for c in text)


def front_matter(text: str) -> str:
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---\n", 3)
    return text if end < 0 else text[:end + 5]


def pieces(text: str) -> list[str]:
    return re.findall(r"[^\n]*\n|[^\n]+", text)


EXTENDED = (("old mode", "changes a file mode"), ("new mode", "changes a file mode"),
            ("new file mode", "creates a new file"), ("deleted file mode", "deletes a file"),
            ("rename ", "renames a file"), ("similarity index", "renames or copies a file"),
            ("dissimilarity index", "renames or copies a file"), ("copy ", "copies a file"),
            ("Binary files", "changes a binary file"), ("GIT binary patch", "changes a binary file"))


def diff_name(raw: str, side: str) -> str:
    """A `---` or `+++` name without its `a/` or `b/`. The prefix is required: `git apply` always removes the first path
    component, so a name without one would mean a different file to git than to this check."""
    name = raw.split("\t")[0]
    if not name.startswith(side + "/"):
        raise PatchRefused(f"a file name in a patch must start with `{side}/` (a prefix is required so that git and this check read the same path)")
    return name[2:]


def parse(patch: object) -> list[dict]:
    """The files a patch changes: {path, hunks: [(old_start, old_count, new_count, body)]}. Every path it names is checked
    against the scope as soon as it is read; anything not a plain unified diff of existing files is refused."""
    if not isinstance(patch, str) or not patch.strip():
        raise PatchRefused("the patch is empty")
    if len(patch) > MAX_PATCH:
        raise PatchRefused(f"the patch is larger than {MAX_PATCH >> 10} KB")
    if not printable(patch):
        raise PatchRefused("the patch holds control or invisible characters")
    if not patch.endswith("\n"):
        raise PatchRefused("the patch does not end with a newline")
    rows = patch.split("\n")[:-1]
    out: list[dict] = []
    cur: dict | None = None
    i = 0

    def named(*paths: str) -> None:
        for p in paths:
            if problem := scope_problem(p):
                raise PatchRefused(problem)

    while i < len(rows):
        row = rows[i]
        if row.startswith("diff --git "):
            m = GIT_HEADER.fullmatch(row)
            if not m:
                raise PatchRefused("a diff header names a path this tool does not read (spaces, quotes): refused")
            named(m.group(1), m.group(2))
            if m.group(1) != m.group(2):
                raise PatchRefused(f"{shown(m.group(1))} is renamed or copied: a lesson patch changes files in place")
            cur = {"path": m.group(1), "hunks": [], "git": True}
            out.append(cur)
            i += 1
            while i < len(rows) and not rows[i].startswith(("--- ", "diff --git ")):
                ext = rows[i]
                if ext.startswith("index "):
                    mode = ext.split()[-1] if len(ext.split()) > 2 else "100644"
                    if mode != "100644":
                        raise PatchRefused("the patch changes a file mode or a link")
                else:
                    why = next((w for k, w in EXTENDED if ext.startswith(k)), None)
                    raise PatchRefused(f"the patch {why or 'has a header this tool does not read'}")
                i += 1
            if i >= len(rows) or rows[i].startswith("diff --git "):
                raise PatchRefused(f"{shown(cur['path'])} has no changes")
        if i < len(rows) and rows[i].startswith("--- "):
            if cur is None or cur.get("seen") or not cur.get("git"):
                cur = {"path": None, "hunks": [], "git": False}
                out.append(cur)
            cur["seen"] = True
            old = rows[i][4:].split("\t")[0]
            if i + 1 >= len(rows) or not rows[i + 1].startswith("+++ "):
                raise PatchRefused("a '---' line is not followed by '+++'")
            new = rows[i + 1][4:].split("\t")[0]
            if old == "/dev/null":
                raise PatchRefused("the patch creates a new file")
            if new == "/dev/null":
                raise PatchRefused("the patch deletes a file")
            old, new = diff_name(old, "a"), diff_name(new, "b")
            named(old, new)
            if old != new or (cur["path"] is not None and cur["path"] != old):
                raise PatchRefused(f"{shown(old)} is renamed: a lesson patch changes files in place")
            cur["path"] = old
            i += 2
            while i < len(rows) and rows[i].startswith("@@"):
                m = HUNK.fullmatch(rows[i].split(" @@")[0] + " @@") if " @@" in rows[i] else None
                if not m:
                    raise PatchRefused("a hunk header is malformed")
                old_start, old_count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                new_count = int(m.group(4) if m.group(4) is not None else 1)
                i += 1
                body, seen_old, seen_new = [], 0, 0
                while (seen_old < old_count or seen_new < new_count) and i < len(rows):
                    r = rows[i]
                    if r[:1] not in (" ", "+", "-"):
                        raise PatchRefused("a hunk has a line that is not context, an addition or a removal"
                                           + (" (the end of a file without a final newline is not supported)" if r.startswith("\\") else ""))
                    seen_old += r[0] in " -"
                    seen_new += r[0] in " +"
                    body.append((r[0], r[1:] + "\n"))
                    i += 1
                if (seen_old, seen_new) != (old_count, new_count) or len(cur["hunks"]) >= MAX_HUNKS:
                    raise PatchRefused("a hunk is shorter than its header says, or there are too many hunks")
                cur["hunks"].append((old_start, old_count, body))
            if not cur["hunks"]:
                raise PatchRefused(f"{shown(old)} has no changes")
        else:
            raise PatchRefused("this is not a unified diff")
        if len(out) > MAX_FILES:
            raise PatchRefused(f"the patch changes more than {MAX_FILES} files")
    return out


def apply_hunks(path: str, old: str, hunks: list) -> str:
    if not old.endswith("\n"):
        raise PatchRefused(f"{shown(path)} has no final newline: a lesson patch does not edit such a file")
    lines, out, pos = pieces(old), [], 0
    for start, count, body in hunks:
        first = start - 1 if count else start
        if first < pos or first > len(lines):
            raise PatchRefused(f"the patch does not apply cleanly to {shown(path)} as it is now")
        out += lines[pos:first]
        pos = first
        for kind, text in body:
            if kind in " -":
                if pos >= len(lines) or lines[pos] != text:
                    raise PatchRefused(f"the patch does not apply cleanly to {shown(path)} as it is now")
                pos += 1
            if kind in " +":
                out.append(text)
    return "".join(out + lines[pos:])


def check_patch(patch: object, root: Path = ROOT) -> dict[str, str]:
    """{path: new text} of a patch that is entirely in scope and applies cleanly to the tree at `root`; PatchRefused otherwise.
    Reads the tree, writes nothing."""
    files = parse(patch)
    seen: set[str] = set()
    result: dict[str, str] = {}
    for f in files:
        path = f["path"]
        if path in seen:
            raise PatchRefused(f"{shown(path)} appears twice in the patch")
        seen.add(path)
        old = read_tree_file(root, path)
        new = apply_hunks(path, old, f["hunks"])
        if new == old:
            raise PatchRefused(f"{shown(path)} would not change")
        if len(new) > MAX_FILE or not printable(new):
            raise PatchRefused(f"{shown(path)} would hold control or invisible characters or be larger than {MAX_FILE >> 10} KB")
        if path.startswith("plugin/") and front_matter(old) != front_matter(new):
            raise PatchRefused(f"{shown(path)}: the patch changes the front matter, which names a skill's tools and permissions")
        result[path] = new
    return result


# ---------------------------------------------------------------- propose

class ProposalError(ValueError):
    """No proposal was made; the message says why and names what to do by hand where there is a way."""


MANUAL = {"gate_check": "gate checks live in factory/gate.py and the gate's rules, which a lesson patch may not touch",
          "config": "configuration is config.toml, which a lesson patch may not touch"}
ID = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]{0,63})\.(\d{1,2})")
SCHEMA = {"type": "object",
          "properties": {"edits": {"type": "array", "maxItems": MAX_EDITS, "items": {
              "type": "object", "properties": {"old": {"type": "string", "maxLength": MAX_OLD}, "new": {"type": "string", "maxLength": MAX_NEW}},
              "required": ["old", "new"]}}},
          "required": ["edits"]}


def proposals_root(cfg: dict, root: Path = ROOT) -> Path:
    """`proposals_dir` (relative to the factory's own directory), which may not lie inside or contain what a patch changes."""
    path = (root / Path(str(cfg.get("proposals_dir", "proposals"))).expanduser()).resolve()
    for own in (root / "prompts", root / "plugin"):
        if safefs.covers(own.resolve(), path) or safefs.covers(path, own.resolve()):
            raise ProposalError(f"proposals_dir {shown(str(path))} may not lie inside or contain {own.name}/: proposals are written "
                                f"beside the factory's definition, never into it")
    return path


def target_path(lesson: dict) -> str:
    kind, name = lesson["target"]["kind"], lesson["target"]["name"]
    if kind in MANUAL:
        raise ProposalError(f"a {kind} lesson cannot be turned into a patch: {MANUAL[kind]}. Change it by hand and record the outcome "
                            f"with `factory lessons record`")
    return f"prompts/{name}.md" if kind == "prompt" else f"plugin/skills/{name}/SKILL.md"


def session(cfg: dict, llm, root: Path, lesson: dict, path: str, current: str) -> dict:
    """The one session that writes the replacements: private, no tools, no plugin, no rules, an empty directory, a home of
    its own and, sandboxed, no view of the factory's directories or of any run. Its output is data."""
    import dataclasses
    from . import sandbox
    from .nodes import unseen
    conf = retro.settings(cfg)
    if (cfg.get("sandbox") or {}).get("mode", "off") == "bwrap" and (reason := sandbox.available()):
        raise ProposalError(f"sandbox mode is 'bwrap' but bwrap is not usable: {line(reason)[:150]}; no session was started")
    probe = sandbox.policies(cfg, Path("propose"))[0]
    base = probe.home.parent if probe is not None and probe.home is not None else None
    if base is not None:
        base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="propose-", dir=base))
    policy = None
    try:
        if probe is not None:
            policy = dataclasses.replace(probe, home=Path(tempfile.mkdtemp(prefix="propose-home-", dir=base)))
            policy = unseen(types.SimpleNamespace(prompts=root / "prompts", plugin=root / "plugin", plugin_stack=None, cfg=cfg), policy, work)
        t = lesson["target"]
        text = Template((root / "prompts" / "propose.md").read_text()).safe_substitute(
            max_edits=MAX_EDITS, target=path,
            lesson=fenced(f"observation: {lesson['observation']}\nevidence: {lesson['evidence']}\ntarget: {t['kind']} {t['name']}\n"
                          f"a deterministic check could replace it: {lesson['check'] or 'no'}"),
            current=fenced(current))
        res = llm(text, model=cfg["models"].get("propose", cfg["models"]["default"]), schema=SCHEMA, tools=[], allowed=[], cwd=work,
                  timeout=conf["timeout_s"], budget=conf["budget_usd"], log_path=work / "000-propose.json",
                  effort=cfg["effort"].get("propose", cfg["effort"].get("default")),
                  isolation="bare" if cfg.get("session_isolation") == "bare" else "project", plugin_dir=None,
                  sandbox=policy, persist=False)
    finally:
        if policy is not None and policy.home is not None:
            shutil.rmtree(policy.home, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    if not getattr(res, "ok", False) or not isinstance(getattr(res, "structured", None), dict):
        raise ProposalError(f"the session did not produce a result ({line(getattr(res, 'error', ''))[:100] or 'no usable output'}); "
                            f"nothing was written")
    return res.structured


def apply_edits(text: str, out: dict) -> str:
    """`text` with the session's replacements made, each `old` occurring exactly once where it is applied. The session's other
    keys (a path, a patch) are ignored: it does not choose what is changed, only how."""
    edits = out.get("edits")
    if not isinstance(edits, list) or not edits or len(edits) > MAX_EDITS:
        raise ProposalError("the session proposed no change (or more than five replacements)")
    new = text
    for e in edits:
        if not isinstance(e, dict) or not isinstance(e.get("old"), str) or not isinstance(e.get("new"), str) \
                or not e["old"] or len(e["old"]) > MAX_OLD or len(e["new"]) > MAX_NEW:
            raise ProposalError("a replacement is not a bounded pair of `old` and `new` text")
        if new.count(e["old"]) != 1:
            raise ProposalError("a replacement's `old` text does not occur exactly once in the file")
        new = new.replace(e["old"], e["new"], 1)
    if new == text:
        raise ProposalError("the session proposed no change")
    if not new.endswith("\n"):
        raise ProposalError("the change would remove the file's final newline")
    return new


def copy_tree(src: Path, dst: Path) -> None:
    """A copy of a directory of the factory's definition: plain files and directories only (a link is refused)."""
    files = size = 0
    for here, dirs, names in os.walk(src, followlinks=False):
        for n in (*dirs, *names):
            if (Path(here) / n).is_symlink():
                raise ProposalError(f"{shown(str(Path(here).relative_to(src.parent) / n))} is a link: the copy for a variant holds plain files only")
        (dst / Path(here).relative_to(src)).mkdir(parents=True, exist_ok=True)
        for n in names:
            files += 1
            size += (Path(here) / n).stat().st_size
            if files > 2000 or size > 16 << 20:
                raise ProposalError("the directory to copy is larger than 2000 files or 16 MB")
            shutil.copy2(Path(here) / n, dst / Path(here).relative_to(src) / n)


def propose(cfg: dict, lesson_id: str, llm, root: Path = ROOT) -> dict:
    """Make the patch for lesson `lesson_id` and its patched copy, in `<proposals_dir>/<lesson_id>/`: `patch.diff`,
    `lesson.json`, and `prompts/` or `plugin/` (the factory's own directory with the patch applied, for a variant's
    `prompts_dir` or `plugin_dir`). `llm` is the session runner. Writes nothing else and nothing in `prompts/`, `plugin/` or the
    git index. Returns {dir, patch, lesson, variant}; ProposalError when nothing was made."""
    m = ID.fullmatch(lesson_id) if isinstance(lesson_id, str) else None
    if not m:
        raise ProposalError("a lesson id looks like <run name>.<number>, for example my-app.2")
    found = [x for x in retro.load_stored(cfg, m.group(1)) if x["id"] == lesson_id]
    if not found:
        raise ProposalError(f"no lesson {lesson_id} in the lessons file of run {m.group(1)} (or that file is not what the retro writes)")
    lesson = found[0]
    path = target_path(lesson)
    try:
        if problem := scope_problem(path):
            raise PatchRefused(problem)
        current = read_tree_file(root, path)
        top = proposals_root(cfg, root)
        dest = top / lesson_id
        if dest.exists() or dest.is_symlink():
            raise ProposalError(f"{shown(str(dest))} already exists: a proposal is not overwritten (remove it to propose again)")
        out = session(cfg, llm, root, lesson, path, current)
        new = apply_edits(current, out)
        patch = f"diff --git a/{path} b/{path}\n" + "".join(difflib.unified_diff(pieces(current), pieces(new), f"a/{path}", f"b/{path}"))
        if check_patch(patch, root) != {path: new}:
            raise PatchRefused("the patch does not change exactly the target")
    except PatchRefused as e:
        raise ProposalError(f"refused: {e}") from None
    if top.is_symlink():
        raise ProposalError("proposals_dir is a link")
    top.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{lesson_id}.", dir=top))
    tree = path.split("/")[0]
    try:
        copy_tree(root / tree, stage / tree)
        (stage / path).write_text(new)
        (stage / "patch.diff").write_text(patch)
        (stage / "lesson.json").write_text(json.dumps(lesson, indent=2) + "\n")
        os.chmod(stage, 0o755)
        os.rename(stage, dest)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"dir": str(dest), "patch": str(dest / "patch.diff"), "lesson": lesson,
            "variant": {("prompts_dir" if tree == "prompts" else "plugin_dir"): str(dest / tree)}}


# ---------------------------------------------------------------- the lessons log

LOG = ROOT / "docs" / "lessons-log.md"
DECISIONS = ("accepted", "rejected", "deferred")
MAX_LESSON, MAX_EVIDENCE, MAX_TARGET, MAX_BENCH, MAX_NOTE = 300, 400, 100, 500, 300
FIELDS = (("lesson", MAX_LESSON), ("evidence", MAX_EVIDENCE), ("target", MAX_TARGET), ("bench", MAX_BENCH), ("decision", 20),
          ("note", MAX_NOTE))
HEADING = re.compile(r"## (\d{4}-\d{2}-\d{2}) ([A-Za-z0-9][A-Za-z0-9._-]{0,63}\.\d{1,2})")


def render_entry(date: str, lesson: dict, bench: str, decision: str, note: str) -> str:
    """One log entry: a heading with the date and the lesson id, then one `- label: text` line per field, each text one
    printable line cut to its bound. Parsed back by `parse_log` before it is written."""
    t = lesson["target"]
    values = {"lesson": lesson["observation"], "evidence": lesson["evidence"], "target": f"{t['kind']} `{t['name']}`",
              "bench": bench or "none", "decision": decision, "note": note or "(none)"}
    return f"## {date} {lesson['id']}\n" + "".join(f"- {k}: {retro.clean(values[k], limit)}\n" for k, limit in FIELDS)


def parse_log(text: str) -> list[dict]:
    """The entries of a log (or of a stretch of one): text before the first `## ` line is a person's and is skipped; from then on
    every line must be part of an entry in exactly the shape `render_entry` writes, or ProposalError."""
    entries: list[dict] = []
    cur: dict | None = None
    want: list[str] = []
    for n, row in enumerate(text.split("\n"), 1):
        if row.startswith("## "):
            if want:
                raise ProposalError(f"log line {n}: an entry ends before its `{want[0]}` line")
            m = HEADING.fullmatch(row)
            if not m:
                raise ProposalError(f"log line {n}: a heading must be `## YYYY-MM-DD <lesson id>`")
            cur = {"date": m.group(1), "id": m.group(2)}
            entries.append(cur)
            want = [k for k, _ in FIELDS]
        elif cur is None or (not want and not row):
            continue
        elif not want and row:
            raise ProposalError(f"log line {n}: text between entries")
        else:
            label = want[0]
            limit = dict(FIELDS)[label]
            prefix = f"- {label}: "
            value = row[len(prefix):]
            if not row.startswith(prefix) or not value or len(value) > limit or not value.isprintable():
                raise ProposalError(f"log line {n}: expected `- {label}: <one printable line of at most {limit} characters>`")
            cur[label] = value
            want.pop(0)
    if want:
        raise ProposalError(f"the last entry ends before its `{want[0]}` line")
    for e in entries:
        if e["decision"] not in DECISIONS:
            raise ProposalError(f"{e['id']}: decision must be one of {', '.join(DECISIONS)}")
    return entries


def bench_result(cfg: dict, sweep: str, variant: str) -> tuple[str, bool, bool]:
    """(the sweep's own comparison of `variant` against `base` as one line, whether both have finished trials, whether the
    variant is lower with intervals that do not overlap). Taken from `bench report`'s own figures, never typed in."""
    from . import bench
    try:
        rep = benchreport.build(cfg, sweep)
    except (bench.BenchError, OSError) as e:
        raise ProposalError(f"no usable sweep: {line(e)[:150]}") from None
    if variant == "base" or variant not in rep["variants"] or "base" not in rep["variants"]:
        raise ProposalError(f"sweep {shown(sweep)} must hold `base` and the variant {shown(variant)}: it has {', '.join(map(shown, rep['variants']))}")

    def total(name: str) -> dict:
        gs = [g for g in rep["groups"] if g["variant"] == name]
        n, wins = sum(g["finished"] for g in gs), sum(g["successes"] for g in gs)
        return {"variant": name, "finished": n, "planned": sum(g["planned"] for g in gs), "successes": wins,
                "rate": wins / n if n else None, "ci": benchreport.wilson(wins, n)}
    a, b = total(variant), total("base")
    ready = bool(a["finished"] and b["finished"])
    worse = False
    if ready:
        (alo, ahi), (blo, bhi) = a["ci"], b["ci"]
        worse = a["rate"] < b["rate"] and not (alo <= bhi and blo <= ahi)
    _, verdict = benchreport.comparison(a, b)
    text = (f"sweep {sweep}, {variant} {benchreport._rate_text(a)} against base {benchreport._rate_text(b)} "
            f"(over {len(rep['ideas'])} idea(s); {a['finished']}/{a['planned']} and {b['finished']}/{b['planned']} trials finished); {verdict}")
    return text, ready, worse


def record(cfg: dict, lesson_id: str, decision: str, sweep: str | None = None, variant: str | None = None, note: str = "",
           log: Path = LOG, today: str | None = None) -> str:
    """Append one entry to the lessons log and return it. The lesson is read back through the retro's validator; the bench
    result comes from the sweep named; `accepted` needs a sweep in which both the variant and `base` have finished trials and
    the variant is not worse (lower with intervals that do not overlap). Applies nothing."""
    if decision not in DECISIONS:
        raise ProposalError(f"decision must be one of {', '.join(DECISIONS)}")
    m = ID.fullmatch(lesson_id) if isinstance(lesson_id, str) else None
    found = [x for x in retro.load_stored(cfg, m.group(1)) if x["id"] == lesson_id] if m else []
    if not found:
        raise ProposalError(f"no lesson {shown(str(lesson_id))} in the lessons files (or the file is not what the retro writes)")
    bench = ""
    if sweep is not None:
        if not variant:
            raise ProposalError("name the variant that was compared with base (--variant)")
        bench, ready, worse = bench_result(cfg, sweep, variant)
        if decision == "accepted" and not ready:
            raise ProposalError("accepting needs finished trials of both the variant and base in the sweep")
        if decision == "accepted" and worse:
            raise ProposalError("the sweep shows the variant is worse than base (lower, with intervals that do not overlap): record it as rejected or deferred")
    elif decision == "accepted":
        raise ProposalError("accepting needs a bench comparison: give --sweep and --variant (a patch is merged only after one)")
    entry = render_entry(today or time.strftime("%Y-%m-%d"), found[0], bench, decision, note)
    parse_log(entry)
    if log.is_symlink():
        raise ProposalError(f"{shown(str(log))} is a link: the log is not written through links")
    try:
        existing = log.read_bytes() if log.exists() else b""
        prefix = b"" if not existing else (b"\n" if existing.endswith(b"\n") else b"\n\n")
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "ab") as f:
            f.write(prefix + entry.encode())
    except OSError as e:
        raise ProposalError(f"cannot append to the log: {line(e)[:100]}") from None
    return entry
