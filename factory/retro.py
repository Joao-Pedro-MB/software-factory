"""The retro: after a run ends, one private, read-only session reads a sanitised summary of it and proposes a few candidate
lessons for the operator. Off by default (`[retro] enabled`), with its own budget cap.

This is the first place where a session's output is meant to influence the factory itself, even if only through a person,
so both directions are narrow.

What goes in. The summary is built here, from the run's own record: the event log, the session metrics in the state, the
review documents and the notes on blocked issues. It never reads the holdout store, and of the hidden scenarios it holds
ids and pass or fail only: the titles the state keeps are cut out of every text, wherever an agent copied them. Every
piece of agent-written text (a failure reason, a finding title, a review, an issue note) is bounded, stripped of control
characters and put in a fence its own backticks cannot close, and the prompt says that a fence is data. The whole summary
is bounded as well. The session has no tools at all (it can read nothing and write nothing), no plugin and no factory
rules, runs in an empty directory with a private home that is deleted afterwards and, sandboxed, cannot see the factory's
prompts, plugin, MCP or builds directories, any other run (the sandbox state directory is masked), the holdout store or
the bench directory.

What comes out. The result is validated against a schema and again by hand: at most five lessons, every field bounded and
stripped of control characters, `target` one of a prompt, a skill, a gate check or a config value, the first three named
from what exists (a prompt file, a plugin skill, an unprotected configuration key). They are written to
`<state_dir>/lessons/<slug>.json` (the form `factory lessons propose` reads) and `<slug>.md` (for a person), outside the
build, outside the repository and, with the sandbox on, where no sandboxed process can read or write them. Nothing in the
factory reads that directory when it runs: not a prompt, not a plugin, not the configuration. A person decides.

A retro never changes a run. It runs after the verdict and the notification, it only adds its own cost and session record
to the state (capped by the run's total budget, G6), and every way it can fail (an exception, a timeout, an outage, garbage
output, no budget left) is caught here and recorded as one `retro` event. A bench trial never runs one."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import gates, safefs, stats, variants
from .graph import END, FAILED, NodeError
from .nodes import ROOT, call, fenced, line, slugify

DEFAULT_BUDGET_USD = 0.5
DEFAULT_TIMEOUT_S = 300
MAX_LESSONS = 5
MAX_OBSERVATION, MAX_EVIDENCE, MAX_CHECK, MAX_NAME = 300, 400, 200, 60
TARGETS = ("prompt", "skill", "gate_check", "config")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,29}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}")
SETTINGS = {"enabled": bool, "budget_usd": (int, float), "timeout_s": int}

# the summary and its parts, in characters
MAX_SUMMARY = 20000
MAX_HEADER, MAX_EVENTS, MAX_SESSIONS, MAX_DOCS, MAX_NOTES = 2500, 5500, 1500, 6000, 4000
MAX_EVENT_LINES, MAX_EVENT_LINE = 60, 240
MAX_REVIEW_DOCS, MAX_REVIEW_DOC = 2, 2800
MAX_NOTE_ISSUES, MAX_NOTE = 8, 500
MAX_VOCABULARY = 80

SCHEMA = {
    "type": "object",
    "properties": {"lessons": {"type": "array", "maxItems": MAX_LESSONS, "items": {
        "type": "object",
        "properties": {"observation": {"type": "string", "maxLength": MAX_OBSERVATION},
                       "evidence": {"type": "string", "maxLength": MAX_EVIDENCE},
                       "target_kind": {"type": "string", "enum": list(TARGETS)},
                       "target_name": {"type": "string", "maxLength": MAX_NAME},
                       "deterministic": {"type": "boolean"},
                       "check": {"type": "string", "maxLength": MAX_CHECK}},
        "required": ["observation", "evidence", "target_kind", "target_name", "deterministic"]}}},
    "required": ["lessons"],
}


def check_config(table: object) -> str | None:
    """A problem with a `[retro]` table, or None."""
    if not isinstance(table, dict):
        return "[retro] must be a table"
    for key, value in table.items():
        kinds = SETTINGS.get(key)
        if kinds is None:
            return f"[retro] {line(key)[:40]!r}: not a setting (have: {', '.join(SETTINGS)})"
        if isinstance(value, bool) != (kinds is bool) or not isinstance(value, kinds):
            return f"[retro] {key}: wrong kind of value"
        if kinds is not bool and not 0 < value <= 1000:
            return f"[retro] {key}: must be above 0 and at most 1000"
    return None


def settings(cfg: dict) -> dict:
    """The effective `[retro]` settings. They come from the configuration only, never from the run state or a session."""
    table = cfg.get("retro")
    table = table if isinstance(table, dict) and check_config(table) is None else {}
    return {"enabled": table.get("enabled", False) is True,
            "budget_usd": float(table.get("budget_usd", DEFAULT_BUDGET_USD)),
            "timeout_s": int(table.get("timeout_s", DEFAULT_TIMEOUT_S))}


def lessons_dir(cfg: dict) -> Path:
    sb = cfg.get("sandbox") if isinstance(cfg.get("sandbox"), dict) else {}
    return Path(sb.get("state_dir") or stats.DEFAULT_STATE_DIR).expanduser() / "lessons"


# ---------------------------------------------------------------- what goes in

def clean(value: object, limit: int) -> str:
    """Text as one printable line: control characters (and line breaks) become spaces, whitespace is collapsed."""
    text = "".join(c if c.isprintable() else " " for c in safefs.text(value if isinstance(value, (str, int, float)) else ""))
    return " ".join(text.split())[:limit]


def block(value: object, limit: int) -> str:
    """Text with its line breaks, printable characters only, cut to `limit`."""
    text = "".join(c if c == "\n" or c.isprintable() else " " for c in safefs.text(value if isinstance(value, str) else ""))
    return "\n".join(l.rstrip() for l in text.replace("\r", "\n").split("\n"))[:limit].strip()


def hidden_titles(state: dict) -> list[re.Pattern]:
    """Patterns for the titles of hidden scenarios that the state holds (every one the reviewer was shown, and the failing
    ones). Only ever used to cut them out of other text. A pattern matches the title whatever its case, spacing or
    punctuation, so `Foo bar` also matches `foo-bar` (an issue's file name is made from a finding's title), and the form
    cut to the length of a file name matches too."""
    holdout = state.get("holdout")
    holdout = holdout if isinstance(holdout, dict) else {}
    failing = holdout.get("failing") if isinstance(holdout.get("failing"), list) else []
    shown = holdout.get("titles") if isinstance(holdout.get("titles"), list) else []
    titles = [x.get("title") for x in failing[:200] if isinstance(x, dict)] + shown[:200]
    found = {}
    for t in titles:
        if not isinstance(t, str):
            continue
        for form in (t, slugify(t)):
            words = re.findall(r"[^\W_]+", form)
            if len(" ".join(words)) >= 3:
                found[" ".join(words).lower()] = re.compile(r"[\W_]+".join(map(re.escape, words)), re.IGNORECASE)
    return [found[k] for k in sorted(found, key=len, reverse=True)]


def data(text: str, titles: list[re.Pattern], limit: int) -> str:
    """Agent-written text as a fenced block, with scenario titles cut out. Empty text is `(none)`."""
    for pattern in titles:
        text = pattern.sub("<scenario>", text)
    text = block(text, limit)
    return fenced(text) if text else "(none)"


def issue_number(name: object) -> str:
    """An issue file's number alone: its name is made from a title an agent wrote, so it is not shown."""
    m = re.match(r"\d{1,4}", str(name))
    return m.group(0) if m else "(unnumbered)"


