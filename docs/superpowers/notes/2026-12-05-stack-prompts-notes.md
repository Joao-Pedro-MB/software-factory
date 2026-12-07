# Notes for the coordinator on `prompts/stack/`, the design reviewer and the data skill

This file is for whoever wires these texts in. No session reads it: the loader must open `prompts/stack/<node>.md` by
name, never glob this directory.

Files: `plugin/agents/design-reviewer.md`, `plugin/skills/data-intensive/SKILL.md`, `prompts/stack/{decide,prd,
plan_review,issues,implement,review}.md`.

## Wiring requirements the texts assume

1. **Appended, by name, only for a build with a stack.** Each block starts with a blank line, as `stacks.prompt_block`
   and `stacks.kind_text` do, and ends with one newline. None contains `$`, so `string.Template` substitution leaves
   them unchanged. None contains `$stack` or `Stack: <name>`, which `StacksOffChangesNothing` looks for.
2. **The data questions are optional, and later steps key on one exact phrase.** `decide.md` asks for the exact line
   `Q: Is this a data-intensive application? → A: yes|no (why)`. `prd.md` and `plan_review.md` make their data items
   depend on the question text `Is this a data-intensive application?`. If that wording changes, change all three.
   Layer assignment and port contracts are always asked for, because the `arch` stage enforces the layout in every case.
3. **The decide block is appended whenever stacks are allowed, not when the run already has a stack.** Without
   `--stack` the stack is chosen inside decide, so `state["stack"]` is empty while decide runs. Append the block whenever
   `$stack_choice` renders non-empty. A decisions file without the data line counts as "no" in both prd and plan_review:
   both are keyed on "answers yes".
4. **The implement block relies on `$stack_guide` above it.** It says "the stack section above names its directory".
   That holds because `$stack_guide` sits in `prompts/implement.md` before the place where the block is appended.
5. **prd and plan_review never see the stack's directory names.** The plan document says "`prompts/prd.md` is given the
   stack's layout", but the hardening document gives `$stack_guide` to scaffold and implement only. The prd block
   therefore names the three layers itself and says "Name modules by layer; the stack fixes the directory names and the
   scaffold step applies them". The scaffold's stack section already says it wins over the steps below it. If you
   would rather give prd the layout lines of `guide.md`, drop that sentence.
6. **BLOCKING: design findings cannot become refactor issues yet.** The review block tells the reviewer to start the
   title of a behaviour-preserving design finding with `Design:`. The REVIEW schema in `factory/nodes.py` has no `kind`
   field, so the title prefix is the only way to mark these findings. `nodes.review` must turn that prefix into
   `kind: refactor`. Since commit 78767a9 it writes:

   > `+ ("kind: fix\n" if state.get("stack") else "")   # what a review finding is: a defect, so its test must fail first`

   With `kind: fix`, a pure refactor fails the red check's step 3 on every attempt: "no test was added or changed: write
   the failing test first". The alternative is a `kind` enum field in the REVIEW finding schema; then the review block's
   sentence about `Design:` changes to "set `kind: refactor`".
7. **BLOCKING: the generated acceptance criterion contradicts a refactor.** The same function appends, to every issue it
   makes from a finding:

   > `- The problem above is fixed and covered by a test that would have caught it.`

   The review block makes the reviewer put this sentence into `detail`: "Behaviour does not change: existing tests stay
   green through every step and no behaviour is added." For a `kind: refactor` issue, the criterion should be that
   sentence, or "the problem above is gone and the full test suite is green, unchanged".
8. **Behaviour-changing design findings go through the normal path.** The design reviewer types each finding `refactor`
   or `behaviour`. A `behaviour` finding, such as an invariant that the public API can violate, is reported as a
   Correctness finding with no prefix. Its issue then stays `kind: fix`, and the red check applies to it.
9. **Subdirectory hazards.**
   - `variants.py` checks a variant's `prompts_dir` with `(ROOT / "prompts").glob("*.md")`, which is not recursive. A
     variant without `stack/` passes the check. The loader must then either fall back to the factory's `prompts/stack/`
     or refuse the variant.
   - `proposals.py` accepts only `prompts/<name>.md` (`len(parts) == 2`), so `factory propose` cannot target these
     blocks.
10. **Stale manifest text.** `plugin/.claude-plugin/plugin.json` `description` lists the skills and agents by name and
   now omits `data-intensive` and `design-reviewer`.

Snapshot: written against these working-tree blobs (`git hash-object`): `prompts/issues.md` 00b3c00 (committed in 78767a9, has
`$stack_kinds`), `prompts/implement.md` 2c2a8e9, `prompts/review.md` a6dd1b7, `prompts/prd.md` 57dd160,
`prompts/decide.md` 9a4aa8a, `prompts/plan_review.md` 6a286ed, `factory/nodes.py` 12e0baf, `stacks/python/guide.md`
caa0b75, `stacks/go/guide.md` bc576e5. There is no Kotlin guide yet. Re-read the blocks against these files if they
changed.

