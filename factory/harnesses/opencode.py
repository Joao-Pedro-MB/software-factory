"""OpenCode harness adapter (`opencode run --standalone --format json --auto`)."""
from __future__ import annotations

import json

from . import guards as guards_mod
from . import schema as schema_mod
from .base import Harness, SessionSpec, capability_profile, compute_cost, parse_retry_after, safe_float, safe_int

_EFFORT_TO_VARIANT = {"low": "low", "medium": "medium", "high": "high", "max": "high"}


def _permission_json(profile: str) -> str:
    """Build `OPENCODE_PERMISSION` JSON mapping a coarse capability profile."""
    if profile == "none":
        return json.dumps({"*": "deny"})
    if profile == "read_only":
        return json.dumps({"read": "allow", "glob": "allow", "grep": "allow", "list": "allow",
                           "edit": "deny", "write": "deny", "bash": "deny", "webfetch": "deny"})
    if profile == "plan_write":
        return json.dumps({"read": "allow", "glob": "allow", "grep": "allow", "list": "allow",
                           "edit": "allow", "write": "allow", "bash": "deny"})
    if profile == "review_exec":
        return json.dumps({"read": "allow", "glob": "allow", "grep": "allow", "list": "allow",
                           "edit": "deny", "write": "deny", "bash": "allow"})
    # code_exec: bwrap + egress proxy enforce the real OS boundary; deny git-history mutations as defense in depth
    return json.dumps({
        "read": "allow", "glob": "allow", "grep": "allow", "list": "allow",
        "edit": "allow", "write": "allow", "bash": "allow",
        "bash(git commit*)": "deny", "bash(git push*)": "deny", "bash(git reset*)": "deny",
    })