def event_lines(events: list[dict] | None, titles: list[re.Pattern]) -> str:
    if not events:
        return "(no event log)"
    kinds: dict[str, int] = {}
    for e in events:
        kinds[clean(e.get("kind"), 20)] = kinds.get(clean(e.get("kind"), 20), 0) + 1
    shown = []
    for e in events:
        kind = e.get("kind")
        if kind == "node_end" and e.get("ok") is not False:
            continue
        if kind in ("node_start", "commit", "notify", "holdout_run", "retro"):
            continue
        fields = " ".join(f"{clean(k, 20)}={issue_number(v) if k == 'issue' else clean(json.dumps(v) if isinstance(v, (list, dict)) else v, 100)}"
                          for k, v in e.items() if k not in ("t", "kind"))
        shown.append(clean(f"{kind} {fields}", MAX_EVENT_LINE))
    head = ", ".join(f"{k}: {n}" for k, n in sorted(kinds.items())[:20])
    body = "\n".join(shown[:MAX_EVENT_LINES]) + (f"\n... {len(shown) - MAX_EVENT_LINES} more" if len(shown) > MAX_EVENT_LINES else "")
    return f"event counts: {head}\n" + data(body, titles, MAX_EVENTS)


def session_lines(state: dict) -> str:
    """Per node: sessions, failed sessions, cost and denied calls. Numbers the orchestrator recorded."""
    per: dict[str, list[float]] = {}
    for rec in (state.get("sessions") or [])[:2000] if isinstance(state.get("sessions"), list) else []:
        if isinstance(rec, dict):
            row = per.setdefault(clean(rec.get("node"), 30), [0, 0, 0.0, 0])
            row[0] += 1
            row[1] += 0 if rec.get("ok") else 1
            row[2] += stats.num(rec.get("cost_usd"))
            row[3] += int(stats.num(rec.get("denials")))
    return "\n".join(f"{n}: {int(r[0])} sessions, {int(r[1])} failed, ${r[2]:.2f}, {int(r[3])} denied calls"
                     for n, r in sorted(per.items())[:30]) or "(no session records)"


