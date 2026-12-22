"""Pi coding agent harness adapter (`pi -p --no-session --mode json`)."""
from __future__ import annotations

import json

from . import guards as guards_mod
from . import schema as schema_mod
from .base import Harness, SessionSpec, capability_profile, compute_cost, parse_retry_after, safe_float, safe_int

_PROFILE_TOOLS = {
    "none": "",
    "read_only": "read,grep,find,ls",
    "plan_write": "read,grep,find,ls,write,edit",
    "review_exec": "read,grep,find,ls,bash",
    "code_exec": "read,grep,find,ls,write,edit,bash",
}

_EFFORT_TO_THINKING = {"low": "low", "medium": "medium", "high": "high", "max": "max", "off": "off"}


class PiHarness(Harness):
    name = "pi"
    binary = "pi"
    needs_claude_login = False
    native_schema = False
    supports_plugins = False

    def build_cmd(self, spec: SessionSpec) -> list[str]:
        cmd = [
            "pi", "-p",
            "--no-session",
            "--mode", "json",
            "--model", spec.model,
            "--no-extensions",
            "--no-skills",
            "--no-prompt-templates",
            "--no-themes",
            "--no-context-files",
            "--no-mcp",
            "--no-approve",
        ]
        if spec.effort and (thinking := _EFFORT_TO_THINKING.get(spec.effort.lower())):
            cmd += ["--thinking", thinking]
        profile = capability_profile(spec.tools, spec.allowed)
        if profile == "none":
            cmd += ["--no-tools"]
        elif tools_csv := _PROFILE_TOOLS.get(profile, ""):
            cmd += ["--tools", tools_csv]
        return cmd

    def extra_env(self, spec: SessionSpec) -> dict[str, str]:
        env = {"PI_OFFLINE": "0"}
        g = guards_mod.for_model(spec.model, spec.node, spec.cfg)
        if g.max_completion_tokens is not None:
            env["PI_MAX_TOKENS"] = str(g.max_completion_tokens)
        if g.max_turns is not None:
            env["PI_MAX_TURNS"] = str(g.max_turns)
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
            if ev_type == "message_end":
                msg = ev.get("message") if isinstance(ev.get("message"), dict) else ev
                if msg.get("role") == "assistant":
                    turns += 1
                    if isinstance(msg.get("stopReason"), str):
                        finish_reason = msg["stopReason"]
                    if isinstance(msg.get("model"), str) and msg["model"] not in used_models:
                        used_models.append(msg["model"])
                    content = msg.get("content")
                    if isinstance(content, str):
                        texts.append(content)
                        if content.strip():
                            error_text = ""
                    elif isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                                texts.append(block["text"])
                                if block["text"].strip():
                                    error_text = ""
                    usage = msg.get("usage")
                    if isinstance(usage, dict):
                        tokens["tokens_in"] += safe_int(usage.get("input") or usage.get("inputTokens"))
                        tokens["tokens_out"] += safe_int(usage.get("output") or usage.get("outputTokens"))
                        tokens["cache_read"] += safe_int(usage.get("cacheRead"))
                        tokens["cache_write"] += safe_int(usage.get("cacheWrite"))
                        cost_obj = usage.get("cost")
                        if isinstance(cost_obj, dict):
                            reported_cost += safe_float(cost_obj.get("total"))
                        else:
                            reported_cost += safe_float(cost_obj)
                    if msg.get("stopReason") == "error" and isinstance(msg.get("errorMessage"), str):
                        error_text = msg["errorMessage"]
            elif ev_type == "error":
                error_text = str(ev.get("error") or ev.get("message") or ev)

        meta = {k: v for k, v in tokens.items() if v > 0}
        if turns:
            meta["turns"] = turns
        has_tokens = any(tokens[k] > 0 for k in tokens)
        idle_err = (returncode != 0 or bool(error_text)) and not has_tokens and not texts
        charge = 0.0 if idle_err else compute_cost(reported_cost, meta, model, budget, cfg)[0]
        combined_err = f"{error_text}\n{stderr}".strip()
        retry_after = parse_retry_after(combined_err)

        if returncode != 0 or error_text:
            fault = llm._fault_in(combined_err[:2000])
            infra = fault in ("limit", "outage")
            why = llm.FAULT_WORDS[fault] if fault else (error_text or f"pi exited {returncode}")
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
                ok=False, cost_usd=charge, error="no JSON object found in pi output",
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