class OpenCodeHarness(Harness):
    name = "opencode"
    binary = "opencode"
    needs_claude_login = False
    native_schema = False
    supports_plugins = False

    def build_cmd(self, spec: SessionSpec) -> list[str]:
        model_arg = spec.model
        if spec.effort and "#" not in model_arg and (variant := _EFFORT_TO_VARIANT.get(spec.effort.lower())):
            model_arg = f"{model_arg}#{variant}"
        cmd = [
            "opencode", "run",
            "--standalone",
            "--format", "json",
            "--auto",
            "--archived",
            "-m", model_arg,
        ]
        return cmd

    def extra_env(self, spec: SessionSpec) -> dict[str, str]:
        profile = capability_profile(spec.tools, spec.allowed)
        env = {"OPENCODE_PERMISSION": _permission_json(profile)}
        g = guards_mod.for_model(spec.model, spec.node, spec.cfg)
        if g.max_completion_tokens is not None:
            env["OPENCODE_MAX_OUTPUT_TOKENS"] = str(g.max_completion_tokens)
        if g.max_turns is not None:
            env["OPENCODE_MAX_STEPS"] = str(g.max_turns)
        if g.clear_thinking is False:
            env["ZHIPU_CLEAR_THINKING"] = "false"
        if g.tool_stream:
            env["ZHIPU_TOOL_STREAM"] = "true"
        return env

    def prepare_prompt(self, prompt: str, spec: SessionSpec) -> str:
        if spec.schema is not None:
            return prompt.rstrip() + schema_mod.schema_instruction(spec.schema)
        return prompt

    def parse_output(self, stdout: str, returncode: int, budget: float, *,
                     stderr: str = "", spec: SessionSpec | None = None):
        from .. import llm
        model = spec.model if spec else ""
        cfg = spec.cfg if spec else None
        schema = spec.schema if spec else None
        g = guards_mod.for_model(model, spec.node if spec else "", cfg) if model else None

        texts: list[str] = []
        tokens = {"tokens_in": 0, "tokens_out": 0, "cache_read": 0, "cache_write": 0}
        turns = 0
        reported_cost = 0.0
        used_models: list[str] = []
        error_text = ""
        error_status: int | None = None
        retry_after_ms: float | None = None
        finish_reason = ""

        for raw in (stdout or "").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            ev_type = ev.get("type", "")
            part = ev.get("part") if isinstance(ev.get("part"), dict) else ev
            if ev_type in ("text", "message") and isinstance(part.get("text"), str):
                texts.append(part["text"])
                error_text = ""   # a subsequent assistant text means an earlier transient error recovered
            elif ev_type == "step_finish":
                turns += 1
                if isinstance(part.get("reason"), str):
                    finish_reason = part["reason"]
                reported_cost += safe_float(part.get("cost"))
                tok = part.get("tokens")
                if isinstance(tok, dict):
                    tokens["tokens_in"] += safe_int(tok.get("input"))
                    tokens["tokens_out"] += safe_int(tok.get("output"))
                    cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                    tokens["cache_read"] += safe_int(cache.get("read"))
                    tokens["cache_write"] += safe_int(cache.get("write"))
                if isinstance(part.get("model"), str) and part["model"] not in used_models:
                    used_models.append(part["model"])
            elif ev_type == "error":
                err = ev.get("error")
                if isinstance(err, dict):
                    nested = err.get("data") if isinstance(err.get("data"), dict) else {}
                    error_text = str(err.get("message") or nested.get("message") or err.get("name") or err)
                    st = err.get("statusCode") or err.get("status") or nested.get("statusCode") or nested.get("status")
                    if isinstance(st, int) and not isinstance(st, bool):
                        error_status = st
                    ra_ms = err.get("retryAfterMs") or nested.get("retryAfterMs")
                    if isinstance(ra_ms, (int, float)) and not isinstance(ra_ms, bool) and ra_ms > 0:
                        retry_after_ms = float(ra_ms)
                elif isinstance(err, str):
                    error_text = err

        meta = {k: v for k, v in tokens.items() if v > 0}
        if turns:
            meta["turns"] = turns
        has_tokens = any(tokens[k] > 0 for k in tokens)
        idle_err = (returncode != 0 or bool(error_text)) and not has_tokens and not texts
        charge = 0.0 if idle_err else compute_cost(reported_cost, meta, model, budget, cfg)[0]
        combined_err = f"{error_text}\n{stderr}".strip()
        retry_after = (retry_after_ms / 1000.0) if retry_after_ms is not None else parse_retry_after(combined_err)

        if returncode != 0 or error_text:
            fault = ""
            if error_status in llm._FAULT_BY_STATUS:
                fault = llm._FAULT_BY_STATUS[error_status]
            elif error_status is not None and error_status in llm.TRANSIENT_STATUSES:
                fault = "outage"
            else:
                fault = llm._fault_in(combined_err[:2000])
            infra = fault in ("limit", "outage") or (error_status in llm.TRANSIENT_STATUSES if error_status else False)
            why = llm.FAULT_WORDS[fault] if fault else (error_text or f"opencode exited {returncode}")
            return llm.LLMResult(
                ok=False, cost_usd=charge, error=why, ran=bool(turns or texts),
                infra=infra, models=tuple(used_models[:llm.MAX_MODELS]), meta=meta,
                idle=not has_tokens and not texts and returncode >= 0,
                fault=fault, retry_after_s=retry_after,
            )

        full_text = "\n".join(texts).strip()
        if guards_mod.is_empty_json_glitch(full_text, finish_reason, g):
            return llm.LLMResult(
                ok=False, cost_usd=charge, error="model returned empty/whitespace output with stop (retryable)",
                ran=True, infra=True, models=tuple(used_models[:llm.MAX_MODELS]), meta=meta,
                raw_text=full_text,
            )
        if schema is None:
            return llm.LLMResult(
                ok=True, structured={"text": full_text}, cost_usd=charge,
                models=tuple(used_models[:llm.MAX_MODELS]), meta=meta, raw_text=full_text,
            )
        parsed = schema_mod.extract_json(full_text)
        if parsed is None:
            return llm.LLMResult(
                ok=False, cost_usd=charge, error="no JSON object found in opencode output",
                ran=True, infra=False, models=tuple(used_models[:llm.MAX_MODELS]), meta=meta,
                raw_text=full_text,
            )
        if err := schema_mod.validate_schema(parsed, schema):
            return llm.LLMResult(
                ok=False, cost_usd=charge, error=f"schema validation failed: {err}",
                ran=True, infra=False, models=tuple(used_models[:llm.MAX_MODELS]), meta=meta,
                raw_text=full_text,
            )
        return llm.LLMResult(
            ok=True, structured=parsed, cost_usd=charge,
            models=tuple(used_models[:llm.MAX_MODELS]), meta=meta, raw_text=full_text,
        )