def review_docs(ctx, titles: list[re.Pattern]) -> str:
    try:
        names = sorted((n for n, mode in safefs.listdir(ctx.ws, "docs") if re.fullmatch(r"review-\d{1,3}\.md", n)),
                       key=lambda n: int(re.findall(r"\d+", n)[0]))
    except (OSError, ValueError):
        names = []
    out = []
    for n in names[-MAX_REVIEW_DOCS:]:
        try:
            text = safefs.read(ctx.ws, f"docs/{n}", MAX_REVIEW_DOC, clip=True).decode("utf-8", "replace")
        except (OSError, ValueError):
            continue
        out.append(f"docs/{n}:\n" + data(text, titles, MAX_REVIEW_DOC))
    return "\n\n".join(out) or "(no review documents)"


def blocked_notes(ctx, titles: list[re.Pattern]) -> str:
    out = []
    try:
        names = sorted(n for n, mode in safefs.listdir(ctx.ws, "issues") if re.fullmatch(r"[\w.-]{1,80}\.md", n))
    except (OSError, ValueError):
        names = []
    for n in names:
        if len(out) >= MAX_NOTE_ISSUES:
            break
        try:
            text = safefs.read(ctx.ws, f"issues/{n}", 20000, clip=True).decode("utf-8", "replace")
        except (OSError, ValueError):
            continue
        if not re.search(r"^status:\s*blocked\s*$", text, re.MULTILINE):
            continue
        note = text.split("## Factory note", 1)[1] if "## Factory note" in text else "(no note)"
        out.append(f"issue {issue_number(n)}:\n" + data(note, titles, MAX_NOTE))
    return "\n\n".join(out) or "(no blocked issues)"


def header(state: dict, titles: list[re.Pattern]) -> str:
    node = state.get("node")
    result = "failed" if node == FAILED else str(state.get("outcome") or "complete")
    ho = state.get("holdout") if isinstance(state.get("holdout"), dict) else {}
    failing = [clean(x.get("id"), 30) if ID.fullmatch(clean(x.get("id"), 30)) else "(odd id)" for x in (ho.get("failing") or [])[:40] if isinstance(x, dict)] if isinstance(ho.get("failing"), list) else []
    lines = [f"result: {clean(result, 20)}",
             f"cost: ${stats.num(state.get('cost_usd')):.2f}; steps: {int(stats.num(state.get('steps')))}; "
             f"review rounds: {int(stats.num(state.get('review_rounds')))}",
             f"hidden scenarios (ids and pass/fail only): {int(stats.num(ho.get('passed')))} of {int(stats.num(ho.get('total')))} "
             f"pass; failing: {', '.join(failing) or 'none'}"]
    if node == FAILED:
        lines.append("failure:\n" + data(str(state.get("failure") or ""), titles, 500))
    reasons = state.get("partial_reasons")
    if isinstance(reasons, list) and reasons:
        lines.append("why it is partial:\n" + data("\n".join(clean(r, 200) for r in reasons[:10]), titles, 1000))
    return "\n".join(lines)[:MAX_HEADER]


def summary(ctx, state: dict) -> str:
    """The sanitised summary a retro session is given (see the module notes). Bounded as a whole."""
    titles = hidden_titles(state)
    events = stats.read_events(ctx.run_dir, "events.jsonl") if ctx.run_dir.is_dir() else None
    parts = [("THE RUN", header(state, titles)), ("SESSIONS", session_lines(state)[:MAX_SESSIONS]),
             ("EVENTS (what the orchestrator did)", event_lines(events, titles)),
             ("REVIEW DOCUMENTS", review_docs(ctx, titles)[:MAX_DOCS]),
             ("BLOCKED ISSUES (the factory's notes)", blocked_notes(ctx, titles)[:MAX_NOTES])]
    return "\n\n".join(f"### {name}\n{text}" for name, text in parts)[:MAX_SUMMARY]


