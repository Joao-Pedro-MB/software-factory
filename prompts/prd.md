# Step: PRD

Read `docs/IDEA.md`$prd_reads`docs/decisions.md`. Write (or
revise) `docs/PRD.md` — the destination document every later step builds toward:

1. **Summary** — what we are building and for whom.
2. **User stories** — `As a ..., I want ..., so that ...`, each with numbered,
   **testable** acceptance criteria (concrete inputs → expected outputs).
   Number the criteria `US-<story>.<n>` (for example `US-2.3`) and start each
   criterion's line with its id; the orchestrator requires every id that starts
   a line outside "Out of scope" to be claimed by an issue, so do not start any
   other line with one. Each must be
   checkable from outside the process: an exact command, its input, and the
   expected exit code and output.
3. **Interface** — exact CLI commands / HTTP routes / public API, with examples.
4. **Architecture** — modules and their responsibilities (prefer a few deep
   modules with small interfaces), data model, file layout.
5. **Testing strategy** — what is tested how; the single command that runs all tests.
6. **Out of scope** — copied from decisions.

Stay within the MVP scope from `docs/decisions.md`.

Plan review feedback to address (if any):

$feedback

Return a 2–3 sentence summary of the PRD (or of what you changed).