## Sources, per deliverable

Every text was written for this repository; nothing was copied as text. The research notes are abbreviated S
(`research_notes/Quality gates for Kotlin Go Python/static_and_structural_gates.md`) and D (`.../data_intensive_and_
agentic_tdd.md`). Book references marked "(memory)" were not re-read for this task.

### `plugin/agents/design-reviewer.md`

- **Which questions it asks.** S §8 table, "What static gates cannot check":
  - SRP: size is not "one reason to change".
  - OCP: no proxy.
  - LSP: behavioural substitutability is semantic.
  - ISP: whether clients use only what they need is not measured.
  - DIP: "an interface mirroring a single concrete class passes".
  - Patterns: misuse, over-engineering, missing abstraction.
- **Closed questions, `not applicable` as an answer, evidence for each.** S §8, "How to make an LLM design judge more
  reliable", items 2, 3 and 5.
- **Cap, "no finding" as an acceptable answer, the abstraction-justification rule, and tools limited to Read, Grep and
  Glob.** D B4, Anthropic best practices: a reviewer asked to find problems "will always find something. If you fix
  every finding, you end up with extra abstraction layers and tests for cases that can't happen"; give a reviewer
  `Read, Grep, Glob` so the limit is enforced, not requested.
- **Fixed severity rules instead of adjectives.** D B4 (over-rejection by LLM judges, Jin and Chen arXiv 2508.12358;
  sycophancy, Sharma et al. arXiv 2310.13548) and the task brief.
- **Q3 counts test fakes as implementations of a port.** D A3, Software Engineering at Google ch. 13: "a fake should
  maintain fidelity to the API contracts of the real implementation"; fakes need contract tests run against both the
  fake and the real implementation.
- **Q5 and Q7: ports in domain terms, consumer-side interfaces, no interface "for mocking".** D A4 (Percival and
  Gregory: Repository, Service Layer, Unit of Work; Go Code Review Comments on interfaces; PEP 544 Protocols).
- **Q6 and Q7 smell names.** "Primitive obsession", "speculative generality" and "middle man" (pass-through layers)
  are Fowler, *Refactoring* 2nd ed. (2018), ch. 3 (memory).
- **Q7 pattern names.** Strategy, Adapter and Factory Method from Gamma et al. (1994); Repository, Unit of Work and
  Service Layer from Fowler, *Patterns of Enterprise Application Architecture* (2002) (memory).
- **Q1 wording.** "One reason to change" is R. C. Martin, *Agile Software Development* (2002), ch. 8 (memory).
- **Q8.** Kleppmann, *Designing Data-Intensive Applications* 1st ed. (2017) (memory): ch. 7 transactions and atomicity;
  ch. 11–12 idempotence and deterministic derived data. D A4 notes that the 2nd edition's chapter coverage could not be
  verified.

### `plugin/skills/data-intensive/SKILL.md`

- **Rule 1, parse at the boundary.** D A1, row "Schema / data contract"; A2 "Kotlin types" (make invalid states
  unrepresentable).
