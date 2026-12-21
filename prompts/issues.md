# Step: issues

Read `docs/PRD.md` and look at the scaffolded code. Break the PRD into at most
$max_issues issues in `issues/`, as **vertical slices (tracer bullets)**: each
issue delivers a thin, end-to-end, user-visible behavior that can be tested on
its own — not a horizontal layer like "write the data model".

Order them so each builds on the previous ones; the first should be the
thinnest possible end-to-end path. Every PRD acceptance criterion must be
covered by some issue, and each issue says which: `covers` lists the criterion
ids (`US-<story>.<n>`, exactly as `docs/PRD.md` numbers them) the issue delivers, at most $max_covers criteria in `covers` for one issue.
The orchestrator checks this. A criterion that no issue (other than a deferred
one) lists, or an id the PRD does not have, fails this step and you are asked
again. Criteria that `docs/PRD.md` lists under "Out of scope" are not claimed.

File name `issues/NNN-short-slug.md` (001, 002, ...), exactly this format:

```markdown
---
id: 001
title: <title>
status: open
covers: [US-1.1, US-1.2]
blocked_by: [001]
---

# <title>

## What
<the behavior, from the user's point of view>

## Interfaces
- Consumes: <what this slice reads from earlier slices or the scaffold, with exact signatures>
- Produces: <what it adds that later slices rely on, with exact signatures>

## Constraints
> <each PRD constraint that applies to this slice, copied word for word>

## Acceptance criteria
- [ ] <concrete, testable criterion: input → expected output>

## Notes
<pointers: modules to touch, edge cases, PRD sections>
```

`covers` is one line in the frontmatter, a list in square brackets, ids
separated by commas. Leave it out only if the PRD numbers no criteria.

`blocked_by` lists the issues that must be done before this one can be built,
as the numbers or file names of other issues in `issues/` (`blocked_by: [001, 002]`,
one line, at most 10). Leave the line out when nothing blocks the issue, which is
the usual case for the first slice. The orchestrator works the first open issue
whose blockers are all done; when a blocker is given up on, the issues that
depend on it are blocked without being attempted. An issue never blocks itself
and the blockers never form a cycle: either fails this step and you are asked
again. Declare a blocker only when the slice cannot work without the other one.$stack_kinds

Every issue has an `## Interfaces` section and a `## Constraints` section, because
the session that builds it starts fresh and knows only this file, the PRD and the
code. Interfaces: what the slice consumes and what it produces, as exact
signatures (function names with parameters and return types, endpoints, file
formats, CLI flags); write `none` when there are none. Constraints: the PRD's
requirements that bind this slice (limits, formats, error messages, things it must
not do), copied word for word and not paraphrased; write `none` when none apply.

Return a one-line summary per issue.
