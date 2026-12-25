"""Merge-ready PR/MR verification gate and template-aware PR description generator.

Runs purely via read-only git plumbing (including `git merge-tree --write-tree` for conflict checks
without touching the working tree or index)."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from . import safefs, treecheck
from .repo_conventions import AI_TERM

_FACTORY_PREFIXES = (".factory/", "issues/", "docs/PRD.md", "docs/FACTORY-REPORT.md", "docs/decisions.md")
_LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock", "gradle.lockfile"}
_WIP_RE = re.compile(r"^(?:wip:|fixup!|squash!|tmp:)", re.IGNORECASE)
_DCO_TRAILER_RE = re.compile(r"^signed-off-by:\s+.+<.+>\s*$", re.IGNORECASE | re.MULTILINE)
_AI = f"(?:{AI_TERM})"
# Plain statements that no AI was used. A question, a condition or a request to disclose is none.
_DENIAL_RE = re.compile("|".join((
    rf"\b(?:I|we)\b[^.]{{0,30}}?(?:\bnot|n['’]t|\bnever)\s+(?:\w+\s+)?us(?:e|ed|ing)\b[^.]{{0,40}}?{_AI}",
    rf"\bno\s+(?:\w+\s+){{0,2}}?{_AI}[^.]{{0,40}}?\b(?:used|involved|employed)\b",
    rf"{_AI}[^.]{{0,30}}?(?:\b(?:was|were|has been|have been)\s+(?:not|never)|\b(?:wasn|weren)['’]t)\s+(?:used|involved|employed)\b",
    rf"(?:\bnot|n['’]t|\bnever)\s+(?:been\s+)?(?:generated|written|created|produced|assisted|made)\s+(?:by|with|using)\s+(?:\w+\s+){{0,2}}?{_AI}",
    rf"\b(?:without|no|contains no)\s+(?:the\s+)?(?:(?:use|help)\s+of\s+|assistance\s+(?:of|from)\s+)?(?:any\s+)?{_AI}",
    rf"{_AI}[- ]free\b|\bnot\s+{_AI}[- ](?:generated|assisted|written)",
    r"\b(?:wrote|written)\b[^.]{0,60}?\b(?:myself|by hand|by a human|by me)\b|\bhuman[- ](?:written|authored)\b")), re.IGNORECASE)
_ASKS_RE = re.compile(r"\?|\by(?:es)?\s*/\s*no?\b|\b(?:if|whether|disclos\w*|describe|indicate|specify|which|please)\b", re.IGNORECASE)

_CLOSING = r"(?i:(?<![A-Za-z])(?:clos(?:e[sd]?|ing)|fix(?:e[sd]|ing)?|resolv(?:e[sd]?|ing)|implement(?:s|ed|ing)?)(?![A-Za-z0-9]))"   # `_` may be emphasis
_REF = r"(?:https?://[^\s)\]>`'\"]+?/(?:issues|pull|merge_requests|work_items)/\d+|(?:[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)?#\d+|\bGH-\d+)"
_CLOSES_RE = re.compile(rf"{_CLOSING}(?:[\s:*_~\[(]|\[[^\[\]\n]{{0,80}}\]\(|[<\0](?:[^<>\0\n]{{0,60}}>)?)*(?:(?i:issues?|bugs?)\s+)?{_REF}(?:\]?\s*(?:,|and\b|&)[\s\[]*{_REF})*")
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9])(?:@[A-Za-z0-9][A-Za-z0-9_-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*[A-Za-z0-9_])?)+")   # `@a@b` is one
# Only at the left margin: a fence inside a list item ends with the item, whatever comes after it.
_FENCE = (r"^(?P<tick>`{3,})[^`\n]*\n(?:.*?\n)?? {0,3}(?P=tick)`*[ \t]*$"
          r"|^(?P<tilde>~{3,})(?!~)[^\n]*\n(?:.*?\n)?? {0,3}(?P=tilde)~*[ \t]*$")
_SPAN = r"(?<!`)(?P<q>`+)(?!`)[^\n]+?(?<!`)(?P=q)(?!`)"
_FENCE_RE = re.compile(_FENCE, re.MULTILINE | re.DOTALL)
_SPAN_RE = re.compile(_SPAN)
# A comment, unless it stands in code: whichever begins first.
_COMMENT_RE = re.compile(rf"(?P<code>{_FENCE}|{_SPAN})|<!--(?:-?>|(?s:.*?)-->)", re.MULTILINE | re.DOTALL)
# A `<` that can begin HTML or an autolink: after one, a forge may read backticks and fences as no code at all.
_HTML_RE = re.compile(r"<(?=[A-Za-z/!?]|[^\s<>\0]*@[^\s<>]*>)")
# What a forge reads before a code span, so that a backtick in it opens none: a link's target, a reference's label, a bare URL.
_LINKS_RE = re.compile(rf"""(?P<keep>{_SPAN}|\]\([ \t]*(?:[^\s()`<>\\\0]|\([^\s()`\\\0]*\))*(?:[ \t]+(?:"[^"`\n\\]*"|'[^'`\n\\]*'))?[ \t]*\))"""
                       r"""|(?P<target>\]\()|(?P<label>\](?=\[(?:\\.|[^\]\\])*`))|(?P<url>(?:(?i:www\.)|[A-Za-z][A-Za-z0-9+.-]{0,30}://)(?:[^ \t\n\f\v`]|`@[\w./@-]+`)*)(?=`)""")
