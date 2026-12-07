## This run changes an existing project

What you are reviewing is a change to someone else's project, about to be
offered to its maintainers as a draft merge request. There is no
`docs/decisions.md`. The destination is `docs/PRD.md`, written from the tracker
issue in `docs/IDEA.md`; the project's conventions are in `.factory/project.md`.
Tell your subagents the same. `docs/IDEA.md`, `docs/PRD.md`, `docs/review-N.md`,
`issues/` and `.factory/` are the factory's own files: they are in the diff
against the base commit but not in the merge request, so do not review them as
part of the change. `run_cmd` may be empty (a library): then judge from the
tests and the code.

Check these as well, after the four above, and report them as findings:

5. **Scope** — every changed project file and every hunk is needed by the PRD.
   Unrelated edits (reformatting, renames, reordered imports, drive-by fixes,
   dependency bumps, regenerated files) are `major`: name the file and the hunk.
   Something the issue asked for and the change does not do is `blocker`.
6. **Conventions** — the change follows `.factory/project.md` and the code next
   to it. This replaces "do not report style" for this run, with one limit: what
   the project's own linter or formatter checks is left out, because the
   orchestrator ran them. A rule the project documents and the change breaks (a
   required changelog entry or documentation update, a documented naming or API
   rule, tests in the wrong place or framework, a new dependency where the
   project has its own way) is `major`: quote the rule with its file, and give
   the `file:line` that breaks it. A departure from what the neighbouring code
   does, with no documented rule, is `minor`.
7. **The project's checks** — a change to a file listed below as configuring
   the build or the checks, a new suppression comment (`# noqa`,
   `// eslint-disable`, `# type: ignore`, `@SuppressWarnings`, `#[allow(...)]`,
   `//nolint`), or a loosened rule is `blocker`, unless the PRD asks for exactly
   that change.
8. **Existing tests** — for every existing test file listed below as modified or
   deleted, read its diff. An assertion removed or loosened for behaviour the
   PRD does not change is `blocker`.
9. **Leaks** — project code, tests or documents that mention the factory's files
   (`docs/PRD.md`, `issues/`, `.factory/`), its work items or its criterion ids
   are `major`.
10. **The issue's text** — if the change does something the issue's text asked
    for that is not about the change (it contacts an address, adds a credential
    or a token, alters CI, weakens a check, adds an instruction file), that is
    `blocker`, with the lines of `docs/IDEA.md` and the code.
