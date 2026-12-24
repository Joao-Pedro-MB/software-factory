"""Pi (`pi --mode json`), written against 1.10.0 and proved on it (tests/test_harness_live.py).

What shapes the command: the prompt is read from stdin; every kind of project or user resource is switched off by its own flag; the provider and the model are two arguments,
because Pi guesses at a `provider/model` it does not know and may pick another provider. Pi has no turn limit (`limits`). It exits 0 whatever happened: only its events say how a session
ended. `agent_settled` is the last one, and the answer is the last assistant message, believed only when that message's `stopReason` is `stop`."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .. import models
from .base import PROVIDERS, Harness, Launch, Outcome, SessionSpec, Unavailable, base_url, events, installed, model_id, provider_of, safe_float, under_home
from .guards import limits_for

_TOOLS = {"none": "", "read_only": "read,grep,find,ls", "plan_write": "read,grep,find,ls,write,edit", "review_exec": "read,grep,find,ls,bash",
          "code_exec": "read,grep,find,ls,write,edit,bash"}
_THINKING = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
AGENT = ".pi/agent"
DEFAULT_CONTEXT, DEFAULT_OUTPUT = 128_000, 32_768   # of a model Pi's catalogue does not have
# How a model its catalogue does not have is spoken to, by lineage: what its catalogue says of that lineage's newer models.
_COMPAT = {"deepseek": {"thinkingFormat": "deepseek", "requiresReasoningContentOnAssistantMessages": True, "maxTokensField": "max_tokens"},
           "kimi": {"thinkingFormat": "deepseek", "supportsReasoningEffort": False, "maxTokensField": "max_tokens"},
           "glm": {"thinkingFormat": "zai", "supportsReasoningEffort": False, "zaiToolStream": True, "maxTokensField": "max_tokens"}}


def _entry_script() -> Path:
    """Pi's own JavaScript entry: `~/.pi/agent/bin/pi` is a shell script that starts the release its installer selected; any other install is a link to the entry."""
    home = Path.home() / AGENT
    found = installed("pi", home / "bin/pi").resolve()
    if found == (home / "bin/pi").resolve():
        try:
            release = home / "install/releases" / (home / "install/current-version").read_text().strip()
        except OSError:
            raise Unavailable(f"Pi's installed release cannot be read ({home / 'install/current-version'})") from None
        found = (release / "node_modules/.bin/pi").resolve()
    if found.suffix not in (".js", ".mjs", ".cjs") or not found.is_file() or "node_modules" not in found.parts:
        raise Unavailable(f"the `pi` CLI is installed in a way the factory does not know ({found})")
    return found


def _catalogued(tree: Path, provider: str, model: str) -> bool:
    """Whether Pi's own model catalogue has the model (`modelOverrides` works for these only, a whole entry is needed for any other)."""
    try:
        doc = json.loads((tree / "@earendil-works/pi-ai/dist/providers/data" / f"{provider}.json").read_text())
        return any(f"chat:{model}" in group for group in doc.values())
    except (OSError, ValueError, TypeError, AttributeError):
        return False


class PiHarness(Harness):
    name = "pi"
    binary = "pi"
    limits = ("max_completion_tokens",)

    def launch(self, spec: SessionSpec, state: Path, key: str) -> Launch:
        script = _entry_script()
        tree = Path(*script.parts[:script.parts.index("node_modules") + 1])
        node = shutil.which("node")
        if node is None:
            raise Unavailable("the `pi` CLI needs `node`, which is not on PATH")
        node_bin = Path(node).resolve()
        provider = provider_of(spec.model)
        prov, var = PROVIDERS[provider].cli["pi"]
        mid, most = model_id(spec.model), limits_for(spec.model, spec.node, spec.cfg).max_completion_tokens
        p = models.price(spec.model, spec.cfg)
        cost = {"input": p["input"], "output": p["output"], "cacheRead": p["cache_read"], "cacheWrite": p["cache_write"]} if p else None
        entry: dict = {"baseUrl": base_url(provider, spec.cfg)}
        if _catalogued(tree, prov, mid):
            if own := {**({"maxTokens": most} if most else {}), **({"cost": cost} if cost else {})}:
                entry["modelOverrides"] = {mid: own}
        else:   # without an entry Pi would use another model's prices and output limit
            entry["models"] = [{"id": mid, "reasoning": True, "input": ["text"], "contextWindow": DEFAULT_CONTEXT, "maxTokens": most or DEFAULT_OUTPUT,
                                "cost": cost or dict.fromkeys(("input", "output", "cacheRead", "cacheWrite"), 0),
                                **({"compat": c} if (c := _COMPAT.get(models.family(spec.model) or "")) and prov != "openrouter" else {})}]
        agent = state / "agent"
        agent.mkdir()
        (agent / "models.json").write_text(json.dumps({"providers": {prov: entry}}))
        (agent / "settings.json").write_text("{}")
        home = Path.home()
        cmd = [str(node_bin), str(script), "--mode", "json", "--no-session", "--offline", "--agent-dir", str(home / AGENT), "--no-approve", "--no-context-files",
               "--no-extensions", "--no-skills", "--no-prompt-templates", "--no-mcp", "--no-themes", "--provider", prov, "--model", mid]
        if spec.effort in _THINKING:
            cmd += ["--thinking", spec.effort]
        tools = _TOOLS[spec.profile]
        cmd += ["--tools", tools] if tools else ["--no-tools"]
        bins = home / AGENT / "bin"   # the `fd` its find tool needs, where Pi keeps it
        return Launch(cmd, {var: key}, state=((agent, AGENT),), runtime=under_home(tree, node_bin, *([bins] if bins.is_dir() else [])))

    def read(self, stdout: str, returncode: int, state: Path) -> Outcome:
        o, last, settled = Outcome(), None, False
        for ev in events(stdout):
            kind = ev.get("type")
            usage = None
            if kind == "message_end" and isinstance(msg := ev.get("message"), dict) and msg.get("role") == "assistant":
                last, settled = msg, False
                o.turns += 1
                o.model = msg["model"] if isinstance(msg.get("model"), str) else o.model
                usage = msg.get("usage")
            elif kind == "message_start" and isinstance(msg := ev.get("message"), dict) and msg.get("role") == "assistant":
                last, settled = None, False   # a new answer has begun: the refusal (or the answer) before it is not the last word
            elif kind == "compaction_end" and isinstance(ev.get("result"), dict):
                usage = ev["result"].get("usage")
            elif kind == "agent_settled":
                settled = ev.get("aborted") is not True
            if isinstance(usage, dict):
                o.count(tokens_in=usage.get("input"), tokens_out=usage.get("output"), cache_read=usage.get("cacheRead"), cache_write=usage.get("cacheWrite"))
                o.cost += safe_float((usage.get("cost") or {}).get("total")) if isinstance(usage.get("cost"), dict) else 0.0
        if last is None:
            return o
        content = last.get("content")
        o.text = "".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)) if isinstance(content, list) else ""
        reason = last.get("stopReason")
        o.ended = settled and reason == "stop"
        if reason == "length":
            o.stopped = "the answer was cut at the output limit"
        elif reason in ("error", "aborted"):
            o.error = str(last.get("errorMessage") or reason)
        return o
