---
name: python-afk
description: Unattended production Python engineering standards (typing, Hypothesis PBT, structured errors, deterministic tests)
---
# Python AFK Engineering Standards

1. **Architecture & Boundaries:** Keep pure domain logic separate from I/O adapters (CLI, HTTP, DB, filesystem). Pure domain modules must have zero side effects so mutation testing and property-based tests exercise them directly.
2. **Type Safety:** Annotate every public function signature with modern Python 3.11+ types (`list[str]`, `dict[str, Any]`, `X | None`, `@dataclass(frozen=True)`). Never silence type errors with bare `# type: ignore`.
3. **Deterministic, Fast Tests:** Never depend on wall-clock sleeps, external network calls, or unordered iteration in tests. Use `tmp_path` and injected clocks/fakes.
4. **Property-Based Invariants:** For parsers, serializers, schedulers, and state machines, include at least one `hypothesis` (`@given(...)`) property test verifying round-trip, idempotence, or conservation invariants.
5. **Explicit Error Handling:** Raise domain-specific exceptions with actionable messages; never use bare `except Exception: pass` that swallows failures silently.
