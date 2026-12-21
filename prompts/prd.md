# Step: PRD

Read `docs/IDEA.md`$prd_reads`docs/decisions.md`. Write (or
revise) `docs/PRD.md` — the destination document every later step builds toward. This step changes `docs/PRD.md` and no other file: do not edit or create
`docs/decisions.md` or any other file. A decision you want recorded goes into the PRD itself.

The PRD has these parts:

1. **Summary** — what we are building and for whom.
2. **User stories** — `As a ..., I want ..., so that ...`, each with numbered,
   **testable** acceptance criteria (concrete inputs → expected outputs).
   Number the criteria `US-<story>.<n>` (for example `US-2.3`) and start each
   criterion's line with its id; the orchestrator requires every id that starts
   a line outside "Out of scope" to be claimed by an issue, so do not start any
   other line with one. The build can claim at most $max_criteria criteria in all, and its issues rarely share them evenly, so aim
   for at most $target_criteria: write fewer, wider criteria (each still checkable) and never drop a requirement of the brief to stay under that. Each must be
   checkable from outside the process: an exact command, its input, and the
   expected exit code and output.
3. **Interface** — exact CLI commands / HTTP routes / public API, with examples.
4. **Architecture** — modules and their responsibilities (prefer a few deep
   modules with small interfaces), data model, file layout.
5. **Testing strategy** — what is tested how; the single command that runs all tests.
6. **Out of scope** — copied from decisions.

Stay within the MVP scope from `docs/decisions.md`.

Where the brief says that a list or a rule is complete (`nothing else`, `only`, `exactly these`), add nothing to it: no further check, refusal, state or limit. An
invariant, limit or check of the PRD's own design may never make the product refuse input the brief accepts or accept input the brief refuses: design the product
so that the brief's rules hold, not the other way round.

An invariant of the data model that an output rule of the brief depends on (the order a list is printed in, a uniqueness a count or a lookup relies on, a normal
form) is something the product makes true, not something it may assume. For each one, go through the ways data comes into the product that can carry input which
breaks it: a command, an import, a file the user supplies. Where the brief or `docs/decisions.md` refuses that input, the refusal must be a criterion (an exact
input and the error it gives). Where the input is accepted, the PRD must say in its data model (Architecture) whether the product puts the data into that form
on the way in or produces the brief's output form on the way out, and must have an acceptance criterion that feeds the data through that way in a form that
breaks the invariant (out of order, duplicated, not normalised) and expects the output the brief asks for. A way that cannot carry such input (the product
assigns the value itself) needs nothing. The invariant may never make the product refuse input the brief accepts.

Plan review feedback to address (if any):

$feedback

Return a 2–3 sentence summary of the PRD (or of what you changed).