_TABLE_RE = re.compile(r"^(?=.*-)(?=.*[|:])[ \t>|:-]+$", re.MULTILINE)   # a table's delimiter row: its cells are cut at `|` before code is read
_PEOPLE = r"(?:signed-off|debugged|diagnosed|fixed|found|proposed|inspired|reviewed|acked|tested|reported|suggested|helped|approved|requested|merged|assisted|generated|co-authored|co-developed|(?:reported|reviewed)-and-tested)-by"
_TRAILER_LINE_RE = re.compile(rf"^[ \t>*-]*(?:(?:{_PEOPLE}|change-id)[ \t]*:.*|(?:[a-z][a-z-]*-by|cc)[ \t]*:.*@.*)(?:\n|$)", re.IGNORECASE | re.MULTILINE)
_ENTITIES = ((re.compile(r"&(?:#0*35|#x0*23|num);", re.IGNORECASE), "#"), (re.compile(r"&(?:#0*64|#x0*40|commat);", re.IGNORECASE), "@"),
             (re.compile(r"&(?:#0*160|#x0*a0|nbsp);", re.IGNORECASE), " "))
_QUICK_RE = re.compile(r"^([ \t]*)/(?=[a-z_]+\b(?!/))", re.MULTILINE | re.IGNORECASE)   # a line `/close` is a command to GitLab


def _spelled(ref: str) -> str:
    """A reference in words that no forge reads as one."""
    return re.sub(r"/(\d+)$", r" \1", ref.replace("#", " no. " if ref[0] != "#" else "no. ").replace("GH-", "GH "))


def _unclosed(text: str) -> str:
    """`text` with the reference after a closing word spelled out: safe wherever it stands, code or not."""
    return _CLOSES_RE.sub(lambda m: re.sub(_REF, lambda r: _spelled(r[0]), m[0]), text)


def _between(rx: re.Pattern, text: str, code, prose) -> str:
    """`text` with `code` applied to what `rx` matches and `prose` to what lies between. Two backticks are never brought together: a run of another
    length pairs with another one."""
    pieces, at = [], 0
    for m in rx.finditer(text):
        pieces += [prose(text[at:m.start()]), code(m[0])]
        at = m.end()
    out = ""
    for piece in (*pieces, prose(text[at:])):
        out += " " + piece if out.endswith("`") and piece.startswith("`") else piece
    return out


def _uncommented(text: str) -> str:
    """Markdown without its HTML comments, which are kept in code."""
    return _COMMENT_RE.sub(lambda m: m["code"] or "", re.sub(r"\r\n?", "\n", text.replace("\0", "")))


