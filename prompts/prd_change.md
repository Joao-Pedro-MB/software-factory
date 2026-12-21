# Step: PRD for a change

The request is in `docs/IDEA.md`. The project it applies to already exists: read `docs/SURVEY.md` (how it is
laid out, tested and run, and what its interface is), then the code the request touches.$base_prd Write (or
revise) `docs/PRD.md`: the destination for THIS change only. It does not describe the project, and it asks for
nothing the request does not.

This step changes `docs/PRD.md` and no other file: do not edit or create any other file under `docs/`, or anywhere else. A decision you want recorded goes into the PRD itself.

The file starts with these two lines, in this order, before anything else:

    Kind: feature
    Changes: $changes_form

- `Kind` is `feature` (new behaviour), `fix` (behaviour that is wrong today becomes right), `refactor`
  (structure changes, behaviour does not) or `chore` (configuration, a dependency version, CI, a Dockerfile or
  documentation such as a README: there is no behaviour of the program for a test to show). Choose `chore` only when
  no source code file needs to change; a change that alters what the program does is a `feature` or a `fix`, whatever
  files it touches.
- `Changes`: $changes_rule

A `Changes:` entry is justified only when, after the change, what an earlier criterion says would be false or would have to be
reworded. Adding an option, a command or an output that leaves the existing behaviour as it is when the new thing is not used
alters nothing: write `Changes: none`, even though the new criteria sit beside old ones. Example: adding a `--sku` filter to
two commands that print what they printed before when it is not given is `Changes: none`; changing a default or an output
format that an earlier criterion states is `Changes:` and that criterion's id (a short name in a project with no ids).

Then:

1. **Summary**: what changes and why, in two or three sentences.
2. **Acceptance criteria**: only the new or changed behaviour. Number them `US-<story>.<n>` from story
   $first_story on (the lower numbers belong to the project) and start each criterion's line with its id; no
   other line starts with one. The orchestrator requires every id that starts a line outside "Out of scope" to be
   claimed by an issue. Each criterion states behaviour of the program that an outside observer can check by
   running it: an exact command, its input, and the expected exit code and output. "Tests exist", "a test
   module covers X" and "the suite passes" are not criteria: the factory requires tests for every issue and
   runs the project's test suite itself. At most $max_criteria in
   all; aim for at most $target_criteria, fewer and wider rather than more, and never drop a requirement of the
   request. A criterion states something that is not true of the project today; behaviour that is already true and must stay is not a
   criterion, it belongs with the kept behaviour. Behaviour the project has and the request does not touch is NOT a criterion: the project's own tests
   run on every change and must keep passing. For a `refactor`, a criterion names the structure that must exist
   afterwards (where, in what form); the review checks it against the code. For a `chore`, a criterion names the file and what it must
   say afterwards (the pinned version, the CI step, the base image, the documented sentence); the review checks it against the file.
   Every example (an input with its output) must follow from the fixture and the rules stated in the same PRD: work each
   one out from them, and recompute every example again after any revision, because a changed rule or fixture changes the
   examples that depend on it.
3. **Interface**: the commands, routes or functions this change adds or alters, exact, with examples.
4. **Approach**: the files and modules it touches, following the conventions in `docs/SURVEY.md`.
5. **Out of scope**: what a reader might expect and the request does not ask for.

No criterion and no part of the approach asks for a change to a file this run keeps for itself: `docs/IDEA.md`,
`docs/PRD.md`, `docs/SURVEY.md`, `docs/FACTORY-REPORT.md`, `docs/review-<N>.md`, anything under `issues/` or
`.factory/`. They are the run's working papers, not the project's, and are not delivered. Documentation the
request needs goes in the project's own files (its README, its own docs).
$red_rule$aside_note
Where the request says that a list or a rule is complete (`nothing else`, `only`, `exactly these`), add nothing to it. A check or limit of the PRD's own design may
never make the project refuse input the request accepts or accept input the request refuses.

An invariant of the data model that an output rule of the request depends on (the order a list is printed in, a uniqueness a count or a lookup relies on, a
normal form), and that the change adds or relies on, is something the project makes true, not something it may assume. For each one, go through the ways data
comes into the project after the change that can carry input which breaks it, those the change adds and those the project already has (`docs/SURVEY.md`, the
code the request touches): a command, an import, a file the user supplies. Where the request refuses that input, the refusal must be a criterion; where the
project already refuses it, nothing is needed. Where the input is accepted, the PRD must say in the Approach whether the project puts the data into that form on
the way in or produces the request's output form on the way out, and must have a criterion that feeds the data through that way in a form that breaks the
invariant (out of order, duplicated, not normalised) and expects the output the request asks for. Where the project already establishes it on a way (read the
code), say so in the Approach and add no criterion for that way. The invariant may never make the project refuse input the request accepts.

Plan review feedback to address (if any):

$feedback

Every problem listed must be answered: correct the PRD for each one, or, if the PRD is right, make it say so plainly. A revision that leaves one unanswered is rejected again.

Return a 2-3 sentence summary of the PRD (or of what you changed).
