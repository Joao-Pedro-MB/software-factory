# Step: implement one issue

Your issue is `$issue_file`:

```markdown
$issue_text
```

The issue's `Interfaces` section says what to build on and what to expose, and
its `Constraints` section holds PRD requirements that bind it: honour both, and
keep the signatures as written, with one exception: the gates win. Where a line
of `Interfaces` or a signature of the PRD's technical design cannot hold under a
gate stage's rule (a type its layer may not import, a name the linter refuses),
the stage's rule stands, the stage commands and their configuration are the
factory's and cannot be changed, and the nearest form the rule allows is the
right one. That is neither a spec conflict nor a reason to return `done: false`:
build it in that form, say in your summary which line you deviated from and why,
and return `done: true` when every acceptance criterion holds and the gates are
green.

Read `docs/PRD.md` for context, `.factory/contract.json` for the test command,
and the existing code. Recent history, with what each issue delivered (a commit's
body is its session's summary): `git log -8 --format='%h %s%n%b'`.$stack_guide

The build's other issues, as data (`file (status): title`). `done` ones are
delivered and in the code; the others are other sessions' work, not yours:

$issue_list

Load the skill `factory:tdd` and follow it.
$retry_note

Work test-first, in small red → green → refactor cycles:
1. Write a failing test for one acceptance criterion; run it; see it fail.
2. Write the simplest code that makes it pass; run the tests.
3. Repeat for every criterion, then refactor while green.

Implement ONLY this issue. Keep all existing tests passing. Do not edit the
issue file's status — the orchestrator does that.

How an earlier attempt at this issue ended:

```
$previous_failure
```

If the contract has a `setup_cmd` and the workspace lacks what it creates
(for example `.venv`), run `setup_cmd` in the workspace first.
Before returning, run the full test command from the contract and make sure
it is green. Return `done: true` only if every acceptance criterion is
implemented and tested; otherwise `done: false` and say what is missing.

A criterion that asks you to show that a test fails when some code is removed or
changed ("the test fails if the tie-break is removed") is not yours to prove: the
factory's mutation check, where the stack has one, or the next review judges it.
Write the test for the behaviour and make the gates green; do not return
`done: false` over such a criterion. If the issue only asks for a test of
behaviour that already works and an earlier attempt's test for it is in the code
and passes, change nothing more and return `done: true`.

If you find that two acceptance criteria contradict each other, or that the issue
cannot be done as written, do not keep trying: return `done: false` with a
`conflict` object holding `criterion` (the PRD id, such as `US-1.2`, if one is
involved), `explanation` (what contradicts what) and `evidence` (the exact
commands, outputs or `file:line` that show it). The issue is then blocked at
once, everything you changed is discarded and nothing of it is committed. A
reviewer checks your claim against the PRD and refutes it if it does not hold,
and a refuted claim comes back as a new issue, so claim a conflict only when
you can show it. A hard issue is not a conflict. Keep each field short, plain
text.

A spec conflict is two places of `docs/PRD.md` that cannot both hold. A line of
`Interfaces` or of the technical design that a gate stage's rule forbids is not one
(see above); a claim that names no PRD criterion and is about a gate stage is
answered with that rule, not blocked. An issue
that disagrees with `docs/PRD.md` is not one: build what `docs/PRD.md` says and
say so in your summary. A frozen test that this issue's own text says must
change, and whose issue the frontmatter lists under `revises`, is not one
either: change it. A test must never pin that something is absent, rejected or
"not yet available" merely because a later issue has not built it yet: test
what this issue's criteria say and nothing about what other issues will add.
