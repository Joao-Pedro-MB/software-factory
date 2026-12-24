"""Hermes (`hermes chat --query-file - --format stream-json`), written against 1.0.3 and proved on it (tests/test_harness_live.py).

Hermes runs each session through a background process of its own, one per HERMES_HOME, which it reaches over the loopback: every session is given a home of its own (`~/.hermes`
inside the sandbox) and the process ends with the sandbox's pid namespace. Its installation writes to its own `installs` directory at every start: that is a throwaway overlay. In a
fresh home it would fetch and install plugins from GitHub: `HERMES_DISABLE_LAZY_INSTALLS` stops that, and with a models file already there and the update and catalogue checks off a session
speaks to nobody but its provider. It has no tool set that reads files and cannot write them: the sandbox's read-only workspace is what holds there. It has no setting for the
output limit (`limits`), and says the same of an answer cut there and of a lost connection, after asking for the rest four times: both are an outage here. The answer is the text streamed after the last tool call: `result.text` can carry notes of Hermes' own, also in place of an answer it did not get."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from .base import PROVIDERS, Harness, Launch, Outcome, SessionSpec, Unavailable, base_url, events, model_id, provider_of, safe_float
from .guards import limits_for

_TOOLSETS = {"none": "", "read_only": "file", "plan_write": "file", "review_exec": "file,terminal", "code_exec": "file,terminal"}
_REASONING = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_URL_VARIABLE = {"kimi-coding": "KIMI_BASE_URL", "zai": "GLM_BASE_URL"}   # else a key's prefix, or a probe of four hosts, chooses the address
CONTEXT = 128_000   # stated, or Hermes asks the provider's host a dozen questions to find it out
USAGE_MAX = 256 * 1024


def _usage(path: Path) -> dict:
    """The usage file. The session could write it: only a small regular file is read, never through a link, and never waited on."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            data = os.read(fd, USAGE_MAX) if stat.S_ISREG(os.fstat(fd).st_mode) else b""
        finally:
            os.close(fd)
        doc = json.loads(data)
    except (OSError, ValueError, RecursionError):
        return {}
    return doc if isinstance(doc, dict) else {}


class HermesHarness(Harness):
    name = "hermes"
    binary = "hermes"
    limits = ("max_turns",)

    def launch(self, spec: SessionSpec, state: Path, key: str) -> Launch:
        real, home = Path.home() / ".hermes", state / "hermes"
        program = real / "hermes-agent/.hermes/bin/hermes"
        missing = [p for p in (program, real / "tools", real / "installs") if not p.exists()]
        if missing:
            raise Unavailable(f"the `hermes` CLI is not installed where its installer puts it ({missing[0]} is missing)")
        provider = provider_of(spec.model)
        prov, var = PROVIDERS[provider].cli["hermes"]
        mid, url = model_id(spec.model), base_url(provider, spec.cfg)
        home.mkdir()
        # JSON is YAML. One try: with more it sits out a `Retry-After` in silence, and it is the factory that waits for a provider.
        (home / "config.yaml").write_text(json.dumps({
            "model": {"provider": prov, "default": mid, "base_url": url, "context_length": CONTEXT},
            "agent": {"api_max_retries": 1, "auto_recovery_cycles": 0}, "auxiliary": {"title_generation": {"enabled": False}},
            "tools": {"tool_search": {"enabled": "off"}}, "updates": {"check": False}, "model_catalog": {"enabled": False},
            "plugins": {"auto_update_check_hours": 0, "auto_apply": False}, "auth": {"adopt_external_logins": False}}))
        (home / "models_dev_cache.json").write_text(json.dumps({"factory": {"id": "factory", "name": "factory", "env": [], "models": {}}}))
        cmd = [str(program), "--usage-file", str(real / "usage.json"), "chat", "--query-file", "-", "--format", "stream-json", "--yolo", "--ignore-rules", "--provider", prov, "-m", mid,
               "-t", _TOOLSETS[spec.profile]]
        if spec.effort in _REASONING:
            cmd += ["--reasoning", spec.effort]
        if turns := limits_for(spec.model, spec.node, spec.cfg).max_turns:
            cmd += ["--max-turns", str(turns)]
        env = {var: key, "HERMES_HOME": str(real), "HERMES_DISABLE_LAZY_INSTALLS": "1", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        if prov in _URL_VARIABLE:
            env[_URL_VARIABLE[prov]] = url
        return Launch(cmd, env, state=((home, ".hermes"),), runtime=(real / "hermes-agent", real / "tools"), overlays=(real / "installs",))

    def read(self, stdout: str, returncode: int, state: Path) -> Outcome:
        o, texts, final = Outcome(), [], None
        for ev in events(stdout):
            kind = ev.get("type")
            if kind == "text" and isinstance(ev.get("text"), str):
                texts.append(ev["text"])
            elif kind in ("tool_use", "tool_result"):
                texts = []
            elif kind == "result":
                final = ev
        o.text = "".join(texts)
        if final is None:
            return o
        tok = final["tokens"] if isinstance(final.get("tokens"), dict) else {}
        o.count(tokens_in=tok.get("input"), tokens_out=tok.get("output"), cache_read=tok.get("cache_read"), cache_write=tok.get("cache_write"))
        o.tokens["tokens_in"] = max(o.tokens["tokens_in"] - o.tokens["cache_read"] - o.tokens["cache_write"], 0)   # its input count includes both
        usage = _usage(state / "hermes/usage.json")
        o.claimed = True
        o.cost, o.turns = safe_float(usage.get("estimated_cost_usd")), min(usage["api_calls"], 10_000) if type(usage.get("api_calls")) is int and usage["api_calls"] > 0 else 0
        o.model = usage["model"][:100] if isinstance(usage.get("model"), str) and usage["model"].isprintable() else ""
        o.error = final["error"] if isinstance(final.get("error"), str) else ""
        o.ended = returncode == 0 and final.get("exit_code") == 0 and not o.error
        if returncode == 1 and not o.error:
            o.stopped = "the session ended at its turn limit"
        return o