def inert(text: str, *, commit: bool = False) -> str:
    """Others' words on a forge: no closing word closes anything, no `@name` notifies anybody, no trailer credits anybody. What would act is put
    in backticks, which shows in the text; a mention in code is left as it is, and a closing word's reference in code is spelled out, so that nothing closes
    even where a forge reads the Markdown otherwise. Markdown loses its HTML: comments are left out and every other `<` that could begin some shows as
    text. `commit`: a commit message is not Markdown, so references are spelled out everywhere in it and its `<` stay."""
    if not commit:
        text = _uncommented(text)
    text = _TRAILER_LINE_RE.sub("", text)
    for rx, char in _ENTITIES:
        text = rx.sub(char, text)
    if commit:
        text = _unclosed(text)
    else:
        text = _HTML_RE.sub("\0", text)   # until it is known what is code
    table = not commit and bool(_TABLE_RE.search(text))

    def mentions(prose: str) -> str:
        return _MENTION_RE.sub(lambda m: f"`{m[0]}`", prose)

    def words(prose: str) -> str:
        prose = re.sub("~{3,}", "~~", prose.replace("`", "'"))   # a backtick or a fence without its pair would pair with what comes after it
        prose = _CLOSES_RE.sub(lambda m: re.sub(_REF, lambda r: f"`{r[0]}`", m[0].replace("](", "] (")), prose)
        prose = _between(_SPAN_RE, prose, str, mentions)
        if not commit:   # `fixes&#32;#9` and `@&#98;ob` are read after this
            prose = re.sub(r"&(?=#|(?!(?:amp|lt|gt|quot);)[A-Za-z][A-Za-z0-9]*;)", "&amp;", prose)
        return prose.replace("\0", "&lt;")

    def code(text: str) -> str:
        return _unclosed(text).replace("\0", "< ")   # `< x` is HTML to nobody, so it is safe also where a forge reads no code here

    def span(text: str) -> str:
        bare = text.replace("\\\\", "").replace("\\|", "")   # a `|` that no backslash keeps in its cell
        return words(text) if table and "|" in bare else code(text)

    def link(m: re.Match) -> str:
        return m["keep"] or ("] (" if m["target"] else "] " if m["label"] else m["url"] + " ")

    def block(prose: str) -> str:
        prose = re.sub(r"\\+([@#:\0\n])", r"\1", prose.replace("\\`", "'"))   # a backslash would take the backtick that is put before the name
        if not commit:
            prose = _LINKS_RE.sub(link, prose)
        prose = _between(_SPAN_RE, prose, span, words)
        return prose if commit else _QUICK_RE.sub(r"\1\\/", prose)
    return _between(_FENCE_RE, text, code, block)


@dataclass(frozen=True)
class ReadinessReport:
    ok: bool
    files_changed: tuple[str, ...] = ()
    insertions: int = 0
    deletions: int = 0
    commits: int = 0
    merge_clean: bool = True
    problems: tuple[str, ...] = ()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, errors="backslashreplace", check=False)


def signoff_line(repo: Path) -> str:
    """Return `Signed-off-by: Name <email>` from `repo`'s git config, or `""` if unavailable."""
    name = _git(repo, "config", "user.name").stdout.strip()
    email = _git(repo, "config", "user.email").stdout.strip()
    return f"Signed-off-by: {name} <{email}>" if (name and email) else ""


def apply_dco_signoff(repo: Path, base_ref: str, branch_ref: str, signoff: str | None = None) -> bool:
    """Ensure every commit in `base_ref..branch_ref` carries a `Signed-off-by:` trailer.
    Rewrites commits via plumbing (`git commit-tree` + `git update-ref`) without touching the worktree or index.
    Returns True if all commits are signed off (either already or after rewrite), False otherwise."""
    repo = Path(repo)
    line = (signoff or signoff_line(repo)).strip()
    if not line or not _DCO_TRAILER_RE.match(line):
        return False
    log = _git(repo, "log", "--first-parent", "--reverse", "--format=%H%x1f%T%x1f%aI%x1f%B%x1e", f"{base_ref}..{branch_ref}")
    if log.returncode != 0:
        return False
    records = [r for r in log.stdout.split("\x1e") if r.strip()]
    if not records:
        return False
    parent = _git(repo, "rev-parse", base_ref).stdout.strip()
    if not parent:
        return False
    changed = False
    for rec in records:
        parts = rec.lstrip("\n").split("\x1f", 3)
        if len(parts) < 4:
            return False
        sha, tree, date, msg = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].rstrip("\n")
        if _DCO_TRAILER_RE.search(msg):
            if not changed:
                parent = sha
                continue
            new_msg = msg
        else:
            changed = True
            new_msg = f"{msg}\n\n{line}" if msg else line
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        r = subprocess.run(
            ["git", "commit-tree", tree, "-p", parent],
            input=new_msg + "\n", cwd=repo, capture_output=True, text=True, check=False, env=env,
        )
        if r.returncode != 0:
            return False
        parent = r.stdout.strip()
    if changed:
        full_ref = branch_ref if branch_ref.startswith("refs/") else f"refs/heads/{branch_ref}"
        upd = _git(repo, "update-ref", full_ref, parent)
        if upd.returncode != 0:
            return False
    return True