def vocabulary(ctx) -> dict[str, list[str]]:
    """The names a lesson may target, from what exists: prompt files, plugin skills, unprotected configuration keys."""
    def names(directory: Path | None, files: bool) -> list[str]:
        try:
            return sorted(p.stem if files else p.name for p in Path(directory).iterdir()
                          if (p.is_file() and p.suffix == ".md" if files else p.is_dir()) and NAME.fullmatch(p.stem if files else p.name))
        except (OSError, TypeError):
            return []
    plugin = ctx.plugin or ROOT / "plugin"
    config = sorted(k for k, v in ctx.cfg.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
                    and k not in variants.PROTECTED and NAME.fullmatch(k))
    config += [k for k, v in ctx.cfg.items() if isinstance(v, bool) and k not in variants.PROTECTED and NAME.fullmatch(k)]
    return {"prompt": [n for n in names(ctx.prompts, True) if n != "retro"][:MAX_VOCABULARY], "skill": names(plugin / "skills", False)[:MAX_VOCABULARY],
            "config": sorted(config)[:MAX_VOCABULARY]}


# ---------------------------------------------------------------- what comes out

def validate(out: object, vocab: dict[str, list[str]], slug: str = "run") -> list[dict]:
    """The lessons of a retro result that are well formed, at most five, every field bounded and printable."""
    raw = out.get("lessons") if isinstance(out, dict) else None
    kept: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(kept) >= MAX_LESSONS:
            continue
        kind, name = item.get("target_kind"), clean(item.get("target_name"), MAX_NAME)
        observation, evidence = clean(item.get("observation"), MAX_OBSERVATION), clean(item.get("evidence"), MAX_EVIDENCE)
        if kind not in TARGETS or not observation or not evidence or not NAME.fullmatch(name):
            continue
        if kind != "gate_check" and name not in vocab.get(kind, []):
            continue
        if not isinstance(item.get("deterministic"), bool) or any(k["observation"] == observation for k in kept):
            continue
        check = clean(item.get("check"), MAX_CHECK) if item["deterministic"] else ""
        det = bool(check)   # "a check could replace it" says which one: with none given, the answer is no
        kept.append({"id": f"{slug}.{len(kept) + 1}", "observation": observation, "evidence": evidence, "target": {"kind": kind, "name": name},
                     "deterministic": det, "check": check})
    return kept


def load_stored(cfg: dict, slug: str) -> list[dict]:
    """The lessons stored for run `slug`, read back. A lessons file is data a session's output produced and it sits on disk
    where it could have been edited, so nothing in it is trusted: the file is read without following a link, must be
    version 1 for this slug, and a lesson is kept only when it has exactly the form `validate` writes (an id `<slug>.<n>`
    in order, every text already one bounded printable line, a known kind, a plain name, a boolean). Anything else is
    dropped, and a file that cannot be read gives no lessons."""
    if not isinstance(slug, str) or not gates.NOTIFY_SLUG.match(slug):
        return []
    where = lessons_dir(cfg)
    try:
        doc = json.loads(safefs.read(where.parent, f"{where.name}/{slug}.json", 64 * 1024).decode("utf-8"))
    except (OSError, ValueError):
        return []
    raw = doc.get("lessons") if isinstance(doc, dict) and doc.get("version") == 1 and doc.get("slug") == slug else None
    kept: list[dict] = []
    for item in raw[:MAX_LESSONS] if isinstance(raw, list) else []:
        target = item.get("target") if isinstance(item, dict) else None
        if not isinstance(target, dict) or item.get("id") != f"{slug}.{len(kept) + 1}":
            break   # ids run in order: a gap or a stranger ends the list
        texts = {k: item.get(k) for k in ("observation", "evidence")}
        name, det, check = target.get("name"), item.get("deterministic"), item.get("check")
        if (target.get("kind") not in TARGETS or not isinstance(name, str) or not NAME.fullmatch(name)
                or not isinstance(det, bool) or not isinstance(check, str)
                or any(not isinstance(v, str) or not v or v != clean(v, limit) for (k, v), limit in zip(texts.items(), (MAX_OBSERVATION, MAX_EVIDENCE), strict=True))
                or check != clean(check, MAX_CHECK) or (not det and check)):
            break
        kept.append({"id": item["id"], "observation": texts["observation"], "evidence": texts["evidence"],
                     "target": {"kind": target["kind"], "name": name}, "deterministic": det, "check": check})
    return kept


