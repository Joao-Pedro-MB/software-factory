"""Stdlib-only JSON Schema validation and structured-output extraction for harnesses without native `--json-schema`."""
from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json|JSON)?[ \t]*\n?(.*?)\n?[ \t]*```", re.DOTALL)


def validate_schema(value: Any, schema: dict | None, path: str = "$") -> str | None:
    """Validate `value` against the JSON Schema subset used by `sessiontools` and node schemas.
    Returns None when valid, or a short error string naming the first violation."""
    if not isinstance(schema, dict) or not schema:
        return None
    if "enum" in schema and value not in schema["enum"]:
        return f"{path}: expected one of {schema['enum']!r}, got {value!r}"
    want = schema.get("type")
    if want is not None:
        types = want if isinstance(want, list) else [want]
        if not any(_matches_type(value, t) for t in types):
            return f"{path}: expected {want!r}, got {type(value).__name__}"
    if isinstance(value, dict):
        for req in schema.get("required") or ():
            if req not in value:
                return f"{path}: missing required field {req!r}"
        props = schema.get("properties") or {}
        for k, sub in props.items():
            if k in value:
                if err := validate_schema(value[k], sub, f"{path}.{k}"):
                    return err
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        item_schema = schema["items"]
        for i, item in enumerate(value):
            if err := validate_schema(item, item_schema, f"{path}[{i}]"):
                return err
    return None


def _matches_type(value: Any, kind: str) -> bool:
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "null":
        return value is None
    return True


def extract_json(text: str) -> dict | None:
    """Extract the final JSON object from free-form assistant text:
    1. Whole text if it is a single JSON object.
    2. Last ```json ... ``` fenced block that parses as a JSON object.
    3. Last balanced `{...}` object in `text` (using `json.JSONDecoder.raw_decode`).
    Returns None when no JSON object is found."""
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    fences = _FENCE_RE.findall(stripped)
    for block in reversed(fences):
        try:
            obj = json.loads(block.strip())
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    pos = len(stripped)
    while pos > 0:
        idx = stripped.rfind("{", 0, pos)
        if idx < 0:
            break
        try:
            obj, end = decoder.raw_decode(stripped, idx)
            tail = stripped[end:].lstrip()
            prefix = stripped[:idx].rstrip()
            if isinstance(obj, dict) and not tail.startswith(("}", "]", ",")) and not prefix.endswith('":'):
                return obj
        except ValueError:
            pass
        pos = idx
    return None


def schema_instruction(schema: dict) -> str:
    """Concise tail instruction appended for harnesses that lack native `--json-schema`."""
    rendered = json.dumps(schema, indent=2, sort_keys=False)
    return (
        "\n\n## Required Final Output Format\n"
        "End your final response with a single ```json fenced block containing ONLY a valid JSON object "
        "matching this JSON Schema (no trailing commentary after the closing fence):\n"
        f"```json\n{rendered}\n```\n"
    )


def repair_prompt(schema: dict, error: str, previous: str) -> str:
    """Prompt for the single schema-repair turn when a non-native harness emits invalid JSON."""
    snippet = (previous or "").strip()[-1500:]
    rendered = json.dumps(schema, indent=2, sort_keys=False)
    return (
        "Your previous final response did not match the required JSON Schema.\n"
        f"Validation error: {error}\n\n"
        "Return ONLY a single ```json fenced block containing a valid JSON object matching this schema "
        "(do not run tools or modify files; fix the JSON only):\n"
        f"```json\n{rendered}\n```\n\n"
        f"Previous output tail:\n{snippet}\n"
    )
