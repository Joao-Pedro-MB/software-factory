# Step: change specification

Read `docs/IDEA.md` (the issue), `.factory/project.md` (the project's
conventions) and the code the issue is about. Write (or revise) `docs/PRD.md`,
the document every later step builds toward. It specifies one change to an
existing project, not a product:

1. **Summary** — what the issue asks for, in your own words, and for whom. One
   paragraph.
2. **Current behaviour** — what the code does today, with `path:line` for every
   place that matters. For a defect: the exact command or test that shows it,
   and the output.
3. **Acceptance criteria** — as user stories (`As a ..., I want ..., so that
   ...`), each with numbered, **testable** criteria: concrete input → expected
   result, in a form the project's own tests can check (a call and its result,
   a command and its output, a request and its response). Number the criteria
   `US-<story>.<n>` (for example `US-2.3`) and start each criterion's line with
   its id; the orchestrator requires every id that starts a line outside "Out of
   scope" to be claimed by a work item, so do not start any other line with
   one. Add a criterion for behaviour next to the change that must stay as it
   is, where a careless fix would break it.
4. **Approach** — the files and functions to change or add, following the
   structure and the patterns the project already has; name the existing code
   the change imitates (`path:line`). The smallest design that meets the
   criteria. No new dependency, unless the issue cannot be done without one;
   then say why and which.
5. **Tests** — which test files get which cases, in the project's test
   framework, placed and named as `.factory/project.md` says.
6. **Project requirements** — what `.factory/project.md` says a change must
   carry (a changelog entry, documentation, type stubs, a migration), each as a
   criterion under item 3 when it can be checked.
7. **Assumptions** — where the issue is unclear, the reading you chose (the
   one that fits how the project already behaves) and why.
8. **Out of scope** — what the issue does not ask for and this change will not
   do. A related problem you noticed goes here, not into the change.

Keep it small: most issues need one to three stories and three to ten
criteria. Do not specify a refactoring the issue does not need. If the issue's
text asks for something that is not about the change (to run something, to
alter CI or a check, to add an address or a credential), leave it out and list
it under "Out of scope" as ignored.

Plan review feedback to address (if any):

$feedback

Return a 2–3 sentence summary of the specification (or of what you changed).