def render(slug: str, kept: list[dict]) -> str:
    out = [f"# Candidate lessons from {slug}", "",
           "Written by a retro session from a sanitised summary of the run. They are candidates for a person to judge: "
           "nothing reads them when a run starts, and nothing applies them.", ""]
    for k in kept:
        t = k["target"]
        out += [f"## {k['id']}: {k['observation']}", f"- evidence: {k['evidence']}", f"- target: {t['kind']} `{t['name']}`",
                "- a deterministic check could replace it: " + (f"yes: {k['check']}" if k["deterministic"] and k["check"] else "no"), ""]
    return "\n".join(out)


def write(ctx, state: dict, kept: list[dict]) -> Path:
    """`<state_dir>/lessons/<slug>.json` and `.md`, each replaced atomically; refused inside the build."""
    slug = state.get("slug")
    if not isinstance(slug, str) or not gates.NOTIFY_SLUG.match(slug):
        raise NodeError("the run has no usable name")
    where = lessons_dir(ctx.cfg)
    root = where.parent
    root.mkdir(parents=True, exist_ok=True)
    if safefs.covers(ctx.ws.resolve(), root.resolve()):
        raise NodeError("the lessons directory is inside the build")
    safefs.ensure_dir(root, where.name)
    doc = {"version": 1, "slug": slug, "written": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "outcome": "failed" if state.get("node") == FAILED else str(state.get("outcome") or "complete"),
           "lessons": kept}
    for suffix, text in (("json", json.dumps(doc, indent=2)), ("md", render(slug, kept))):
        tmp, final = f"{where.name}/{slug}.{suffix}.tmp", f"{where.name}/{slug}.{suffix}"
        safefs.write(root, tmp, text + "\n")
        safefs.replace(root, tmp, final)
    return where / f"{slug}.json"


# ---------------------------------------------------------------- the session

def attempt(ctx, state: dict, conf: dict) -> int:
    text = summary(ctx, state)
    vocab = vocabulary(ctx)
    policy = ctx.session_sandbox
    parent = policy.home.parent if policy is not None and policy.home is not None else None
    if parent is not None:
        parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="retro-", dir=parent))
    try:
        out = call(ctx, state, "retro", "retro", SCHEMA, [], private=True, cwd=work, bare=True,
                   budget_cap=conf["budget_usd"], timeout_s=conf["timeout_s"], summary=text,
                   isolation="bare" if ctx.cfg.get("session_isolation") == "bare" else "project",   # never `inherit`: the operator's MCP servers and hooks would be tools
                   vocabulary="\n".join(f"- {k}: {', '.join(v) or '(none)'}" for k, v in vocab.items()),
                   max_lessons=MAX_LESSONS)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    kept = validate(out, vocab, str(state.get("slug")))
    if not kept:
        raise NodeError("no valid lessons")
    write(ctx, state, kept)
    return len(kept)


def reason_of(e: BaseException) -> str:
    """Why a retro did not complete, as a fixed word: nothing a session or an exception says is kept."""
    from .graph import BudgetExceeded
    if isinstance(e, BudgetExceeded):
        return "no budget"
    if isinstance(e, NodeError):
        return "outage" if getattr(e, "transient", False) else "failed"
    return type(e).__name__[:40]


def run(ctx, state: dict) -> None:
    """The retro of a run that has just ended (shipped or failed). Never raises (the operator's Ctrl-C excepted), never
    touches the outcome or the exit code: all that changes in the state is its cost, its session record and `state["retro"]`."""
    conf = settings(ctx.cfg)
    if not conf["enabled"] or state.get("node") not in (END, FAILED):
        return
    prior = state.get("retro")
    if isinstance(prior, dict) and prior.get("steps") == state.get("steps"):
        return   # this ending has had its retro
    state.setdefault("last_error", {})
    rec = {"steps": state.get("steps", 0), "ok": False, "lessons": 0}
    started = time.monotonic()
    try:
        rec.update(ok=True, lessons=attempt(ctx, state, conf))
    except KeyboardInterrupt:
        raise
    except Exception as e:
        rec["reason"] = reason_of(e)
        if not isinstance(e, NodeError) and (hook := getattr(ctx, "record_error", None)):
            try:
                hook("retro", e)
            except Exception:
                pass
    state["retro"] = rec
    try:
        ctx.event("retro", ok=rec["ok"], lessons=rec["lessons"], secs=round(time.monotonic() - started, 1),
                  **({"reason": rec["reason"]} if "reason" in rec else {}))
        ctx.log(f"retro: {rec['lessons']} candidate lesson(s) in {lessons_dir(ctx.cfg)}" if rec["ok"]
                else f"warning: the retro did not complete ({rec.get('reason')}); the run is not affected")
    except Exception:
        pass
