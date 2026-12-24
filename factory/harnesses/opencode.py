"""OpenCode (`opencode run --standalone --format json`), written against 2.6.6 and proved on it (tests/test_harness_live.py).

What a session may do is said by an agent of our own in the inline configuration (`OPENCODE_CONFIG_CONTENT`): everything denied, then the tools of the profile allowed. (A tool that
needs one of the allowed actions comes with it: `edit` brings `opencode_worktree_remove`.) There is no permission variable. `--standalone` keeps it from handing the work to a server of the user's, `--title` saves a model request, and the
project's own configuration and instruction files are not read. There is no final event: a session ended well when the last `step_finish` has a reason that is
an end of the model's own (`stop`) and the process exited 0. It retries refusals and lost connections by itself, about ten times, and waits as long as a `Retry-After` says: the
session's timeout is what bounds that (`Harness.timed_out`)."""
from __future__ import annotations

import json
from pathlib import Path

from .. import models
from .base import PROVIDERS, Harness, Launch, Outcome, SessionSpec, Unavailable, base_url, events, installed, model_id, provider_of, safe_float, safe_int, under_home
from .guards import limits_for

_READ = ("read", "glob", "grep")
_ACTIONS = {"none": (), "read_only": _READ, "plan_write": (*_READ, "edit"), "review_exec": (*_READ, "shell"), "code_exec": (*_READ, "edit", "shell")}
_STATE = (".config/opencode", ".local/share/opencode", ".local/state/opencode", ".cache/opencode", ".opencode")
DEFAULT_CONTEXT, DEFAULT_OUTPUT = 128_000, 32_000


def _body(spec: SessionSpec) -> dict:
    """What a request carries beyond what OpenCode sends: the effort where the API has such a parameter, and for GLM to keep the reasoning of earlier turns."""
    fam, effort = models.family(spec.model), "max" if spec.effort in ("xhigh", "max") else "high"
    if provider_of(spec.model) == "openrouter":
        return {"reasoning": {"effort": "low" if spec.effort == "low" else "medium" if spec.effort == "medium" else "high"}} if spec.effort else {}
    if fam == "deepseek" and spec.effort:
        return {"thinking": {"type": "enabled"}, "reasoning_effort": effort}
    if fam == "glm":
        return {"thinking": {"type": "enabled", "clear_thinking": False}}
    return {}


class OpenCodeHarness(Harness):
    name = "opencode"
    binary = "opencode"

    def launch(self, spec: SessionSpec, state: Path, key: str) -> Launch:
        binary = installed("opencode", Path.home() / ".opencode/bin/opencode").resolve()
        with binary.open("rb") as f:
            if f.read(4) != b"\x7fELF":
                raise Unavailable(f"the `opencode` CLI is installed in a way the factory does not know: {binary} is not the standalone program its installer puts at ~/.opencode/bin/opencode")
        provider = provider_of(spec.model)
        prov, var = PROVIDERS[provider].cli["opencode"]
        mid, most = model_id(spec.model), limits_for(spec.model, spec.node, spec.cfg)
        model: dict = {}
        if most.max_completion_tokens:
            model["limit"] = {"context": DEFAULT_CONTEXT, "output": most.max_completion_tokens}
        if body := _body(spec):
            model["body"] = body
        if p := models.price(spec.model, spec.cfg):
            model["cost"] = {"input": p["input"], "output": p["output"], "cache": {"read": p["cache_read"], "write": p["cache_write"]}}
        rules = [("*", "deny"), *((a, "allow") for a in _ACTIONS[spec.profile]), ("external_directory", "deny")]
        agent = {"mode": "primary", "permissions": [{"action": a, "resource": "*", "effect": e} for a, e in rules], **({"steps": most.max_turns} if most.max_turns else {})}
        config = {"providers": {prov: {"settings": {"baseURL": base_url(provider, spec.cfg)}, "models": {mid: model}}}, "agents": {"factory": agent}}
        dirs = []
        for rel in _STATE:
            (d := state / rel.replace("/", "-").strip(".")).mkdir()
            dirs.append((d, rel))
        env = {var: key, "OPENCODE_CONFIG_CONTENT": json.dumps(config), "OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1",
               "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1"}
        cmd = [str(binary), "run", "--standalone", "--format", "json", "--title", "factory", "-m", f"{prov}/{mid}", "--agent", "factory"]
        return Launch(cmd, env, state=tuple(dirs), runtime=under_home(binary))

    def read(self, stdout: str, returncode: int, state: Path) -> Outcome:
        o, texts, reason = Outcome(), [], ""
        for ev in events(stdout):
            kind = ev.get("type")
            part = ev["part"] if isinstance(ev.get("part"), dict) else {}
            if kind == "step_start":   # a step that was broken off is sent again from its start: what it had said is not an answer
                texts, reason = [], ""
            elif kind == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif kind == "step_finish":
                o.turns += 1
                o.error, o.status, o.retry_after, o.waits_until = "", None, None, None   # what was refused before was retried with success
                reason = part["reason"] if isinstance(part.get("reason"), str) else ""
                o.cost += safe_float(part.get("cost"))
                tok = part["tokens"] if isinstance(part.get("tokens"), dict) else {}
                cache = tok["cache"] if isinstance(tok.get("cache"), dict) else {}
                o.count(tokens_in=tok.get("input"), tokens_out=safe_int(tok.get("output")) + safe_int(tok.get("reasoning")), cache_read=cache.get("read"), cache_write=cache.get("write"))
            elif kind in ("retry", "error") and isinstance(err := ev.get("error"), dict):
                o.error = f"{err.get('type') or ''}: {err.get('message') or ''}"
                o.status = err["status"] if type(err.get("status")) is int else None
                o.retry_after = safe_float(err.get("retryAfterMs")) / 1000 or None
                o.waits_until = safe_float(ev.get("nextRetryAt")) / 1000 if kind == "retry" else None   # nothing is printed when the new try is accepted
                if err.get("type") == "output-limit":
                    o.stopped = "the answer was cut at the output limit"
        o.text = "".join(texts)
        o.ended = returncode == 0 and reason == "stop" and not o.error
        if returncode == 0 and reason == "tool-calls":
            o.stopped = "the session ended at its turn limit"
        elif returncode == 0 and reason == "length":
            o.stopped = "the answer was cut at the output limit"
        return o