- **Rule 2, idempotent writes.** D A1, row "Idempotency, exactly-once effects" ("run the handler N times with the same
  input ... assert final state equals single application").
- **Rule 3, real store.**
  - D A1, row "Transactional integrity" ("Needs a real engine").
  - D A3: SWE at Google on fidelity and contract tests against both fake and real; Fowler, "Mocks Aren't Stubs" ("use
    real objects if possible"); Percival and Gregory ("We avoid using mocks").
- **Rule 4, property tests.**
  - D A2: Hypothesis and rapid; agent-written property tests found real bugs (arXiv 2510.09907).
  - D B3, Kiro: "a weak property can pass while the real behavior is still incorrect", hence "a property that restates
    the implementation proves nothing".
  - Kinds of property: Scott Wlaschin, "Choosing properties for property-based testing" (fsharpforfunandprofit.com,
    2014: round trip, invariants, idempotence, "different paths, same destination", test oracle) (memory).
  - "Keep the number of examples": the brief, and D B1 (test tampering).
- **Rule 5, boundary values.** D A1, rows "Boundary values" and "Malformed and late data".
- **Rule 6, migrations.** D A2, "Migration-test recipe", steps 1 and 2. Steps 3 to 5 are left out (below).
- **Rule 7, one transaction owner, only for multi-write atomic use cases.** D A4, Unit of Work (Percival and Gregory ch. 5); D A3b, "Test isolation" (rollback
  per test cannot test commit behaviour).
- **Rule 8, bounded memory.** DDIA 1st ed. ch. 10–11, batch and stream processing (memory). The one-shot-iterator test
  is my own.
- **Rule 9, deterministic output.** DDIA ch. 12, deterministic derived data (memory). Go map iteration order is
  randomised: Go spec and blog "Go maps in action" (memory).
- **Rule 10, bad records counted.** D A1, row "Reconciliation / invariants" ("row counts in = out + rejected").

### `prompts/stack/*.md`

- **All six blocks.** The plan document `docs/superpowers/plans/2026-12-05-stacks-and-staged-gates.md`, sections "Design
  quality" and "Data-intensive applications".
- **decide.md**
  - The "embedded store by default" rule: D A3 (embedded options; SQLite is faithful only if production is SQLite) and
    the stack guides (SQLite).
  - "Write `none` unless the idea asks for a budget": D A1, row "Performance budget" (tooling unverified), and the brief.
- **prd.md**
  - Test strategy by layer: D A4, "Testability payoff" column (in-memory fake for service tests, contract test against
    the real DB).
  - Invariants as checkable statements: S §8, item 2 (closed, checkable questions), applied to the plan.
- **plan_review.md**
  - Closed questions answered yes, no or not applicable, each "no" quoting the PRD line: S §8, items 2 and 3.
- **issues.md**
  - First slice through the real store: D B6 and the existing `prompts/issues.md` (tracer bullets).
  - "A port method that no criterion of the slice calls belongs to a later slice": derived from D B4 (no speculative
    abstraction).
- **implement.md**
  - Change the design, never the rule: the plan's "Design quality" section (spec-conflict exit) and D A4 (OpenAI harness
    engineering: lint messages that inject remediation instructions).
- **review.md**
  - Verify each subagent finding at its `file:line`: S §8, item 3.
  - Fixed severity: D B4.

## Provenance

No passage was copied from an external source, so `plugin/PROVENANCE.md` needs no upstream row and no licence notice.
It needs one line saying the two new plugin files were written for this repository. The simplest way is to extend its
last row:

> `| `skills/untrusted-sources/SKILL.md`, `skills/data-intensive/SKILL.md`, `agents/spec-checker.md`,
> `agents/bug-hunter.md`, `agents/design-reviewer.md` | Written for this repository | n/a | n/a | n/a |`

Ideas and pattern names were drawn from the sources above. They are names and concepts, not text.

## Left out on purpose

- **Mutation testing, Pact, buf or oasdiff contract checks, Great Expectations, dbt.** No stack installs them and no
  gate stage runs them. Asking an implementer for them would add dependencies that the release-age cut-off and the
  offline gate make fragile.
- **Model-based and stateful property tests** (Hypothesis `RuleBasedStateMachine`, rapid state machines). Rule 4's
  "agreement with a simple model" covers the idea; the API is the stack guide's business.
- **Migration recipe steps 3 to 5** (schema diff against the model, up/down/up, data-rewrite fixtures). They need tools
  or down-migrations that the stacks do not ship, and they cost more than an MVP-sized build repays.
- **Performance tests with wall-clock thresholds.** D A1 says count budgets, not wall clock, and its tooling is
  unverified. The skill asks for bounded memory through batching tests only; any budget is a PRD criterion.
- **Outbox, CQRS, event sourcing, message bus.** They are absent from the reviewer's pattern list because naming them
  invites ceremony in single-process MVPs. The reviewer can still ask for a missing pattern under Q7.
- **Operability checks** (D A5: structured logging, config validation, graceful shutdown). These were not in the brief,
  and part of them is already lint (`print` is refused).
- **Go "accept interfaces, return structs" and "small consumer-side interfaces".** Not stated, because the fixed
  layout already puts ports in `internal/app`, the consumer. Q4 and Q5 catch a producer-side interface that leaks
  adapter types.
- **Kotlin examples** (sealed types, data classes, constructor injection). There is no Kotlin stack or guide yet. The
  only Kotlin token in the texts is `when` in Q2. Add examples when the Kotlin guide exists.
- **Orchestrator-side judge reliability** (S §8 items 3, 4 and 6): checking each finding's quoted snippet against
  `file:line` mechanically, N independent runs keeping findings that k of them report, order randomisation. The review
  block asks the main reviewer to open each `file:line`. The mechanical check would be cheap in `nodes.review`, and I
  recommend it.
- **A test that two implementations of a port pass the same contract tests.** It is in the prd block (testing
  strategy) and skill rule 3, but no gate checks it.

## Conflicts with existing texts (quote, then mine)

1. **`factory/nodes.py` `review`, commit 78767a9:**
   - Existing: `+ ("kind: fix\n" if state.get("stack") else "")` and `- The problem above is fixed and covered by a test
     that would have caught it.`
   - Mine (review block): "start `title` with `Design:` ... The orchestrator files it as a refactoring issue."
   - Blocking: see wiring items 6 and 7.
2. **`stacks/python/guide.md` and `stacks/go/guide.md`, "Testing a data-intensive application in this stack":**
   - Existing: "a malformed row among good ones (reported with its line, the rest still stored)" and "Rejected rows are
     returned or reported, never silently dropped". This is one fixed policy: quarantine and continue.
   - Mine: decide asks "rejected, quarantined, or does it end the run"; skill rule 10 says "as the PRD's failure-mode
     criteria say"; the skill's preamble says "the PRD wins over any default here or in the guide".
   - Suggestion: the guides add "unless the PRD says otherwise".
   - The same guide section also restates skill rules 1 to 5: real store, property tests against a reference model,
     run-twice idempotency, boundary values, validate at the boundary.
   - Suggestion: trim the guides to the language-specific parts the skill cannot know (`:memory:` with
     `SetMaxOpenConns(1)`, Hypothesis `deadline=None`, rapid, the gosec `*Context` gap, closing connections). That
     keeps one source of truth for the method.
3. **`prompts/review.md`:**
   - Existing: "Do not report style, naming, or what a linter would catch."
   - Mine: "For a design question that no gate stage decides, this item replaces 'do not report ... what a linter would
     catch'".
   - Intended and scoped.
   - Existing: "`major` = a real bug a user will hit". Mine admits a design `major` with no user-visible bug. Intended:
     the brief asks for it.
4. **`prompts/plan_review.md`:**
   - Existing: "Reject (`approved: false`) only for problems that would make the build fail or miss the idea" and "Do
     not reject for style or nice-to-haves".
   - Mine: "A no is a required revision even where the build would not fail without it".
   - Intended, and limited to the six questions.
5. **`prompts/prd.md`:**
   - Existing: Architecture lists "file layout".
   - Mine: "Name modules by layer; the stack fixes the directory names". Not a contradiction, but the PRD's file layout
     would otherwise guess paths. See wiring item 5.
6. **`plugin/agents/shortcut-hunter.md`:**
   - Existing: it reports `NotImplementedError` stubs.
   - Mine: design-reviewer Q4 reports a port method an implementation "cannot honour (raises 'not supported')".
   - The same line can come back from both. The main reviewer merges them. Not a contradiction.
7. **`plugin/skills/tdd/SKILL.md`:**
   - Existing: "Do not mock the thing under test ... assert on what was sent".
   - Mine: skill rule 3 "Use a test double only for a failure the real store cannot be made to produce".
   - Consistent; mine is narrower for stores.

## Tests likely to need an update when these files are wired in (not edited)

In `tests/test_factory.py`:

- `PluginFiles.SKILLS` (line ~1813) gains `data-intensive`, which sorts first.
- `PluginFiles.AGENTS` (line ~1814) gains `design-reviewer`, after `bug-hunter`.
- `test_no_skill_or_agent_text_has_a_human_gate`: `self.assertEqual(len(files), 7)` becomes 9.
- `EXPECTED_SKILLS` and `EXPECTED_AGENTS` (line ~9648) gain `factory:data-intensive` and `factory:design-reviewer`, for
  `test_the_plugin_directory_names_what_is_expected`.
- `RECORDED_INIT` (line ~9640) is a recorded `claude` start-up report. Once the expected lists grow,
  `test_a_complete_report_with_no_marker_has_no_problem` fails unless the fixture lists the new names (re-record, or
  edit by hand and say so in its comment).
- `test_provenance_mentions_every_adapted_file`: passes unchanged. If the PROVENANCE line above is added, consider
  asserting the new names too.
- `test_prompts_name_the_skill_they_need`: passes unchanged. Worth adding: the review block names
  `factory:design-reviewer`, and the implement block names `factory:data-intensive`.
- These pass already and should keep passing:
  - `test_every_skill_has_portable_frontmatter` (description 238 characters and starts "Use when"; 89 lines, cap 100;
    keys `name` and `description` only).
  - `test_agents_are_read_only` (`model: inherit`; tools Read, Grep, Glob).
- `test_manifest` pins `version` "0.2.0". It changes only if the plugin version is bumped for the new files.
- `PROMPTS_BEFORE_STACKS` digests read top-level `prompts/<name>.md` only: unaffected.
- `StacksOffChangesNothing.test_a_whole_run_renders_every_prompt_with_no_trace_of_a_stack`: passes as long as the
  blocks are appended only for a build with a stack. A new test should assert that they are absent without a stack and
  present with one.
- The `factory selfcheck` command computes the expected names from the plugin directory. A live self-check therefore
  expects the two new names as soon as the files exist, wired or not.
