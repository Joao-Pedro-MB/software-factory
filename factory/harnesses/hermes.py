"""Hermes Agent harness adapter (`hermes -z --ignore-user-config --ignore-rules --yolo`)."""
from __future__ import annotations

import json

from .. import models
from . import guards as guards_mod
from . import schema as schema_mod
from .base import Harness, SessionSpec, capability_profile, compute_cost, parse_retry_after

_PROFILE_TOOLSETS = {
    "none": "",
    "read_only": "file",
    "plan_write": "file",
    "review_exec": "terminal,file",
    "code_exec": "terminal,file",
}


class HermesHarness(Harness):
    name = "hermes"
    binary = "hermes"
    needs_claude_login = False
    native_schema = False
    supports_plugins = False

    def build_cmd(self, spec: SessionSpec) -> list[str]:
        prov = models.provider(spec.model)
        model_id = spec.model.split("/", 1)[1] if "/" in spec.model else spec.model
        cmd = [
            "hermes",
            "--ignore-user-config",
            "--ignore-rules",
            "--yolo",
            "-m", model_id,
        ]
        if prov:
            cmd += ["--provider", prov]
        if spec.effort:
            cmd += ["--reasoning", spec.effort]
        profile = capability_profile(spec.tools, spec.allowed)
        if toolsets := _PROFILE_TOOLSETS.get(profile, ""):
            cmd += ["-t", toolsets]
        if spec.usage_file is not None:
            cmd += ["--usage-file", str(spec.usage_file)]
        # Prompt is delivered via `-z -` or stdin; Hermes `-z` takes a prompt string, so llm._run passes it via `-z`
        return cmd

    def extra_env(self, spec: SessionSpec) -> dict[str, str]:
        env = {"HERMES_YOLO_MODE": "1"}
        g = guards_mod.for_model(spec.model, spec.node, spec.cfg)
        if g.max_completion_tokens is not None:
            env["HERMES_MAX_TOKENS"] = str(g.max_completion_tokens)
        if g.max_turns is not None:
            env["HERMES_MAX_ITERATIONS"] = str(g.max_turns)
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

        meta: dict = {}
        reported_cost = 0.0
        used_models: list[str] = []
        if spec is not None and spec.usage_file is not None and spec.usage_file.is_file():
            try:
                u = json.loads(spec.usage_file.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                u = None
            if isinstance(u, dict):
                for src, dst in (("input_tokens", "tokens_in"), ("output_tokens", "tokens_out"),
                                 ("cache_read_tokens", "cache_read"), ("cache_write_tokens", "cache_write"),
                                 ("turns", "turns"), ("iterations", "turns")):
                    val = u.get(src)
                    if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                        meta[dst] = val
                c = u.get("cost_usd") or u.get("total_cost_usd")
                if isinstance(c, (int, float)) and not isinstance(c, bool) and c > 0:
                    reported_cost = float(c)
                if isinstance(u.get("model"), str):
                    used_models.append(u["model"])

        has_tokens = any(meta.get(k, 0) > 0 for k in ("tokens_in", "tokens_out", "cache_read", "cache_write"))
        combined_err = f"{stderr}\n{stdout[-1500:]}".strip()
        retry_after = parse_retry_after(combined_err)

        if returncode != 0:
            fault = llm._fault_in(combined_err[:2000])
            idle_err = not has_tokens and (not stdout.strip() or bool(fault))
            charge = 0.0 if idle_err else compute_cost(reported_cost, meta, model, budget, cfg)[0]
            infra = fault in ("limit", "outage")
            why = llm.FAULT_WORDS[fault] if fault else f"hermes exited {returncode}: {(stderr or stdout)[-400:]}"
            return llm.LLMResult(
                ok=False, cost_usd=charge, error=why, ran=bool(meta or stdout.strip()),
                infra=infra, models=tuple(used_models[:llm.MAX_MODELS]), meta=meta,
                idle=returncode in (0, 1) and not has_tokens and not stdout.strip(),
                fault=fault, retry_after_s=retry_after,
            )

        charge, _ = compute_cost(reported_cost, meta, model, budget, cfg)

        full_text = (stdout or "").strip()
        if guards_mod.is_empty_json_glitch(full_text, "stop", g):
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
                ok=False, cost_usd=charge, error="no JSON object found in hermes output",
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
