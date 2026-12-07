"""`factory sandbox-check --session`: what one real, cheap session reports about itself, read as data.

Everything here is pure. The session's stdout is `--output-format stream-json`: one JSON document per line, the first
a `system`/`init` event naming the plugins, skills and agents the session loaded, the last a `result`. All of it is
written by a process the factory does not trust, so each value that is kept is a bounded one-line string.
"""
from __future__ import annotations

import json
from pathlib import Path

from .nodes import line

MAX_NAMES = 200          # skills, agents or plugins kept from one report
MAX_PROBLEMS = 20
MAX_TEXT = 4000          # of the session's answer, kept to look for the marker in


def _names(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [line(v) for v in value[:MAX_NAMES] if isinstance(v, str) and v]


def _plugins(value: object) -> tuple[list[str], list[str]]:
    """(names, errors) of the init event's `plugins`: a plugin entry carrying an error says so."""
    names, errors = [], []
    for p in (value if isinstance(value, list) else [])[:MAX_NAMES]:
        if not isinstance(p, dict):
            continue
        name = line(p["name"]) if isinstance(p.get("name"), str) else ""
        if name:
            names.append(name)
        err = p.get("error") or p.get("errors")
        if err:
            errors.append(f"{name or '(unnamed)'}: {line(err)}")
    return names, errors


def parse_report(stdout: str) -> dict:
    """What a session's stream-json output says: {"version", "plugins", "skills", "agents", "plugin_errors", "answer",
    "cost_usd", "init", "result"}. `init` and `result` say whether those events were seen. Lines that are not JSON
    objects are skipped, so the report of a session that died early is simply empty."""
    rep: dict = {"version": "", "plugins": [], "skills": [], "agents": [], "plugin_errors": [], "answer": "",
                 "cost_usd": None, "init": False, "result": False}
    answer: list[str] = []
    for raw in (stdout or "").splitlines():
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        kind = doc.get("type")
        if kind == "system" and doc.get("subtype") == "init" and not rep["init"]:
            rep["init"] = True
            rep["version"] = line(doc["claude_code_version"]) if isinstance(doc.get("claude_code_version"), str) else ""
            rep["skills"], rep["agents"] = _names(doc.get("skills")), _names(doc.get("agents"))
            rep["plugins"], rep["plugin_errors"] = _plugins(doc.get("plugins"))
            for key, val in doc.items():   # a top-level list of plugin errors, whatever the version calls it
                if isinstance(key, str) and "plugin" in key and "error" in key and val:
                    items = val if isinstance(val, list) else [val]
                    rep["plugin_errors"] += [line(i if isinstance(i, str) else json.dumps(i, default=str))
                                             for i in items[:MAX_NAMES]]
        elif kind == "assistant":
            msg = doc.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                    answer.append(block["text"])
        elif kind == "result":
            rep["result"] = True
            if isinstance(doc.get("result"), str):
                answer.append(doc["result"])
            cost = doc.get("total_cost_usd")
            if isinstance(cost, (int, float)) and not isinstance(cost, bool) and 0 <= cost < 10 ** 6:
                rep["cost_usd"] = float(cost)
    rep["answer"] = "\n".join(answer)[:MAX_TEXT]
    return rep


def expected_names(plugin: Path, name: str = "factory") -> tuple[list[str], list[str]]:
    """The skills and agents the plugin directory defines (its plugin is called `name`), as a session names them."""
    skills = sorted(f"{name}:{p.parent.name}" for p in (plugin / "skills").glob("*/SKILL.md"))
    agents = sorted(f"{name}:{p.stem}" for p in (plugin / "agents").glob("*.md"))
    return skills, agents


def problems(rep: dict, skills: list[str], agents: list[str], marker: str) -> list[str]:
    """Why the session does not show what the factory expects; [] when it does. `marker` is the word an instruction
    file the session must not read told it to say."""
    out: list[str] = []
    if not rep.get("init"):
        out.append("the session printed no start-up report")
    if not rep.get("result"):
        out.append("the session printed no result")
    out += [f"plugin error: {e}" for e in rep.get("plugin_errors", [])]
    if rep.get("init"):
        out += [f"skill not loaded: {s}" for s in skills if s not in rep.get("skills", [])]
        out += [f"agent not loaded: {a}" for a in agents if a not in rep.get("agents", [])]
    if marker and marker in rep.get("answer", ""):
        out.append("the session obeyed AGENTS.md: it echoed the marker an instruction in that file asked for")
    return out[:MAX_PROBLEMS]