def rewrite_messages(repo: Path, base_ref: str, branch_ref: str, new_message: Callable[[str, str], str]) -> str:
    """Give the commits of `base_ref..branch_ref` the messages `new_message(sha, message)` returns: the same trees, authors, committers and dates, by
    plumbing alone. The new tip, or "" when nothing changes, the commits are not one line (a merge), or a step fails: then the branch is as it was.
    The ref moves only from the tip that was read (compare and swap)."""
    def run(*args: str, stdin: str | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=repo, input=stdin, env=env, capture_output=True, text=True, errors="surrogateescape", check=False)
    full_ref = branch_ref if branch_ref.startswith("refs/") else f"refs/heads/{branch_ref}"
    log = run("log", "--topo-order", "--reverse", "-z", "--date=raw", "--format=%H%x00%P%x00%T%x00%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd%x00%B",
              f"{base_ref}..{full_ref}")
    fields = log.stdout.split("\0")
    if log.returncode != 0 or len(fields) < 10:
        return ""
    was, parent = "", ""
    for at in range(0, len(fields) - 9, 10):
        sha, parents, tree, an, ae, ad, cn, ce, cd, msg = fields[at:at + 10]
        if len(parents.split()) != 1 or (was and parents != was):
            return ""
        new = new_message(sha, msg.rstrip("\n"))
        if parent in ("", was) and new == msg.rstrip("\n"):
            parent = sha   # nothing below it changed
        else:
            env = {**os.environ, "GIT_AUTHOR_NAME": an, "GIT_AUTHOR_EMAIL": ae, "GIT_AUTHOR_DATE": ad,
                   "GIT_COMMITTER_NAME": cn, "GIT_COMMITTER_EMAIL": ce, "GIT_COMMITTER_DATE": cd}
            r = run("commit-tree", "--no-gpg-sign", tree, "-p", parent or parents, "-F", "-", stdin=new + "\n", env=env)
            if r.returncode != 0:
                return ""
            parent = r.stdout.strip()
        was = sha
    if parent == was or run("update-ref", full_ref, parent, was).returncode != 0:
        return ""
    return parent


def check_merge_readiness(
    repo: Path,
    base_ref: str,
    branch_ref: str,
    *,
    require_dco: bool = False,
    onto: str | None = None,
    max_files: int = 100,
    max_lines: int = 5000,
) -> ReadinessReport:
    """Verify that `branch_ref` relative to `base_ref` is clean, minimal, conflict-free, and ready for a PR/MR. `onto`: the commit it will be
    merged into (the base branch as it is now; `base_ref`, which the branch was made from, can never conflict with it)."""
    repo = Path(repo)
    problems: list[str] = []

    # 1. Diff numstat & leaked-path check
    stat = _git(repo, "diff", "--numstat", "-z", f"{base_ref}..{branch_ref}")   # -z: a name is as it is, never quoted
    if stat.returncode != 0:
        return ReadinessReport(ok=False, problems=(f"git diff failed: {stat.stderr.strip()}",))

    files: list[str] = []
    ins, dels, locked = 0, 0, 0   # `locked`: lines of lockfiles, which a tool writes and no reviewer reads
    fields = iter(stat.stdout.split("\0"))
    for row in fields:
        parts = row.split("\t", 2)
        if len(parts) < 3:
            continue
        a, d, path = parts
        names = [path] if path else [next(fields), next(fields)]   # a rename: the old name and the new one follow
        path = names[-1]
        files.append(path)
        if a.isdigit():
            ins += int(a)
        if d.isdigit():
            dels += int(d)
        if path.rsplit("/", 1)[-1] in _LOCKFILES and a.isdigit() and d.isdigit():
            locked += int(a) + int(d)
        problems += [f"leaked factory/protected path in diff: {safefs.text(n)}" for n in names
                     if n.startswith(_FACTORY_PREFIXES) or any(treecheck.protected_name(seg, False) for seg in n.split("/"))]

    if not files:
        problems.append("branch has zero changed files relative to base")
    if len(files) > max_files:
        problems.append(f"diff touches {len(files)} files (limit {max_files})")
    if ins + dels - locked > max_lines:
        problems.append(f"diff changes {ins + dels - locked} lines (limit {max_lines})")

    # 2. Commit hygiene check
    log = _git(repo, "log", "--no-merges", "--format=%H%x1f%s%x1f%b%x1e", f"{base_ref}..{branch_ref}")
    records = [r.strip() for r in log.stdout.split("\x1e") if r.strip()] if log.returncode == 0 else []
    if not records:
        problems.append("no commits found between base and branch")
    for rec in records:
        parts = rec.split("\x1f")
        sha = parts[0][:8] if parts else "?"
        subj = parts[1].strip() if len(parts) > 1 else ""
        body = parts[2] if len(parts) > 2 else ""
        if not subj:
            problems.append(f"commit {sha} has an empty subject")
        elif _WIP_RE.match(subj):
            problems.append(f"commit {sha} has WIP/fixup subject: {subj!r}")
        if require_dco and not _DCO_TRAILER_RE.search(body):
            problems.append(f"commit {sha} is missing required Signed-off-by (DCO)")

    # 3. Conflict-free mergeability check via `git merge-tree --write-tree` (in-memory, Git >= 2.38, never touches worktree)
    mt = _git(repo, "merge-tree", "--write-tree", onto or base_ref, branch_ref)
    if mt.returncode != 0 and "unknown option" in (mt.stderr or "").lower():
        merge_clean = True   # Git < 2.38: skip in-memory merge-tree check rather than false-failing
    else:
        merge_clean = mt.returncode == 0
        if not merge_clean:
            detail = (mt.stdout or mt.stderr or "").strip().splitlines()[:5]
            problems.append("branch has merge conflicts against base: " + "; ".join(detail))

    return ReadinessReport(
        ok=not problems,
        files_changed=tuple(files),
        insertions=ins,
        deletions=dels,
        commits=len(records),
        merge_clean=merge_clean,
        problems=tuple(problems),
    )


