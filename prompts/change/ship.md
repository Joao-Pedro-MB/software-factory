# Step: merge request text

The change is implemented, reviewed and green. Write `.factory/merge-request.md`:
the title and the description of the draft merge request that the orchestrator
will open for the project's maintainers. Write nothing else and change no other
file.

Read `docs/IDEA.md`, `docs/PRD.md`, the "Change conventions" of
`.factory/project.md`, the status of each work item in `issues/`, and the change
itself: `git diff $baseline..HEAD`. In that diff ignore `docs/IDEA.md`,
`docs/PRD.md`, `docs/review-N.md`, `docs/FACTORY-REPORT.md`, `issues/` and
`.factory/`: they are the factory's own files and are not in the merge request.

The file has exactly this form:

- Line 1: the title. One line, at most 100 characters, in the form this project
  uses for pull request titles or commit subjects (see `.factory/project.md`
  and `git log --oneline -20`); where it has none, a plain imperative sentence
  without a final period. It is also the subject of the single commit the
  request holds. Do not write "Draft": the orchestrator marks the request.
- Line 2: empty.
- From line 3: the description, in Markdown, at most 60 lines. Use the project's
  own pull request template when it has one (`.github/PULL_REQUEST_TEMPLATE.md`,
  `.github/pull_request_template.md`, `.gitlab/merge_request_templates/`), and
  fill in only what you can show. Otherwise use these headings:
  - `## What` — what changes for a user of the project, in two to five sentences.
  - `## How` — the approach and the main files; what a reviewer should read first.
  - `## Tests` — the tests added or changed, and what each group checks.
  - `## Notes` — assumptions made where the issue was unclear, anything the
    issue asked for that is not done, and why.

Say only what the diff shows. Do not write that tests pass or that checks ran:
the orchestrator adds the facts it verified itself below your text. Do not
mention the factory's files, its work items (`issues/001-...`) or criterion ids
(`US-1.2`): the maintainers cannot see them. Refer to the tracker issue as
`$issue_label`. No greeting, no sign-off, no emoji unless the project's own
history uses them.

Return a one-line summary.