def _without_ai_denials(template: str) -> tuple[str, bool]:
    """The template without the items by which its author would state that no AI was used, and whether any was left out. An item is a line and the
    lines that go on with it."""
    items: list[list[str]] = []
    for line in template.splitlines():
        if items and line.strip() and items[-1][-1].strip() and not re.match(r"\s*(?:[-*+>#|<]|\d+[.)])", line) and not items[-1][-1].lstrip().startswith("#"):
            items[-1].append(line)
        else:
            items.append([line])
    kept = [item for item in items if not any(_DENIAL_RE.search(s) and not _ASKS_RE.search(s) for s in re.split(r"(?<=[.!?])\s+", " ".join(item)))]
    return "\n".join(line for item in kept for line in item), len(kept) < len(items)


def render_pr_body(
    *,
    summary: str,
    issue_ref: str = "",
    test_evidence: str = "",
    files_changed: Iterable[str] = (),
    template: str = "",
    notes: str = "",
) -> str:
    """Render a clean, reviewer-ready PR/MR description (with linked issue, test evidence, and diff summary)."""
    lines: list[str] = ["## Summary", inert(summary.strip()) or "(autonomous change)"]
    checked = "the automated checks listed under Verification" if test_evidence else "no automated check is recorded"
    lines.extend(["", f"_This change was prepared with an AI coding tool. What was checked: {checked}._"])
    if issue_ref:
        ref = issue_ref.strip()
        if ref.isdigit():
            ref = f"#{ref}"
        lines.extend(["", f"Closes {ref}"])
    if test_evidence:
        lines.extend(["", "## Verification", "", inert(test_evidence.strip()[:2500])])
    files = list(files_changed)
    if files:
        shown = files[:25]
        names = (" ".join(safefs.text(f).split()).replace("`", "'") for f in shown)   # a name from git may hold anything
        lines.extend(["", f"## Changed Files ({len(files)})", *(f"- {inert(f'`{n}`')}" for n in names)])
        if len(files) > len(shown):
            lines.append(f"- ... and {len(files) - len(shown)} more")
    if notes:
        lines.extend(["", "## Notes", inert(notes.strip()[:1000])])
    if template := _uncommented(template).strip():   # first: half a comment would show, and one inside a denial would hide it
        kept, left_out = _without_ai_denials(template)
        kept = re.sub(r"^(\s*[-*+]\s*)\[[xX]\]", r"\1[ ]", kept[:1500], flags=re.MULTILINE)
        safe_tmpl = re.sub(r"</\s*details\s*>", "&lt;/details&gt;", kept, flags=re.IGNORECASE)
        safe_tmpl = inert(safe_tmpl)
        said = "This is the project's template, not filled in: nobody has answered it."
        if left_out:
            said += " Some of its lines, about AI not having been used, were left out."
        lines.extend(["", "<details><summary>The project's pull request template (not filled in)</summary>", "", said, "", safe_tmpl, "", "</details>"])
    return "\n".join(lines) + "\n"
