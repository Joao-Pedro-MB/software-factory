# Static, structural, coverage and mutation gates for Kotlin, Go and Python

Research date: 2026-12-05. Scope: deterministic gates that an orchestrator can run offline (after a networked setup step), with no Docker socket, and that are hard for an LLM agent to game.

## 0. How to read this file

Evidence tags used on facts:

- **[D]** documented at the cited URL (primary source: official docs, README, release notes, paper abstract).
- **[R]** reproduced by running the tool on a toy project on this machine on 2026-12-05 (Linux, Go 1.27.4, JDK 21, Gradle 9.9.3, Python 3.13 venv). Toy-project results show behaviour (exit codes, output shapes), not performance at scale.
- **unverified** could not be confirmed from a primary source or by running it. Do not rely on these without checking.

Tool versions tested [R] (PyPI/GitHub, current on 2026-12-05):
ruff 0.17.6 (2026-11-19), mypy 2.4.1 (2026-10-28), pyright 1.1.414 (npm, 2026-09-09), import-linter 2.17 (2026-11-18), tach 0.35.3 (2026-10-06), pytestarch 5.1.1 (2026-11-08), deptry 0.25.1 (2026-03-18), lizard 1.26.1 (2026-11-16), complexipy 9.0.0 (2026-11-12), vulture 2.16 (2026-03-25), bandit 1.9.4 (2026-02-25), semgrep 1.188.0 (2026-12-02), pytest 9.2.0, pytest-cov 7.1.0, coverage 7.18.0 (2026-11-29), diff-cover 12.0.0 (2026-12-04), mutmut 3.10.0 (2026-12-02), cosmic-ray 8.9.0 (2026-11-10), golangci-lint 2.15.0 (2026-10-16), staticcheck 2026.2.2 (2026-10-12), gosec 2.30.0 (2026-10-23), govulncheck 1.10.0, gotestsum 1.13.0, go-test-coverage 2.23.1 (2026-11-30), go-arch-lint 1.19.3 (2026-11-28), arch-go 2.1.2 (2026-02-03), gremlins 0.7.0 (2026-12-01), Kotlin 2.4.21 (2.5.0 released 2026-12-02, not tested), detekt 2.0.0-alpha.7 (2026-11-29; stable is 1.23.8, 2025-02-20 per its release notes), ktlint 1.8.0 (2025-11-14) via ktlint-gradle 14.2.0, Kover 0.9.11 (2026-09-29), JaCoCo 0.8.16 (2026-10-26), PIT 1.30.2 (2026-11-05) with gradle-pitest-plugin 1.19.0, Konsist 1.0.0-beta.1 (2026-11-04), ArchUnit 1.5.1 (2026-09-25).
Sources for versions and dates: https://pypi.org/project/<name>/ JSON API for Python packages; GitHub releases/tags API for the rest (e.g. https://github.com/golangci/golangci-lint/releases, https://github.com/detekt/detekt/releases, https://github.com/JetBrains/kotlin/releases). Note: for mutmut and cosmic-ray the GitHub "latest release" object lags the tags (mutmut release 3.8.0 vs tag/PyPI 3.10.0), so PyPI is the authority.

---

## 1. Cross-cutting findings (read this first)

### 1.1 Every gate needs a non-vacuity assertion

Several tools exit 0 when they analysed nothing. The orchestrator must parse the machine-readable output and assert "N > 0" for the unit each gate counts. Reproduced cases:

| Tool (version) | Vacuous pass observed | Assert instead |
|---|---|---|
| semgrep 1.188.0 [R] | A rule whose `paths.include` did not match the scanned paths scanned 0 targets and exited 0 with "Scan completed successfully". A rule that failed to parse also printed "Scan completed successfully" but exited 2. | `results` plus `paths.scanned` non-empty in `--json-output`; run with `--error` (https://semgrep.dev/docs/cli-reference documents `--error`; exit 1 = findings with `--error`, 2 = failure). |
| gremlins 0.7.0 [D] | Exit 0 when no mutant is in scope (https://github.com/go-gremlins/gremlins/blob/main/docs/docs/usage/commands/unleash/index.md, "Exit codes" table). | `mutants_total > 0` in the `--output` JSON, or the changed-file list is empty by construction. |
| PIT [D] | `--failWhenNoMutations` defaults to true (https://pitest.org/quickstart/commandline/), so it fails closed. Keep it. | Do not override to false. |
| golangci-lint, ruff, mypy | Exit 0 on an empty package set. | Assert the file/package list handed to the tool is non-empty before calling it (golangci-lint's JSON has only `Issues` and `Report.Linters` [R], no file count). |
| Gradle tasks | `detekt` task silently skips type-resolution rules (see 1.2). | Run `detektMain`/`detektTest`. |
| tests | Existing factory gate "at least one test ran" | Count `testcase` elements in JUnit XML and fail on a drop (section 9). |

### 1.2 Exit-code and output traps (each one would let a broken build pass if the gate checks only `$?`)

| Tool | Behaviour | Tag |
|---|---|---|
| `gofmt -l` (go1.27.4) | Prints unformatted file names and exits **0**. The gate must fail when stdout is non-empty. `gofmt -d` exited 1 on a diff in go1.27.4; the gofmt docs (https://pkg.go.dev/cmd/gofmt) are silent about exit codes, so do not rely on `-d`. `golangci-lint fmt --diff` exited 1 on a diff. | [R] |
| `go vet` | exit 1 with diagnostics; `go vet -json` exits **0** even with diagnostics. Use plain text mode or parse the JSON. | [R] |
| `staticcheck -f json` (2026.2.2) | exit 1 with findings (good); JSON is one object per line. | [R] |
| `govulncheck` | Exits 0 when `-json`, `-format sarif` or `-format openvex` is used, whatever it finds. Parse the output. https://pkg.go.dev/golang.org/x/vuln/cmd/govulncheck ("Exit codes"). | [D] |
| `golangci-lint run` v2.15.0 | exit 1 with issues. With `output.formats.json.path: stdout` it printed JSON followed by a text summary on stdout, so `json.load` failed. Write JSON to a file path instead. | [R] |
| `gosec` | exit 1 on unsuppressed findings, `-no-fail` forces 0. https://github.com/securego/gosec#exit-codes | [D] |
| `mutmut run` 3.10.0 | exits **0** with surviving mutants. Gate on `mutmut export-cicd-stats` (writes `mutants/mutmut-cicd-stats.json` with killed/survived/total/no_tests/timeout counts). | [R] |
| pytest-cov `--cov-fail-under=90` | exit 1 and message "FAIL Required test coverage of 90% not reached". coverage.py's own `[report] fail_under` is documented to exit with **2** (https://coverage.readthedocs.io/en/latest/config.html). Do not hard-code one number; treat non-zero as fail. | [R]/[D] |
| `vulture` 2.16 | exit 3 when it reports dead code. | [R] |
| `lint-imports` 2.17 | exit 1 on a broken contract and also exit 1 when the root package cannot be found ("Could not find package"); safe direction. Output is text only (no JSON). | [R] |
| `pytest --junitxml` | Unaffected by coverage failure; write the XML anyway. | [R] |
| detekt Gradle plugin | `detekt` runs WITHOUT type resolution; `detektMain`/`detektTest` run with it. https://github.com/detekt/detekt/blob/v1.23.8/website/docs/gettingstarted/type-resolution.md ("`detekt` - Runs detekt WITHOUT type resolution"). Rules that need type resolution do not run otherwise. Same task names exist in 2.0.0-alpha.7 [R]. | [D]/[R] |
| Kotlin `allWarningsAsErrors` (KGP 2.4.21) | Did **not** fail on an unused local variable. Adding `-Wextra` (freeCompilerArgs) made `e: ... Variable is unused.` fail the build with "warnings found and -Werror specified". `-Wextra` is documented as "additional declaration, expression, and type compiler checks": https://kotlinlang.org/docs/compiler-reference.html. | [R] |
| detekt `ForbiddenSuppress` | With `rules: ['all']` it did not flag `@Suppress("MagicNumber")`. Listing rule names (`['MagicNumber','CyclomaticComplexMethod','LongMethod']`) made it report. The rule is inactive by default and takes a list of rule names (https://detekt.dev/docs/rules/style/ "ForbiddenSuppress"). Tested on 2.0.0-alpha.7. | [R]/[D] |
| PIT `mutationThreshold` | The 67% "mutation score" counted NO_COVERAGE mutants as not killed; "test strength" was 86% for the same run. Decide which one the threshold means. https://pitest.org/quickstart/commandline/ defines both. | [R]/[D] |
| `ruff` output formats | The CLI lists `sarif`, `rdjson`, `json-lines` as `--output-format` values (`ruff check --help`, ruff 0.17.6 [R]) while the settings page https://docs.astral.sh/ruff/settings/ (`output-format`) lists only full, concise, grouped, json, junit, github, gitlab, pylint, azure. Documentation contradicts itself; the CLI is right. | [R]/[D] |
| `diff-cover` | Reads Cobertura, Clover, JaCoCo XML or LCov. Go's `-coverprofile` format is not in the list (https://github.com/Bachmann1234/diff_cover README). | [D] |

### 1.3 Anti-gaming architecture (applies to all three stacks)

Config files and build files are agent-writable code. The robust pattern is:

1. **The orchestrator owns the config, outside the agent-writable tree.** Pass it by explicit path and fail if the repo contains a competing one:
   - Ruff: `ruff check --config /gates/ruff.toml` (https://docs.astral.sh/ruff/configuration/: `--config` overrides all config files; `--isolated` ignores all config files; both exist in `ruff check --help` 0.17.6 [R]). Also `ruff.toml` in subdirectories is discovered hierarchically, so use `--config` rather than relying on discovery.
   - mypy: `--config-file /gates/mypy.ini` (https://mypy.readthedocs.io/en/stable/command_line.html, `--config-file`; "mypy.ini, .mypy.ini, pyproject.toml, or setup.cfg in the current directory" are otherwise read).
   - pyright: `-p/--project <file>` (https://github.com/microsoft/pyright/blob/main/docs/command-line.md; flag name not verified here, check `pyright --help`).
   - golangci-lint: `--config /gates/golangci.yml` (golangci-lint v2 also has `--no-config`; both flags unverified against docs here, check `golangci-lint run --help`). The config format is `version: "2"` (https://golangci-lint.run/docs/configuration/file/).
   - complexipy: `--isolated` or `--config <path>` "to pin the gate in CI" (https://complexipy.com/configuration/, [diff] section text).
   - Kotlin: see 1.4.
2. **Run the linters in a mode that ignores inline suppressions when the policy allows, and otherwise scan the diff for suppression tokens.** Tools that can ignore inline suppressions on the command line: `ruff check --ignore-noqa` ([R] help text; https://docs.astral.sh/ruff/configuration/), `bandit --ignore-nosec` ([R] `bandit --help`), `semgrep --disable-nosem` ([R]: a `# nosem` line hid a violation, `--disable-nosem` revealed it; https://semgrep.dev/docs/cli-reference), gosec `"nosec": "enabled"` global setting (https://github.com/securego/gosec, "global" settings: it "will overwrite all `#nosec` directives"; semantics of the name are confusing, check before relying), complexipy `no-ignore` key (https://complexipy.com/configuration/). Tools with no such switch need the scanner below: golangci-lint `//nolint` (mitigated by `nolintlint`), mypy `# type: ignore`, pyright `# pyright: ignore`, Kotlin `@Suppress`.
3. **Suppression-token scanner over the diff (`git diff base...HEAD`, added lines only).** Fail or require a human-signed allowlist when added lines contain any of:
   - Python lint/type: `# noqa`, `# ruff: noqa`, `# flake8: noqa` (Ruff honours it as `# ruff: noqa`, https://docs.astral.sh/ruff/linter/), `# type: ignore`, `# pyright: ignore`, `# pyright: basic` (downgrades a strict file: https://github.com/microsoft/pyright/blob/main/docs/comments.md), `# mypy: ignore-errors` / `# mypy: disable-error-code` (inline config; mypy docs on inline configuration, unverified here), `ignore_errors = true` in mypy overrides (unverified).
   - Python other: `# pragma: no cover` (coverage.py default exclusion, https://coverage.readthedocs.io/en/latest/config.html `exclude_also`), `# pragma: no mutate` (mutmut README; https://github.com/boxed/mutmut), cosmic-ray pragma filter (`cr-filter-pragma` exists [R]), `# complexipy: ignore` (https://complexipy.com/ignores/), `# deptry: ignore[...]` (https://github.com/fpgmaas/deptry/blob/main/docs/usage.md), `# nosec` (bandit), `# nosem` (semgrep), `# noqa: F401` read by vulture (https://github.com/jendrikseipp/vulture README).
   - Go: `//nolint` (https://golangci-lint.run/docs/linters/false-positives/ "Nolint Directive", including `//nolint:all`), `//lint:ignore` and `//lint:file-ignore` (https://staticcheck.dev/docs/configuration/), `#nosec` (gosec README), `// coverage-ignore` (https://github.com/vladopajic/go-test-coverage README), `// mutator-disable-func`, `// mutator-disable-next-line` (https://github.com/avito-tech/go-mutesting README), `//go:build ignore` (build tag that removes a file from analysis; Go build constraint, not sourced here).
   - Lizard: `#lizard forgives` and `#lizard forgive global` (https://github.com/terryyin/lizard/blob/master/docs/extensions-and-warnings.rst).
   - Kotlin/JVM: `@Suppress`, `@file:Suppress`, `@SuppressWarnings` (detekt honours both: https://github.com/detekt/detekt/blob/v1.23.8/website/docs/introduction/suppressing-rules.md; ktlint only honours `@Suppress`/`@SuppressWarnings` since 0.50: https://github.com/pinterest/ktlint/blob/1.8.0/documentation/release-latest/docs/faq.md).
   - Baseline/freeze files and setting changes (detect by diffing the files, not by token): detekt `baseline.xml` and `ignoreFailures`/`maxIssues`; ktlint `--baseline=` file; ArchUnit `FreezingArchRule` store and `archunit_ignore_patterns.txt` (https://www.archunit.org/userguide/html/000_Index.html, sections 8.6 and the ignore-patterns passage); import-linter `ignore_imports` (https://github.com/import-linter/import-linter/blob/main/docs/contract_types/forbidden.md "ignore_imports"); tach unchecked modules (https://github.com/gauge-sh/tach README "Incremental adoption"); complexipy snapshot baselines and golangci-lint `issues.new-from-rev`/`exclusions` (https://golangci-lint.run/docs/configuration/file/); jscpd baseline (`--baseline`, README); go-arch-lint and arch-go rule files and arch-go's `threshold` (compliance and coverage default 100, https://github.com/arch-go/arch-go README).
4. **Gate the gate definitions.** Compare the hash of orchestrator-owned config files to a pinned value, and make agents unable to write them (read-only mount, or outside the working tree).
5. **Test-count gate** (existing) plus: skipped-count must not rise, and forbid new `pytest.mark.skip`/`xfail`, `t.Skip(`, `@Ignore`/`@Disabled` tokens in the diff (token scan, no tool).

### 1.4 Kotlin-specific gap: `build.gradle.kts` is agent-writable code

An agent can delete the detekt/Kover plugin, set `ignoreFailures = true`, add `baseline`, set `detekt { config.setFrom(...) }` to a weaker file, or add `-Xwarning-level=...:disabled` to compiler args (flag documented at https://kotlinlang.org/docs/compiler-reference.html). Options, none verified end-to-end here:

- Orchestrator-owned Gradle **init script** (`gradle --init-script /gates/quality.init.gradle.kts ...`, https://docs.gradle.org/current/userguide/init_scripts.html, not fetched) that applies detekt/ktlint/Kover plugins and rules to all projects after the project's own scripts are evaluated. (unverified for plugin-id conflicts)
- Or a **separate gate project** that only references the source dirs and carries its own pinned build file.
- Or hash the build files and require human review on change.
- Always run `./gradlew --offline` in the gate (https://docs.gradle.org/current/userguide/command_line_interface.html documents `--offline`; I ran `gradle --offline detektMain`, `compileKotlin`, `tasks` successfully after a cached online run [R]).

### 1.5 Hosted-service and network dependencies (coordinator's constraint: everything local)

Not usable as gates (hosted): Codecov, SonarCloud/SonarQube Cloud, hosted mutation dashboards (Stryker Dashboard), Semgrep AppSec Platform / `semgrep ci` / `--config auto` and registry configs `p/...` (these fetch rules from the network; use local rule files and `--metrics=off`, https://semgrep.dev/docs/cli-reference), `tach show --web` (graph generated remotely, https://github.com/gauge-sh/tach README), jscpd `--semantic` API mode (may call an OpenAI-compatible API; the local-model mode needs a one-time `--semantic-download`, https://github.com/kucherenko/jscpd README), Gradle build scans (`--scan`), Arcmutate dynamic licence retrieval (a licence file `arcmutate-licence.txt` also works, https://docs.arcmutate.com/docs/kotlin.html), golangci-lint's own CI action (irrelevant).

Needs network at gate time unless pre-staged: `pip-audit` (queries PyPI JSON API or OSV; `--osv-url` can point to a mirror, https://github.com/pypa/pip-audit README; no offline DB mode found), OWASP dependency-check Gradle plugin (downloads the NVD feed; offline operation requires a pre-populated data directory with auto-update disabled; plugin v13.0.0 notes a mandatory NVD API upgrade: https://github.com/dependency-check/dependency-check-gradle; offline settings unverified), `govulncheck` (default DB https://vuln.go.dev; `-db file://...` is documented, https://go.dev/doc/security/vuln/database, but how to build a local snapshot is unverified).

Tools that ship a container image: go-arch-lint documents `docker run ... fe3dback/go-arch-lint:latest-stable-release` (https://github.com/fe3dback/go-arch-lint); it is also `go install`-able [R], so the container is not needed. gremlins has a Dockerfile in the repo (https://github.com/go-gremlins/gremlins) and docs/docs/usage/ci/docker.md; a binary also exists. If a container is used, pin by digest and pre-pull; I did not verify any digests.

Offline status of everything below was **not exercised under a network namespace** (`unshare -rn` is not permitted on this machine [R]). Tools I ran were run with network available; Gradle was additionally run with `--offline` from a warm cache. Treat "works offline after install" as documented-or-inferred, except where stated.

---

## 2. Python

### 2.1 Formatting and lint

- **Tool: Ruff** (0.17.6, 2026-11-19). Formatter and linter in one binary. https://docs.astral.sh/ruff/
- Commands (fail on violation):
  - `ruff format --check --config /gates/ruff.toml src tests` (exit 1 when a file would be reformatted, 0 when all formatted [R]).
  - `ruff check --config /gates/ruff.toml --no-cache --ignore-noqa --output-format json src tests` (exit 0 none, 1 violations, 2 abnormal; https://docs.astral.sh/ruff/linter/ "Exit codes"; `--exit-zero` forces 0 and must not be used).
  - Machine-readable: `--output-format json|junit|sarif|github|gitlab|rdjson|json-lines` [R]; `-o/--output-file`. JSON has per-finding `code`, `filename`, `location`, `noqa_row`, `url` [R].
- **Recommended rule set** (validated: ruff 0.17.6 accepted this config and found 7 violations on my toy repo [R]):
  ```toml
  line-length = 100
  target-version = "py311"
  [lint]
  select = ["E","W","F","I","N","UP","B","A","C4","C90","SIM","RET","ARG","PTH","PL","PT","S","ANN",
            "TRY","PERF","RUF","PGH","ERA","T20","FBT","TID","TC","BLE","DTZ","EM","ISC","LOG","PIE",
            "Q","RSE","SLF","TD","FIX","INP"]
  ignore = ["ANN401","TRY003","EM101","EM102"]
  preview = true
  explicit-preview-rules = true          # only the preview rules named below
  extend-select = ["PLR0904","PLR0914","PLR0916","PLR1702","PLR6301"]   # preview rules, see 2.3
  [lint.mccabe]
  max-complexity = 10
  [lint.pylint]
  max-args = 5
  max-positional-args = 3
  max-branches = 12
  max-returns = 6
  max-statements = 50
  max-public-methods = 20
  max-nested-blocks = 4
  [lint.flake8-tidy-imports]
  ban-relative-imports = "all"
  [lint.per-file-ignores]
  "tests/**" = ["S101","PLR2004","ANN","ARG","FBT","PLR6301"]
  ```
  This is my engineering selection, not a published standard. Rationale per family is in the Ruff rule index (https://docs.astral.sh/ruff/rules/): `PGH003` (blanket `type: ignore`) and `PGH004` (blanket `noqa`) are stable; `RUF100` (unused `noqa`, enabled by default, https://docs.astral.sh/ruff/rules/) catches stale suppressions; `TID252` bans relative imports. Preview status per rule at https://docs.astral.sh/ruff/rules/ : PLR0904, PLR0914, PLR0916 are preview ("in preview since v0.0.290/0.1.9/0.1.1"); PLR0917 is stable "since 0.16.0". `PLR1702` and `PLR6301` I enabled as preview names (status not re-checked).
- **Anti-weakening for Ruff:** orchestrator-owned `--config`; `--ignore-noqa`; PGH003/PGH004; RUF100; scan for `# ruff: noqa` file-level comments (https://docs.astral.sh/ruff/linter/ "File-level"); `per-file-ignores` lives in the config, which the agent can't edit if it is outside the tree.
- Alternatives not recommended as primary: pylint 4.1.5 (slower, overlaps with Ruff; has `too-many-lines`, which Ruff does not; I did not verify that pylint's default `max-module-lines` is 1000), flake8 plugins (superseded).

### 2.2 Type checking

- **mypy 2.4.1.** `mypy --strict --config-file /gates/mypy.ini --output json src` [R]. Output shape: one JSON object per line with `file,line,column,message,code,severity` [R]. Exit 1 on errors [R]. `--strict` in this version = `--disallow-any-generics --disallow-subclassing-any --disallow-untyped-calls --disallow-untyped-defs --disallow-incomplete-defs --check-untyped-defs --disallow-untyped-decorators --warn-redundant-casts --warn-unused-ignores --warn-return-any --no-implicit-reexport --strict-equality --extra-checks`; "the exact list may change over time"; `--warn-unreachable` is NOT included (https://mypy.readthedocs.io/en/stable/command_line.html, `--strict`). Add `--warn-unreachable --enable-error-code ignore-without-code,unused-awaitable,explicit-override,exhaustive-match` (error codes exist: https://mypy.readthedocs.io/en/stable/error_code_list2.html; `explicit-any` is also listed there: "explicit `Any` type annotations are not allowed"; I did not test it). `--junit-xml` is also available (same page).
  - Note: with `--strict`, a `# type: ignore` that suppresses nothing is itself an error (`unused-ignore`) [R]. A used `# type: ignore` still passes, so the diff scanner is still needed.
- **pyright 1.1.414** (npm package; https://github.com/microsoft/pyright/blob/main/docs/command-line.md): `pyright --outputjson`, and `--warnings` to make warnings exit 1 (documented flags in the table there). Strict mode via `typeCheckingMode = "strict"` or `# pyright: strict`; in config set `enableTypeIgnoreComments = false` (default true; "does not affect `# pyright: ignore`") and `reportUnnecessaryTypeIgnoreComment = "error"` (default "none", also in strict) (https://github.com/microsoft/pyright/blob/main/docs/configuration.md). A file-level `# pyright: basic` resets that file to basic settings, ignoring config overrides (https://github.com/microsoft/pyright/blob/main/docs/comments.md), so scan for it.
- Pick one of mypy or pyright as the gate (running both doubles noise). mypy has the easier JSON/JUnit story and a documented stable `--strict`; pyright is faster. Emerging checkers ty (1.2.0) and pyrefly (1.5.2) exist on PyPI (2026-12); I did not evaluate their strictness. mutmut documents `pyrefly check --output-format=json` and `mypy ... --output json` as type-check filters for mutants (https://github.com/boxed/mutmut).

### 2.3 Complexity and size limits

| Concern | Tool / rule | Default in tool | Recommended | Source |
|---|---|---|---|---|
| Cyclomatic complexity | Ruff `C901` (`lint.mccabe.max-complexity`) | 10 | 10 | https://docs.astral.sh/ruff/settings/ (default 10 [D]); McCabe's limit of 10 "has significant supporting evidence", up to 15 used successfully, higher only with justification: NIST SP 500-235 (https://www.mccabe.com/pdf/mccabe-nist235r.pdf, "The original limit of 10 as proposed by McCabe..."). |
| Cognitive complexity | complexipy 9.0.0 (Rust, JSON/CSV/SARIF/GitLab output, `--diff`, `--max-complexity-allowed`) | docs example 15; the default was not confirmed | 15 | https://github.com/rohaquinlop/complexipy ; https://complexipy.com/configuration/ ; metric by G. Ann Campbell (SonarSource white paper v1.7, https://www.sonarsource.com/docs/CognitiveComplexity.pdf). The white paper defines the metric; it does not set a threshold of 15 (I read it). The 15 comes from tool defaults (lizard `--CogC` default 15; detekt `CognitiveComplexMethod` 15), not the paper. Ruff has no cognitive-complexity rule (searched the rule index [R]). |
| Function length | Ruff `PLR0915` too-many-statements | 50 | 50 | https://docs.astral.sh/ruff/settings/ `max-statements` default 50 [D] |
| Branches / returns / args | Ruff `PLR0912` / `PLR0911` / `PLR0913` | 12 / 6 / 5 | 12 / 6 / 5 | https://docs.astral.sh/ruff/settings/ (`max-branches` 12, `max-returns` 6, `max-args` 5, `max-positional-args` 5, `max-bool-expr` 5, `max-locals` 15, `max-nested-blocks` 5, `max-public-methods` 20, `max-statements` 50) [D] |
| Class size | Ruff `PLR0904` (preview) | 20 public methods | 20 | same page [D] |
| File length | No Ruff rule. Use lizard (below) for function NLOC; file length needs a tiny script or pylint `C0302` (not verified) | n/a | e.g. 400 lines (my judgement, no source) | |
| Multi-language limits | **lizard 1.26.1** supports Python, Go and Kotlin; `-C` CCN (default 15), `-L` length (default 1000), `-a` args (no default), `-w` warnings-only, `-Ecognitive --CogC` (default 15), `-ENS`/`-END` nesting; exit non-zero when a limit is exceeded; `-X` XML, `--csv`, `-H` HTML | CCN 15, length 1000 | CCN 10, length 60, args 5 | https://github.com/terryyin/lizard README and `lizard --help` [R]. Verified: `lizard -C 1 -w` over Go, Kotlin and Python dirs exited 1 and listed Go and Python functions [R]. Lizard "calculates how complex the code looks rather than how complex it is" (README). |
| Rank gate | radon 6.0.1 (last release 2023-03-26, last push 2024-10) and xenon 0.9.3 (2024-10): `xenon --max-absolute B --max-modules A --max-average A`; radon CC ranks A=1-5, B=6-10, C=11-20, D=21-30 (https://radon.readthedocs.io/en/latest/intro.html; https://github.com/rubik/xenon). Low maintenance: prefer Ruff + complexipy. |
| Trend | wily 1.25.0 (2023-10-11; repo active, v2 alpha tag in 2026) tracks metrics over git history; not a pass/fail gate by itself. | | | https://github.com/tonybaloney/wily (release metadata via GitHub API) |

Other literature on thresholds: unverified. I tried to confirm the Software Improvement Group "Building Maintainable Software" numbers (15-line units, 4 parameters, one search excerpt said "branch points per unit: 4") but the publisher page returned 403, so they are **unverified** and not used.

### 2.4 Architecture and dependency rules

| Tool | What it enforces | Maintained (last release) | Output | Notes |
|---|---|---|---|---|
| **import-linter** 2.17 | Contracts of type `forbidden`, `layers`, `independence`, `acyclic_siblings`, `protected`, `private_modules` (docs list at https://github.com/import-linter/import-linter/tree/main/docs/contract_types) | 2026-11-18 (pushed 2026-12-01); repo moved to the `import-linter` org | Text only, exit 1 if broken [R] | Command `lint-imports --no-cache --no-logo`; `--contract ID` to select; config in `pyproject.toml`/`.importlinter` (https://github.com/import-linter/import-linter/blob/main/docs/get_started/run.md). Requires the package importable (`PYTHONPATH=src`) [R]. Supports external packages with `include_external_packages = True` for `forbidden` contracts (https://github.com/import-linter/import-linter/blob/main/docs/contract_types/forbidden.md). |
| **tach** 0.35.3 | Module boundaries (`tach.toml` `depends_on`), public interfaces (`--interfaces`), layers | 2026-10-06 | `tach check --output json` [R] | Interfaces give an ISP-like check ("cross-module calls use the public interface", https://github.com/gauge-sh/tach). `tach show --web` is hosted; avoid. |
| **pytestarch** 5.1.1 | pytest-style rules `Rule().modules_that().are_named("domain").should_only().import_modules_that()...` (https://github.com/zyskarch/pytestarch) | 2026-11-08 | pytest results (JUnit) | Tests in the agent-writable tree: agents can delete or weaken them. Prefer import-linter (config outside tree). |
| **deptry** 0.25.1 | Declared vs imported dependencies: DEP001 missing, DEP002 unused, DEP003 transitive, DEP004 misplaced dev, DEP005 (https://github.com/fpgmaas/deptry/blob/main/docs/usage.md) | 2026-03-18 | `-o/--json-output FILE` [R `--help`] | Hygiene, not architecture. Inline `# deptry: ignore[DEPxxx]` exists. |

Example for a hexagonal data application (pyproject, validated by running `lint-imports`: kept on clean code, broken with `shop.domain.order -> shop.adapters.db` [R]):

```toml
[tool.importlinter]
root_package = "shop"
include_external_packages = true

[[tool.importlinter.contracts]]
id = "layers"
name = "hexagonal layers"
type = "layers"
layers = ["shop.adapters", "shop.application", "shop.domain"]   # higher may import lower, never the reverse

[[tool.importlinter.contracts]]
id = "domain-pure"
name = "domain imports no frameworks or IO"
type = "forbidden"
source_modules = ["shop.domain"]
forbidden_modules = ["sqlalchemy", "requests", "pandas", "pyspark", "boto3"]   # include_external_packages must be true

[[tool.importlinter.contracts]]
id = "adapters-independent"
name = "adapters do not import each other"
type = "independence"
modules = ["shop.adapters.db", "shop.adapters.http"]
```
The `layers` contract has an `exhaustive` option so every package must be assigned to a layer (https://github.com/import-linter/import-linter/blob/main/docs/contract_types/layers.md). "Adapters depend on ports" is enforced by layering: ports live in `application`/`domain`, adapters in the top layer; this proves import direction only (Dependency Inversion in the structural sense). A semgrep rule can express the same constraint in a rule file outside the tree; I validated `from shop.adapters import X` is caught in `**/domain/**` and that `# nosem` hid it until `--disable-nosem` [R].

### 2.5 Coupling, cohesion, duplication, dead code

- **Cohesion:** `cohesion` 1.2.0 (last release 2024-12-09) reports per-class instance/class variable usage percentage, with `--below/--above` filters (https://github.com/mschwager/cohesion). It is not LCOM4 exactly. Low maintenance. I did not run it.
- **Afferent/efferent coupling, instability:** no maintained Python CLI gate found (unverified; import-linter's graph library grimp could compute them with a script). ArchUnit has them for JVM (2.6).
- **Duplication:** jscpd 5.4.3 (2026-11-08; Rust engine now) supports Python, Go, Kotlin; `--threshold N` percent, `--reporters json,sarif`, `.jscpd.json`, baseline for new-clone-only gating (`--baseline ... --fail-on-new-clones`), `--fail-on-empty` (https://github.com/kucherenko/jscpd README). Install via npm or cargo (network at setup only). Its `--dead-code` mode supports only JS/TS/Python. Alternative: PMD CPD (Kotlin support unverified).
- **Dead code:** vulture 2.16: `vulture src --min-confidence 80 whitelist.py`; confidence 60% for names/attributes, 100% for unused arguments/unreachable code; exit 3 [R]; whitelist files and `# noqa` are bypasses (https://github.com/jendrikseipp/vulture README). Ruff `F401/F841` cover unused imports/locals.

### 2.6 Coverage

- `pytest --cov=PKG --cov-branch --cov-report=xml:reports/coverage.xml --cov-report=json:reports/coverage.json --cov-fail-under=90` [R] (options documented at https://github.com/pytest-dev/pytest-cov/blob/master/docs/config.rst: `--cov-report` types annotate, html, xml, json, markdown, lcov; `--cov-fail-under`; `--cov-branch`). Verified on toy: 72.73% line+branch total failed the 90 threshold, exit 1 [R].
- coverage.py config: `[tool.coverage.run] branch = true`, `[tool.coverage.report] fail_under = N` (exit status 2), `exclude_also`, formats `[xml]`, `[json]`, `[lcov]` (https://coverage.readthedocs.io/en/latest/config.html) [D].
- **Patch coverage:** `diff-cover reports/coverage.xml --compare-branch=origin/main --fail-under=90 --format json:reports/diff.json` (https://github.com/Bachmann1234/diff_cover; accepts Cobertura/Clover/JaCoCo XML or LCov; exit non-zero below `--fail-under`) [D]. diff-cover also has `diff-quality --violations=ruff.check|pylint|flake8|checkstyle...` for "violations only on changed lines" gating (README) [D]. Whether diff-cover counts branches from Cobertura `condition-coverage` is unverified (README speaks of "lines").
- Thresholds (see section 5.1): Google's published guidelines 60/75/90%, no universal number.
- Exclusion trap: `# pragma: no cover`, `omit`, `exclude_also` in config; keep config outside tree and scan diff.

### 2.7 Mutation testing

| Tool | Maturity 2026 | Command and output | Scope restriction | Threshold gating | Problems |
|---|---|---|---|---|---|
| **mutmut 3.10.0** (2026-12-02; actively developed) | Most active Python tool | `mutmut run`, then `mutmut export-cicd-stats` -> `mutants/mutmut-cicd-stats.json` (`killed, survived, total, no_tests, skipped, suspicious, timeout, segfault`) [R]; `mutmut results` lists mutants [R] | `[tool.mutmut] source_paths`/`paths_to_mutate`, `mutmut run "pkg.mod*"` wildcards; "between runs, mutmut only re-tests mutants in functions whose source changed" (README). No built-in git-diff selection found. | None built in; `run` exits 0 with survivors [R]; compute `killed/(killed+survived+no_tests...)` in the orchestrator | Toy run: 18 mutants in 1.2 s (6 killed, 5 survived, 7 no tests) [R]. Config key names have changed across majors (2.x vs 3.x); pins needed. `# pragma: no mutate` is a bypass. Needs `fork` (Windows uses spawn). It copies the tree to `mutants/` (a `pythonpath` or relative-path-dependent test config can break; I had to give `pytest_add_cli_args_test_selection`). |
| **cosmic-ray 8.9.0** (2026-11-10; maintained) | Mature, slow | `cosmic-ray init cfg.toml s.sqlite`, `cosmic-ray exec`, `cr-rate s.sqlite --fail-over 20` (exits non-zero when survival rate exceeds the value), `cr-report`, `cr-xml`, `cr-html`, `cosmic-ray dump` (JSON) [R help; docs https://cosmic-ray.readthedocs.io/en/latest/tutorials/intro/index.html] | Filters: `cr-filter-git`, `cr-filter-lines`, `cr-filter-operators`, `cr-filter-pragma` [R `ls`]; exact semantics of cr-filter-git not verified | `cr-rate --fail-over` | Per-mutant timeouts; sqlite session; mutates the source tree on disk while running (apply/revert) (unverified detail), so run on a throwaway copy. `cr-filter-pragma` honours pragmas (bypass). |

Runtime cost: proportional to (#mutants x test time); mutmut maps tests to mutants to avoid running the whole suite per mutant (README execution model) [D]. No small-project number beyond my toy run.

---

## 3. Go

### 3.1 Formatting and lint

- **Aggregator: golangci-lint v2.15.0** (2026-10-16). Config `version: "2"`; `linters.default: standard|all|none|fast`; formatters (gofmt, gofumpt, goimports, gci, golines...) are a separate `formatters:` section; `golangci-lint fmt` (https://golangci-lint.run/docs/configuration/file/) [D]. Commands: `golangci-lint run ./...` (exit 1 on issues; `run.issues-exit-code` configurable, default 1), `golangci-lint fmt --diff` (exit 1 on diff) [R].
- **Output:** `output.formats.{text,json,tab,html,checkstyle,code-climate,junit-xml,teamcity,sarif}` each with a `path` (stdout/stderr/file) [D https://golangci-lint.run/docs/configuration/file/]. Use file paths, never stdout [R, see 1.2].
- **Set `issues.max-issues-per-linter: 0` and `issues.max-same-issues: 0`** (defaults are 50 and 3; the doc says "Set to 0 to disable" [D]); otherwise output is truncated and counts are wrong.
- `gofmt -l` trap, `go vet` and staticcheck: see 1.2.
- Weakening vectors and defences:
  - `//nolint` (including bare `//nolint` and `//nolint:all`) suppresses issues from linters (https://golangci-lint.run/docs/linters/false-positives/). **`nolintlint`** enforces ill-formed/insufficient directives: `require-specific: true`, `require-explanation: true`, `allow-unused: false` (https://golangci-lint.run/docs/linters/configuration/ "nolintlint"). I verified `nolintlint` flagged a bare `//nolint` and that the bare `//nolint` had hidden `gochecknoglobals` on the same line [R]. Then also token-scan the diff; nolintlint only polices form, not use.
  - Config in `.golangci.yml`: `linters.exclusions` presets/rules, `issues.new-from-rev` (gates only new issues; fine for legacy repos, not for a factory): keep config outside tree.
  - staticcheck: `//lint:ignore Check reason`, `//lint:file-ignore` (https://staticcheck.dev/docs/configuration/); `staticcheck.conf` `checks = [...]`.
- **Recommended linter set** (validated config ran under 2.15.0 [R]): `errcheck govet ineffassign staticcheck unused` (the "standard" set; list not re-verified in docs), plus `gocyclo gocognit funlen nestif depguard nolintlint revive gosec dupl gochecknoglobals gochecknoinits`; consider `interfacebloat`, `ireturn` ("accept interfaces, return concrete types", listed at https://golangci-lint.run/docs/linters/), `cyclop`, `gomodguard_v2`, `testifylint`, `thelper`, `tparallel`, `unparam`, `exhaustruct_v5` after trying them on a real codebase (not validated).

### 3.2 Type checking / static analysis

- The Go compiler is the type checker; `go build ./...` and `go vet ./...` (analyzer suite in `cmd/vet`, https://pkg.go.dev/cmd/vet) run before lint. `go vet` found `fmt.Printf format %d has arg "str" of wrong type string` [R].
- **staticcheck 2026.2.2**: ~187 check IDs in the SA (bugs), S (simplifications), ST (style), QF (quickfix) families, some non-default (https://staticcheck.dev/docs/checks/ lists IDs; I counted 187 in the page text). `staticcheck -f json ./...` [R] (formatters: https://staticcheck.dev/docs/running-staticcheck/cli/ "Selecting an output format"). Inside golangci-lint v2 the `staticcheck` linter is the merged staticcheck/gosimple/stylecheck (v2 merge: https://golangci-lint.run/docs/linters/ "staticcheck" entry; not re-verified).
- `-tests=false` helps `U1000` find test-only code (https://staticcheck.dev/docs/running-staticcheck/cli/).
- Dead code across packages: `golang.org/x/tools/cmd/deadcode` (`-test`, `-json`; "does not currently handle interface methods and reflection precisely", https://pkg.go.dev/golang.org/x/tools/cmd/deadcode). Not verified as a hard gate (false positives).

### 3.3 Complexity and size limits (all via golangci-lint)

| Concern | Linter | Default (docs) | Recommended | Source |
|---|---|---|---|---|
| Cyclomatic | `gocyclo` (`min-complexity`) | 30 ("but we recommend 10-20") | 10 | https://golangci-lint.run/docs/linters/configuration/ [D]; NIST SP 500-235 for 10 |
| Cyclomatic (alt) | `cyclop` (`max-complexity`, `package-average`) | 10 | 10; cyclop repo last release 2024-10 | same page [D] |
| Cognitive | `gocognit` (`min-complexity`) | 30 ("recommend 10-20") | 15 | same page [D]; metric: Campbell white paper |
| Function length | `funlen` (`lines`, `statements`) | 60 lines / 40 statements | 60 / 40 | same page [D]; funlen repo last release 2024-12 |
| Nesting | `nestif` (`min-complexity`) | 5 | 4 | same page [D] |
| Duplication | `dupl` (`threshold` tokens) | 150 | 100-150 | same page [D] |
| Params / returns / file length | no direct linter in the settings pages I read; **arch-go** `functionsRules` supports `maxParameters`, `maxReturnValues`, `maxPublicFunctionPerFile`, `maxLines` (https://github.com/arch-go/arch-go README); also lizard (`-a`, `-L`) works on Go | | e.g. params 5 | [D] |
| Interface size (ISP) | `interfacebloat` (listed in https://golangci-lint.run/docs/linters/: "checks the number of methods inside an interface") | settings not read | 5 methods (judgement) | |
| Package globals/init | `gochecknoglobals`, `gochecknoinits` (listed) | | enable | |

### 3.4 Architecture and dependency rules

| Tool | Mechanism | Maintained | Output |
|---|---|---|---|
| **Go compiler**: no import cycles between packages; `internal/` directories: code in or below a dir named `internal` is importable only from within the tree rooted at the parent of `internal` (https://pkg.go.dev/cmd/go "Internal packages") | Free, compile-time, cannot be suppressed | n/a | build error |
| **depguard** (golangci-lint linter; standalone repo v2.3.0 tag, last release v2.0.0 2023) | `rules.<name>.files` globs + `allow`/`deny` package lists + `list-mode` (`original`, `strict`, `lax`); variables `$gostd`, `$test` (https://golangci-lint.run/docs/linters/configuration/ "depguard") [D]. Validated: denying `example.com/gox/internal/adapter` from `**/internal/domain/**` produced `import '...' is not allowed from list 'domain-pure': domain must not depend on adapters` [R] | active via golangci-lint | golangci-lint JSON |
| **go-arch-lint** 1.19.3 (2026-11-28) | `.go-arch-lint.yml` v3: `components` (`in:` globs), `commonComponents`, `deps.<c>.mayDependOn`, vendors; `go-arch-lint check --json` (`--output-type ascii|json`) (https://github.com/fe3dback/go-arch-lint) [D]. Ran clean on toy; exit 0 [R] | active | JSON |
| **arch-go** 2.1.2 (2026-02-03) | `arch-go.yml`: `dependenciesRules` (`shouldOnlyDependsOn`, `shouldNotDependsOn`, internal/external), `contentsRules` (e.g. `shouldNotContainStructs`), `functionsRules`, `namingRules`, `threshold: compliance/coverage` (default 100%); `--json`, `--html` write `.arch-go/report.json` (https://github.com/arch-go/arch-go) [D]. Not run. | active (commits Nov 2026) | JSON |
| **gomodguard** v2.1.x (`gomodguard_v2` in golangci-lint; the old linter is "New major version. Use gomodguard_v2 instead", https://golangci-lint.run/docs/linters/) | Allow/block **module** dependencies in go.mod, not package layers (README https://github.com/ryancurrah/gomodguard) | active | via golangci-lint |

Hexagonal example with go-arch-lint (the config I ran on a toy [R]; extend with `ports`):

```yaml
version: 3
workdir: internal
components:
  domain:   { in: domain/** }
  ports:    { in: ports/** }
  app:      { in: app/** }
  adapters: { in: adapters/** }
commonComponents: [domain]
deps:
  ports:    { mayDependOn: [domain] }
  app:      { mayDependOn: [domain, ports] }
  adapters: { mayDependOn: [domain, ports] }      # adapters implement ports; app never imports adapters
```
and the equivalent depguard rule for "domain imports only stdlib": `files: ["**/internal/domain/**"]`, `list-mode: strict`, `allow: ["$gostd", "example.com/gox/internal/domain"]`. (The strict variant is from the documented list-mode semantics, not run.)

Dependency Inversion approximation: the wiring (`main`/composition root) is the only package allowed to import both `app` and `adapters` (add a rule that only `cmd/**` may). Use `staticcheck`+`interfacebloat` for interface hygiene.

### 3.5 Coupling, cohesion, duplication, dead code

- Duplication: `dupl` inside golangci-lint (tokens), or jscpd (Go supported).
- Coupling: Go package cycles are impossible; `go list -deps`/`go list -json` can build afferent/efferent counts with a script (not provided by a maintained linter I found). Cohesion (LCOM) for Go: no tool found (unverified).
- Dead code: `unused` (golangci-lint standard set), staticcheck `U1000`, `deadcode`.

### 3.6 Coverage

- Go measures **statement** coverage only (https://go.dev/blog/cover: "80% of the package's source statements"; modes `set`, `count`, `atomic`). There is no branch coverage in `go test`; mutation testing fills that gap.
- Commands [R]: `go test ./... -json -count=1 -covermode=atomic -coverpkg=./... -coverprofile=cover.out`; `go tool cover -func=cover.out` (total line). Enforcement: **go-test-coverage 2.23.1**: `go-test-coverage --config=.testcoverage.yml` with `threshold: {file, package, total}`, `override` regex rules, `exclude`, and a diff mode comparing to a stored base-branch breakdown (`breakdown-file-name`, `diff.base-breakdown-file-name`, `diff.threshold`) (https://github.com/vladopajic/go-test-coverage) [D]; ran: exit 1 with a per-package failure table when thresholds unmet [R]. Bypasses: `// coverage-ignore` comments and `exclude.paths` in the config (README) [D]; `exclude.single-return-error-checks` auto-excludes `if err != nil { return err }` bodies [D].
- Patch coverage: diff-cover does not list Go's format; convert profile to Cobertura with a third-party tool (e.g. gocover-cobertura; not verified) or use go-test-coverage's diff mode (compares totals per file/package vs base, not exactly patch lines).

### 3.7 Mutation testing

| Tool | State (2026) | Command | Scope / diff | Output / gating | Notes |
|---|---|---|---|---|---|
| **gremlins** 0.7.0 (2026-12-01) | Active; v0.x ("only the current minor release will be maintained", README) | `gremlins unleash --threshold-efficacy 70 --threshold-mcover 90 --output out.json [--diff origin/main] [-E regex]` (https://github.com/go-gremlins/gremlins docs/docs/usage/commands/unleash/index.md) | `--diff/-D <ref>` tests only mutants in changed code; `--exclude-files/-E`; `--coverpkg`, `--coverage-profile`, `--tags` | Documented, stable exit codes: 10 efficacy below threshold, 11 mutant coverage below, 12 `--fail-on` status, 19 all mutants timed out/errored, 20 `--diff` changes no walked file; 0 also when nothing in scope. JSON fields: `test_efficacy, mutations_coverage, mutants_total/killed/lived/not_viable/not_covered, elapsed_time, baseline_verified, files[].mutations[]{id,line,column,type,status}`. Efficacy = KILLED/(KILLED+LIVED); mutator coverage = (KILLED+LIVED)/(KILLED+LIVED+NOT COVERED); NOT VIABLE excluded. | Toy run [R]: 3 mutants, 2 killed, 1 lived, 0.13 s, efficacy 66.67%, exit 10 with threshold 90. The surviving mutant was `a < 0` -> `a <= 0` in `Add`, which is an **equivalent mutant**: at `a == 0` both branches return `b` (so no test can kill it). |
| **go-mutesting (avito-tech fork)** v2.3.1 (2025-12-26) | Maintained slowly | `go-mutesting ./...` prints the mutation score "(passed/total)"; `--exec` custom scripts; `--blacklist` file of MD5 checksums to ignore false positives ("badly implemented as a change in the original source code will change all checksums", README https://github.com/avito-tech/go-mutesting) | `// mutator-disable-func`, `// mutator-disable-next-line <mutator>` comments (bypass) | Text; no documented JSON in README | Original zimmski project is the upstream; I did not check it. |
| **ooze** v0.3.1 | Library-style: mutation run is a Go test with a build tag: `go test -v -tags=mutation` (README https://github.com/gtramontina/ooze); `ooze.WithMinimumThreshold(0.75)` default **1.0**, `IgnoreSourceFiles` regex, `Parallel()` | Config lives in a `_test.go` file inside the tree (agent can edit it) | Non-zero exit under threshold | Weakest fit for an agent-proof gate. |

Practical choice: **gremlins** (documented exit codes, JSON, `--diff`). Runtime scales with mutants x covered-test time; gremlins derives per-mutant timeouts from the coverage run (docs "Timeout coefficient").

### 3.8 Security

- `gosec` 2.30.0 (also inside golangci-lint): `gosec -fmt sarif -out results.sarif ./...`, `-fmt json`, `junit-xml` and others; offline (static analysis) (https://github.com/securego/gosec). `#nosec` is the bypass.
- `govulncheck` 1.10.0 (static+reachability): needs vuln DB; default https://vuln.go.dev; `-db file:///path` accepted ("accepts protocol http://, https://, or file://", https://go.dev/doc/security/vuln/database) [D]; with a nonexistent path it errored `stat ... no such file or directory` [R]. Producing the local snapshot: unverified.
- Semgrep with local rules works offline (see 2.4 for the nosem/`paths` traps).

---

## 4. Kotlin (JVM, Gradle)

### 4.1 Formatting and lint

- **ktlint** (formatter + lint). Stable 1.8.0 (2025-11-14); 2.0.0-ALPHA-5 tag exists. Gradle: `org.jlleitschuh.gradle.ktlint` 14.2.0, task `ktlintCheck` (fails build on violation: "KtLint found code style violations" [R]); CLI: `ktlint --reporter=sarif,output=ktlint.sarif` (reporters: plain, plain-summary, json, sarif, checkstyle, html; https://github.com/pinterest/ktlint/blob/1.8.0/documentation/release-latest/docs/install/cli.md) [D]. Rules configured in `.editorconfig` (`ktlint_code_style = ktlint_official`; rule on/off by `ktlint_standard_<rule> = disabled`, https://github.com/pinterest/ktlint/blob/1.8.0/documentation/release-latest/docs/rules/configuration-ktlint.md) so **`.editorconfig` is a weakening vector**; baseline via `--baseline=file.xml` (CLI doc). Suppression: `@Suppress("ktlint:standard:rule")` or `@file:Suppress("ktlint")` (FAQ).
- **detekt** (static analysis; also wraps ktlint rules as `detekt-formatting`). Version situation (important): **stable 1.23.8 (2025-02-20) is built against Kotlin 2.0.21**; every newer release is a 2.0.0 **alpha** (alpha.7, 2026-11-29, built against Kotlin 2.4.10, Gradle 9.9.3, JDK 17+; new plugin namespace `dev.detekt`) (https://github.com/detekt/detekt/releases/tag/v1.23.8, https://github.com/detekt/detekt/releases/tag/v2.0.0-alpha.7). Whether 1.23.8 works with Kotlin 2.4/2.5 is unverified (I tested alpha.7 + Kotlin 2.4.21: worked [R]). Adoption risk: modern Kotlin currently implies a pre-release detekt. Pin both.
  - Gradle tasks [R, alpha.7]: `detekt` (no type resolution), `detektMain`, `detektTest` (type resolution), `detektBaselineMain`, `detektGenerateConfig`. Reports generated: `build/reports/detekt/main.{xml,html,md,sarif}`; xml is Checkstyle format; SARIF contains `ruleId` like `detekt.style.MagicNumber` [R] (1.23.8 docs: reports xml, html, txt, md, sarif, https://github.com/detekt/detekt/blob/v1.23.8/website/docs/gettingstarted/gradle.mdx).
  - Config keys changed in 2.0: e.g. `CyclomaticComplexMethod.threshold: 15` (1.23.8) vs `allowedComplexity: 14` (main/2.0) — careful, "allowed 14" means complexity > 14 triggers, matching "threshold 15 means >= 15"; do not read it as stricter without checking semantics (defaults files: https://github.com/detekt/detekt/blob/v1.23.8/detekt-core/src/main/resources/default-detekt-config.yml and https://github.com/detekt/detekt/blob/main/detekt-core/src/main/resources/default-detekt-config.yml). The semantics claim is my inference.
  - Suppression defences: `ForbiddenSuppress` (list the rule names), `ForbiddenAnnotation` (inactive by default; could forbid `java.lang.SuppressWarnings`, https://github.com/detekt/detekt/blob/main/detekt-core/src/main/resources/default-detekt-config.yml), `ForbiddenComment` (active by default: `FIXME:`, `STOPSHIP:`, `TODO:`), baseline files, and `detekt { ignoreFailures = false; maxIssues }`.
- Recommended minimal set: ktlint (format, `ktlintCheck`) + detekt (`detektMain detektTest`, `buildUponDefaultConfig = true`, config file outside the tree) + compiler flags below.

### 4.2 Compiler and type checking

- Kotlin 2.5.0 released 2026-12-02 (https://github.com/JetBrains/kotlin/releases); tested 2.4.21.
- Gradle: `kotlin { compilerOptions { allWarningsAsErrors.set(true); freeCompilerArgs.add("-Wextra") } }` (`allWarningsAsErrors` listed in https://github.com/JetBrains/kotlin-web-site/blob/master/docs/topics/gradle/gradle-compiler-options.md; `-Werror`, `-Wextra`, `-Xwarning-level=DIAGNOSTIC_NAME:(error|warning|disabled)`, `-Xrender-internal-diagnostic-names`, `-nowarn` at https://kotlinlang.org/docs/compiler-reference.html). Verified that without `-Wextra` an unused variable did not break the build [R]. Forbid `-nowarn` and `-Xwarning-level=*:disabled` in build files (scanner/init script).
- **Explicit API mode** (`kotlin { explicitApi() }` strict, `explicitApiWarning()`; requires visibility modifiers and explicit types for the public API; intended for library authors; analyses production sources only; https://kotlinlang.org/docs/whatsnew14.html). It gives a visibility/encapsulation signal; Kotlin's `internal` is module-level, so a Gradle multi-module layout with `internal` plus explicit API is a real boundary mechanism.
- detekt with type resolution: only through `detektMain/detektTest`; rules flagged `@RequiresTypeResolution` otherwise do not run (https://github.com/detekt/detekt/blob/v1.23.8/website/docs/gettingstarted/type-resolution.md; the doc itself says type resolution "is still an experimental feature", 1.23.8).

### 4.3 Complexity and size limits (detekt)

Defaults from detekt's default config. 1.23.8 values (`threshold` keys): CyclomaticComplexMethod 15 (active), CognitiveComplexMethod 15 (**inactive by default**), LongMethod 60, LargeClass 600, NestedBlockDepth 4, ComplexCondition 4, TooManyFunctions 11 per file/class/interface/object/enum, LongParameterList functionThreshold 6, constructorThreshold 7, `ignoreDataClasses: true`, ComplexInterface 10 (inactive), ReturnCount max 2, ThrowsCount max 2, MaxLineLength 120, StringLiteralDuplication inactive. In 2.0 main: CyclomaticComplexMethod `allowedComplexity: 14`, LongParameterList `allowedFunctionParameters: 5`, `allowedConstructorParameters: 6`, ComplexCondition `allowedConditions: 3`, LongMethod `allowedLines: 60`, LargeClass `allowedLines: 600`, NestedBlockDepth `allowedDepth: 4` (default files cited above) [D]. The off-by-one rename is a documented key change; compare release notes before porting a threshold.
Suggested for agent code: enable `CognitiveComplexMethod` (15), `CyclomaticComplexMethod` (10), `LongMethod` (60), `LongParameterList`, `LargeClass` (consider 300), `TooManyFunctions`, `NestedBlockDepth` 4, `ComplexInterface` (ISP, threshold 10 default). Note `TooManyFunctions` and `formatting` rules can only be suppressed at file level (https://github.com/detekt/detekt/blob/v1.23.8/website/docs/introduction/suppressing-rules.md). Lizard (2.3) also handles Kotlin as a cross-check.
File length: no first-class detekt rule I read; `MaxLineLength` is per line. Unverified.

### 4.4 Architecture and dependency rules

| Tool | Mechanism | Maintained | Notes |
|---|---|---|---|
| **Gradle modules + `internal` + `api`/`implementation`** | A module can only use what its `build.gradle.kts` declares; layering = module graph; cycles between projects are rejected by Gradle (not sourced here) | n/a | Strongest anti-gaming mechanism **if** `build.gradle.kts` is protected (1.4). |
| **Konsist** 1.0.0-beta.1 (2026-11-04); 0.17.3 (2024-12) -> 0.18.x (Oct 2026) -> 1.0 beta | Kotlin DSL in JUnit tests: `Konsist.scopeFromProduction().assertArchitecture { val domain = Layer("Domain","com.myapp.domain.."); domain.dependsOnNothing(); data.dependsOn(domain) }` (https://github.com/LemonAppDev/konsist README) [D]. Not run (I only resolved the dependency). | Active again; beta | Rules are tests in the repo, so agents can edit/delete them: protect the test directory or keep the rules in the orchestrator-owned gate project. |
| **ArchUnit** 1.5.1 (2026-09-25) | `layeredArchitecture()`, `onionArchitecture()`, `slices().matching(...).should().beFreeOfCycles()`, `FreezingArchRule` (violation store: bypass), `archunit_ignore_patterns.txt` (bypass), and **Martin metrics** `ArchitectureMetrics.componentDependencyMetrics` (Ca, Ce, Instability = Ce/(Ca+Ce), Abstractness, Distance from main sequence) and Lakos cumulative metrics (https://www.archunit.org/userguide/html/000_Index.html sections 8.5-8.7) [D]. Works on Kotlin bytecode (JVM); Kotlin-specific edge cases unverified. | Active | The only maintained JVM tool I found that computes afferent/efferent coupling and instability as code. |
| **detekt** `ForbiddenImport` (inactive by default; `forbiddenImports: []`) | Pattern ban on imports; weaker than layer rules; cannot say "domain package may not import infra package" with per-source scoping unless via `excludes` on the rule (unverified) | | |
| **semgrep** local rules | Works on Kotlin (language `kotlin`; not run on Kotlin here) | | |

Example (Konsist, hexagonal):
```kotlin
@Test fun `hexagonal layers`() = Konsist.scopeFromProduction().assertArchitecture {
    val domain = Layer("Domain", "com.shop.domain..")
    val ports = Layer("Ports", "com.shop.ports..")
    val app = Layer("Application", "com.shop.app..")
    val adapters = Layer("Adapters", "com.shop.adapters..")
    domain.dependsOnNothing()
    ports.dependsOn(domain)
    app.dependsOn(domain, ports)
    adapters.dependsOn(domain, ports)
}
```
(DSL from the README quoted above; the four-layer arrangement is mine, not run.) Output is a JUnit test result, so it flows through the same parser as other tests (but it also counts as a test: do not let "tests passed" gate double count).

### 4.5 Coupling, cohesion, duplication, dead code

- Coupling metrics: ArchUnit Martin/Lakos metrics (above). LCOM for Kotlin: no maintained CLI found (unverified; the "ck" tool is Java-only, not verified).
- Duplication: jscpd (Kotlin supported) or PMD CPD (Kotlin support unverified).
- Dead code: detekt `UnusedPrivateMember`/`UnusedPrivateFunction`/`UnusedPrivateProperty`/`UnusedParameter` active in the default config (1.23.8 has `UnusedPrivateMember`; main splits into UnusedPrivateFunction/Property/Class, default files above) [D]; compiler `-Wextra` for unused variables [R].

### 4.6 Coverage

- **Kover 0.9.11** (2026-09-29): `./gradlew test koverXmlReport koverVerify`. Rule example [R, worked]:
  ```kotlin
  kover { reports { verify { rule { bound { minValue = 80; coverageUnits = kotlinx.kover.gradle.plugin.dsl.CoverageUnit.BRANCH } } } } }
  ```
  Result on toy: `Rule violated: branches covered percentage is 50.000000, but expected minimum is 80`, build failed [R]. Units LINE (default) | INSTRUCTION | BRANCH; grouping APPLICATION | CLASS | PACKAGE; aggregation COVERED_PERCENTAGE etc. (https://kotlin.github.io/kotlinx-kover/gradle-plugin/ "Verification"). XML (JaCoCo-compatible; docs: "To generate a JaCoCo-compatible XML report, call koverXmlReport") at `build/reports/kover/report.xml` with `<counter type="BRANCH|LINE|INSTRUCTION" missed covered>` per method [R]. Tasks: `koverXmlReport`, `koverVerify`, `koverBinaryReport`, `koverHtmlReport`, `koverLog`.
- **JaCoCo 0.8.16** via Gradle `jacoco` plugin: `jacocoTestReport` (xml/html/csv) and `jacocoTestCoverageVerification { violationRules { rule { limit { counter = "BRANCH"; minimum = 0.8 } } } }` (https://docs.gradle.org/current/userguide/jacoco_plugin.html; "JaCoCo only reports the first violated rule") [D]. Kover is Kotlin-aware (inline functions etc.); not compared by me.
- **Patch coverage:** `diff-cover build/reports/kover/report.xml --compare-branch origin/main --fail-under 80` works with JaCoCo-format XML per the diff-cover README; Kover's XML is documented as JaCoCo-compatible, but I did not run the combination (unverified end-to-end).

### 4.7 Mutation testing

- **PIT (pitest) 1.30.2** (2026-11-05) works on JVM bytecode; Kotlin works but noisy: running PIT 1.x via `info.solidsoft.pitest` 1.19.0 on a Kotlin project printed "Project uses kotlin, but the Arcmutate kotlin plugin is not present" and still produced 9 mutants in 18 s (6 killed, 2 no coverage, 1 survived; "Test strength 86%", score 67%) and `mutations.xml` [R].
- **Kotlin support status.** The open-source `pitest/pitest-kotlin` plugin is **archived and unmaintained**; its README says a commercial plugin from Arcmutate is available (https://github.com/pitest/pitest-kotlin). PIT's FAQ lists "Kotlin (via the Arcmutate kotlin plugin)" (https://pitest.org/faq/). Arcmutate Kotlin plugin: requires pitest >= 1.22.0, must be on the pitest tool classpath, needs a licence (`arcmutate-licence.txt` or dynamic retrieval), filters "junk mutations" from Kotlin-generated bytecode and handles inline functions; adds mutators `KOTLIN_RETURNS`, `KOTLIN_REMOVE_DISTINCT`, `KOTLIN_REMOVE_SORTED` (https://docs.arcmutate.com/docs/kotlin.html). Licence cost/terms: not on that page (unverified). A pure-Kotlin native mutation tool: none found with a maintained release (searched: only Arcmutate and the archived plugin appear).
- **Commands:** `./gradlew pitest` with
  ```kotlin
  pitest { junit5PluginVersion.set("1.2.2"); targetClasses.set(setOf("shop.*")); outputFormats.set(setOf("XML")); timestampedReports.set(false); mutationThreshold.set(80) }
  ```
  [R: ran with threshold 90, failed with `Mutation score of 67 is below threshold of 90`, Gradle exit non-zero]. Output `build/reports/pitest/mutations.xml` with `<mutation detected status=KILLED|SURVIVED|NO_COVERAGE|TIMED_OUT...>` [R]. Thresholds: `mutationThreshold`, `coverageThreshold`, `testStrengthThreshold` are integer percent by default; `--thresholdPrecision` allows decimals (documented rounding blind spot) (https://pitest.org/quickstart/commandline/) [D]. `failWhenNoMutations` true by default.
- **Restrict to changed code:** PIT has `--historyInputLocation/--historyOutputLocation` for incremental analysis (https://pitest.org/quickstart/commandline/); changed-file selection is not built into the open-source CLI (a Maven SCM goal exists, not verified; Arcmutate sells git-aware analysis, not verified). Practical approach: the orchestrator derives changed classes from `git diff` and passes `targetClasses`.
- Problems: equivalent mutants; JUnit 5 needs `pitest-junit5-plugin` (last release 1.2.2, 2025-02-24 per repo metadata; the repo's last push 2025-05); runtime = mutants x covered tests (toy numbers are meaningless at scale).

---

## 5. Cross-stack coverage and mutation evidence

### 5.1 What the coverage literature supports

- Google's guidance: "no 'ideal code coverage number'", but "60% as acceptable, 75% as commendable and 90% as exemplary", team-chosen, not top-down (https://testing.googleblog.com/2020/08/code-coverage-best-practices.html [D, fetched page text]). The FSE 2019 paper defines automation levels: project coverage >= 60% with changelist >= 70%, 75%/80%, 90%/90% (Table 2, https://homes.cs.washington.edu/~rjust/publ/google_coverage_fse_2019.pdf) [D].
- Coverage is a weak signal of test-suite effectiveness: Inozemtseva and Holmes (ICSE 2014) found low to moderate correlation once suite size is controlled (https://cs.ubc.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf; I only saw search-result summaries, so details beyond the headline are unverified).
- MutGen abstract gives an example of a suite with "100% coverage but only 4% mutation score" (https://arxiv.org/abs/2506.02954) [D].
- Recommendation (judgement, not literature): gate on **branch** coverage where available (Python, Kotlin) plus **patch/changed-line coverage** (diff-cover) at 80-90%, project total as a ratchet (must not drop), and rely on mutation score for test quality. Go has statement coverage only.

### 5.2 Mutation score as a signal

- Google: "Does mutation testing improve testing practices?" (ICSE 2021) analysed ~15 million mutants; developers exposed to mutation testing wrote more tests and had fewer surviving mutants; mutants were coupled with real faults in a dataset of high-priority fixes (https://arxiv.org/abs/2103.07189) [D abstract]. "Practical Mutation Testing at Scale": mutate only changed code during review, filter unproductive mutants, cap mutants per line/review, select by operator history; evaluated with >24,000 developers on >1,000 projects (https://arxiv.org/abs/2102.11378) [D abstract]. Direct design implication: **gate mutation on the diff, with filtering**, not whole-repo.
- Meta ACH (FSE 2025 industry track): mutation-guided LLM test generation; engineers accepted 73% of generated tests in test-a-thons; deployed on 10,795 Android Kotlin classes with 9,095 mutants and 571 privacy-hardening tests; an LLM equivalent-mutant detector had precision 0.79 / recall 0.47, raised to 0.95 / 0.96 with simple pre-processing (https://arxiv.org/abs/2501.12862) [D abstract]. So equivalent mutants are a measured problem even for LLM-based detection; my gremlins toy run hit one (3.7).
- LLM-written tests and mutation score, 2025-2026: MutGen (TSE; IEEE accepted; arXiv v8 2026-04-15) feeds surviving-mutant feedback into LLM prompts and beats EvoSuite and vanilla prompting on 204 subjects (https://arxiv.org/abs/2506.02954) [D abstract]. "Can Coding Agents Write and Transpile Unit Tests" (arXiv 2611.21797, 2026-11-16; Claude/Cursor/Codex agents): abstract reports agents far exceed human suites on traditional coverage, that quality drops as project size grows and much of the advantage comes from writing more tests (abstract does **not** mention mutation score; an agent-vs-human mutation table I saw only in a search summary is **unverified**) (https://arxiv.org/abs/2611.21797). "Code Health in LLM-Based Test Generation" (SCAM 2026, arXiv 2608.18645): maintainability (CodeScene CodeHealth) is a "weak but consistent signal" of effectiveness of LLM-generated tests measured with coverage and mutation score (Python, Java, C++) (https://arxiv.org/abs/2608.18645) [D abstract]. "Complex Agents, Shallow Tests" (arXiv 2610.04921): tests cover under half of lines/branches of LLM-dependent harness code (abstract; absolute mutation scores not in abstract, a 33.6% figure from a search snippet is **unverified**).
- No study I could verify directly measures "agent tests passing a mutation-score gate" on production code; the evidence that mutation feedback improves LLM tests is MutGen and ACH.
- **Sensible thresholds (my judgement, not literature):** report-only for the first iterations; then on **changed code** require >= 70% (Go gremlins efficacy; PIT test strength; mutmut killed/(killed+survived)) and allow a list of human-approved survivors (equivalent mutants) by ID (gremlins gives stable IDs). Do not set 100% (equivalent mutants make it unreachable, 3.7). No source supports a specific number, and PIT docs say only that the threshold is user chosen.
- **Flakiness:** tests that are flaky produce spurious "killed" results (a mutant is "killed" by any failing run); require a clean baseline first (gremlins verifies the baseline: `baseline_verified` in JSON; mutmut runs a forced-fail test and stats run; PIT runs coverage first). Rerun-on-fail tools exist (gotestsum `--rerun-fails`, not verified in docs here).

---

## 6. Security and dependency checks

| Need | Python | Go | Kotlin | Offline? |
|---|---|---|---|---|
| Code smells with security impact | `ruff` `S` rules (flake8-bandit) in the select list above; `bandit` 1.9.4 (`bandit -r src -f json --exit-zero` off; `-ll -ii` severity/confidence filters; `-b` baseline; `--ignore-nosec`) [R help] | `gosec` 2.30.0; inside golangci-lint (`gosec`) | detekt rule sets (`potential-bugs`, exceptions); no dedicated Kotlin SAST in OSS that I verified | Yes (static) |
| Custom rules | semgrep 1.188.0 with local YAML, `--metrics=off --disable-version-check` | same | same | Yes if rules are local files [R] |
| Dependency CVEs | `pip-audit` 2.10.1 (PyPI JSON API or OSV; `-f json|cyclonedx-json|markdown`, `--osv-url` mirror) | `govulncheck` (DB; `-db file://`) | OWASP dependency-check Gradle v13.0.0 (NVD data; `failBuildOnCVSS`) | **Needs network** unless the DB is pre-staged (offline mode unverified for all three) |

Sources: https://github.com/PyCQA/bandit (release 1.9.4), https://github.com/pypa/pip-audit, https://github.com/securego/gosec, https://pkg.go.dev/golang.org/x/vuln/cmd/govulncheck, https://github.com/dependency-check/dependency-check-gradle, https://semgrep.dev/docs/cli-reference (semgrep license of community rules not checked).

---

## 7. Test-result formats (one parser for all three stacks)

Target: JUnit XML. Counts: sum over `<testsuite>` of attributes `tests`, `failures`, `errors`, `skipped`; or count `<testcase>` and look at child `<failure>`, `<error>`, `<skipped>`.

| Stack | Command | Output | Verified shape |
|---|---|---|---|
| Python (pytest 9.2.0) | `pytest -q --junitxml=reports/junit.xml` (add `-p no:cacheprovider` to avoid cache writes) | `reports/junit.xml` | `<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="0" tests="3" ...><testcase classname=... name=.../>` [R] |
| Go (1.27.4) | `gotestsum --junitfile reports/junit.xml --jsonfile reports/test.json -- ./... -count=1 -covermode=atomic -coverprofile=cover.out` (gotestsum 1.13.0, https://github.com/gotestyourself/gotestsum) or raw `go test ./... -json -count=1` | JUnit XML per package `<testsuite name=PKG tests= failures= skipped=>`; packages without tests appear with `tests="0"` [R]; `go test -json` events with `Action` in start/run/output/pass/fail/skip, plus `Package`, `Test`, `Elapsed` [R] | Skip counted: `skipped="1"` with `<skipped message=...>` [R] |
| Kotlin (Gradle 9.9.3) | `./gradlew --offline test` (add `--continue`) | `build/test-results/test/TEST-<class>.xml`, one per test class: `<testsuite name tests skipped failures errors ...>` [R] | https://docs.gradle.org/current/userguide/java_testing.html (section "Communicating test results ... via XML files") for the mechanism; multi-module: glob `**/build/test-results/**/TEST-*.xml` |

Parser rules: fail if total `tests` is 0 or lower than the base commit's count; fail on `skipped` increase; fail on any `errors`/`failures`; require that `tests` of any package with source files is > 0 for Go.

---

## 8. What static gates cannot check

(Analysis; claims about the literature are cited. The tool-by-tool coverage statements are my reasoning from the rule lists above.)

| Principle / quality | Best deterministic proxy | Gap |
|---|---|---|
| **S**RP | Cyclomatic/cognitive complexity, function and class size, `TooManyFunctions`, `PLR0904`, cohesion (Python `cohesion`) | These measure size, not "one reason to change"; a small class can still mix concerns. |
| **O**CP | None. Structural proxy only: no `isinstance` chains / `when` over type tags (can be pattern-scanned, not validated) | Needs judgement about future change. |
| **L**SP | Type checkers verify signature variance (mypy/pyright override checks, `explicit-override`); tests inherited from a base-class contract suite | Behavioural substitutability (preconditions/postconditions, invariants) is semantic and undecidable in general; only tests can sample it. |
| **I**SP | Interface size (`interfacebloat`, detekt `ComplexInterface`, tach public interfaces) | Whether clients use only the methods they need is not measured. |
| **D**IP | Import direction and layering (import-linter, depguard, go-arch-lint, Konsist) | Proves arrows point inward; does not prove the abstraction is meaningful (an interface mirroring a single concrete class passes). |
| Design patterns | Naming/package conventions (Konsist, arch-go `namingRules`) | Pattern **misuse**, over-engineering, missing abstraction, and "appropriate" abstraction level are not measurable. |
| "Tests that really test" | Mutation score on the diff; assertion-free tests are caught only via surviving mutants; skip/xfail token scan | Equivalent mutants; tests that assert implementation details. |

What the literature says about LLM-based design review:

- "Are We SOLID Yet?" (ASE 2025): a 240-example benchmark, four LLMs (CodeLlama, DeepSeekCoder, QwenCoder, GPT-4o Mini; older/smaller than 2026 frontier models, so external validity is limited) with four prompt strategies; accuracy depends on language, **degrades sharply with code complexity**, and even the best model "struggles with challenging principles like DIP"; no prompt strategy wins everywhere (https://arxiv.org/abs/2509.03093) [D abstract].
- Judge biases: position, verbosity and self-enhancement bias; strong judges reach >80% agreement with humans on chat preferences (https://arxiv.org/abs/2306.05685) [D]. Self-preference: LLM evaluators rate their own outputs higher and can recognise them, with a causal link to self-recognition (https://arxiv.org/abs/2404.13076) [D abstract].
- Run-to-run variance: repeated identical code-review prompts at temperature 0 on 70 Java commits gave varying outputs across four models (https://arxiv.org/abs/2502.20747) [D]. SWR-Bench: current LLMs/tools underperform on real PR review comment generation, and simple multi-review aggregation improves F1 by up to 43.67% (https://arxiv.org/abs/2509.01494) [D abstract]. (Snyk "VulnBench" and OpenCodeReview figures I saw in search snippets are unverified.)

How to make an LLM design judge more reliable (recommendations, supported by the sources above where cited):

1. **Different model family (or at least different model/instance) from the author** to reduce self-preference (2404.13076).
2. **Rubric with closed questions, not "is this good design?"**: one question per principle, answer in {violation, no violation, not applicable}, forced to cite evidence. Stronger prompts that name the principle improve review focus (a student-code study, arXiv 2508.11717, reported in a search summary: unverified).
3. **Evidence requirement checked deterministically:** every finding must quote `file:line` and the exact snippet; the orchestrator rejects findings whose snippet does not exist at that location (cheap, removes fabricated findings). This is my design suggestion, not from a paper.
4. **Multiple independent reviewers with aggregation:** N independent runs; keep findings reported by at least k reviewers (SWR-Bench multi-review gain; variance evidence from 2502.20747). Repetition also separates stable from speculative findings.
5. **Use the LLM for what static gates miss (LSP, abstraction level, pattern misuse), and only as an advisory or a blocking gate for high-severity, high-agreement findings**; never as the only gate. Calibrate on a small labelled set of known violations to measure the judge's own precision/recall before trusting it.
6. Randomise or swap the order of compared artifacts and normalise length (position/verbosity bias, 2306.05685).

---

## 9. Recommended gate profile

Principles: few tools; orchestrator-owned config; non-vacuity assertion; changed-lines gating where possible. Times are for a toy project on this machine, cold caches, `--no-daemon` for Gradle, so they overstate JVM startup and understate large-project time; entries marked "untimed" were observed to be fast but not measured. "Network" means needed at install/setup time only unless stated.

### 9.1 Python

| # | Gate | Exact command | Pass criterion | Toy runtime | Network |
|---|---|---|---|---|---|
| 1 | Format | `ruff format --check --config /gates/ruff.toml src tests` | exit 0 | untimed (<1 s) | setup only |
| 2 | Lint + complexity + suppression hygiene | `ruff check --config /gates/ruff.toml --no-cache --ignore-noqa --output-format json -o reports/ruff.json src tests` | exit 0 and JSON `[]` | untimed (<1 s) | setup only |
| 3 | Cognitive complexity | `complexipy src --max-complexity-allowed 15 --output-format json --output reports/cx.json` | exit 0 (default of that flag unconfirmed: always pass it) | untimed | setup only |
| 4 | Types | `mypy --strict --warn-unreachable --enable-error-code ignore-without-code --config-file /gates/mypy.ini --output json src` | exit 0 | a few s (untimed) | setup only |
| 5 | Architecture | `PYTHONPATH=src lint-imports --no-cache --no-logo` with config outside the tree (positional config path argument per docs) | exit 0; "Contracts: N kept, 0 broken" with N equal to expected count | <1 s | setup only |
| 6 | Dependency hygiene | `deptry src -o reports/deptry.json` | exit 0 | untimed | setup only |
| 7 | Tests + coverage | `pytest -q --junitxml=reports/junit.xml --cov=PKG --cov-branch --cov-report=xml:reports/coverage.xml --cov-fail-under=85` | exit 0; test count >= base; skipped not up | 0.1 s toy | setup only |
| 8 | Patch coverage | `diff-cover reports/coverage.xml --compare-branch=origin/main --fail-under=90 --format json:reports/diff.json` | exit 0 | untimed | setup only |
| 9 | Duplication + dead code | `jscpd --threshold 3 --reporters json src` ; `vulture src --min-confidence 80` | exit 0 | untimed | setup only (npm/cargo) |
| 10 | Security | `ruff` S rules (in gate 2) + `bandit -r src -ll --ignore-nosec -f json -o reports/bandit.json` | exit 0 | untimed | setup only; `pip-audit` needs network |
| 11 | Mutation (changed modules) | `mutmut run "pkg.changed_module*"` then `mutmut export-cicd-stats` | killed/(killed+survived+no_tests) >= 0.70 on changed modules, total > 0 | 1.2 s for 18 mutants | setup only |
| 12 | Suppression/diff scan | token scan from 1.3 over `git diff` | no new tokens (or allowlisted) | negligible | no |

### 9.2 Go

| # | Gate | Exact command | Pass criterion | Toy runtime | Network |
|---|---|---|---|---|---|
| 1 | Format | `test -z "$(gofmt -l .)"` (and/or `golangci-lint fmt --diff`) | empty output | untimed | no |
| 2 | Build + vet | `go build ./... && go vet ./...` | exit 0 | few s | modules fetched at setup (`go mod download`) |
| 3 | Lint aggregate | `golangci-lint run --config /gates/golangci.yml ./...` with `output.formats.json.path: reports/gl.json`, `issues.max-issues-per-linter: 0`, `max-same-issues: 0`, linters per 3.1/3.3 incl. `nolintlint` and `depguard` | exit 0; JSON `Issues` empty | first run a few seconds (untimed) | setup only |
| 4 | Architecture | `go-arch-lint check --json` (config outside tree) and/or `arch-go --json` | exit 0; assert components matched > 0 (JSON `ArchWarningsNotMatched` empty [R]) | <1 s | setup only |
| 5 | Tests + coverage | `gotestsum --junitfile reports/junit.xml --jsonfile reports/test.json -- ./... -count=1 -covermode=atomic -coverpkg=./... -coverprofile=cover.out` then `go-test-coverage --config=/gates/testcoverage.yml` | both exit 0; test count >= base; skipped not up | 0.1 s toy | setup only |
| 6 | Duplication / dead code | `dupl` via golangci-lint; `jscpd` optional; `unused` in gate 3 | exit 0 | | |
| 7 | Security | `golangci-lint` `gosec`; `govulncheck -db file://MIRROR ./...` parse JSON | no findings | | govulncheck needs DB staged |
| 8 | Mutation (changed files) | `gremlins unleash --diff origin/main --threshold-efficacy 70 --threshold-mcover 80 --output reports/gremlins.json` | exit 0; JSON `mutants_total > 0` unless diff touches no Go code | 0.13 s toy | setup only |
| 9 | Suppression/diff scan | token scan from 1.3 | none new | negligible | no |

### 9.3 Kotlin (Gradle)

| # | Gate | Exact command | Pass criterion | Toy runtime | Network |
|---|---|---|---|---|---|
| 1 | Compile strict | `./gradlew --offline compileKotlin compileTestKotlin` with `allWarningsAsErrors` + `-Wextra` (injected by orchestrator init script) | exit 0 | 6 s warm | deps at setup |
| 2 | Format | `./gradlew --offline ktlintCheck` | exit 0 | part of 1 min 23 s below | setup |
| 3 | Static analysis with type resolution | `./gradlew --offline detektMain detektTest` (config outside tree; `buildUponDefaultConfig = true`; enable Cognitive/Cyclomatic/LongMethod/LargeClass/TooManyFunctions; `ForbiddenSuppress` with named rules) | exit 0; SARIF/XML parsed: 0 findings | detektMain + ktlint: 1 min 23 s cold, includes downloads | setup |
| 4 | Architecture | `./gradlew --offline test --tests '*Architecture*'` (Konsist/ArchUnit in gate project) | JUnit XML: tests > 0, failures 0 | counted in 5 | setup |
| 5 | Tests + coverage | `./gradlew --offline test koverXmlReport koverVerify` (BRANCH rule >= 80) | exit 0; JUnit counts as in section 7 | 57 s cold with downloads, `--no-daemon` | setup |
| 6 | Patch coverage | `diff-cover build/reports/kover/report.xml --compare-branch=origin/main --fail-under=90` | exit 0 (end-to-end unverified) | | setup |
| 7 | Duplication | `jscpd` | exit 0 | | setup |
| 8 | Mutation (changed classes) | `./gradlew --offline pitest` with `targetClasses` from diff, `mutationThreshold`/`testStrengthThreshold`; Arcmutate Kotlin plugin if licence is available | exit 0; `mutations.xml` has > 0 mutants | 18 s for 9 mutants | setup; Arcmutate licence file offline |
| 9 | Dependency CVEs (optional) | OWASP dependency-check | | | needs pre-staged NVD data |
| 10 | Suppression/diff scan + build-file guard | token scan; hash of `build.gradle.kts`/`settings.gradle.kts`/`.editorconfig`/`detekt.yml` | none new / unchanged | negligible | no |

---

## 10. Unverified items and open questions

- Offline operation was not tested under a network namespace (`unshare -rn` not permitted on this host). Offline claims rest on documentation or on Gradle `--offline` runs after a warm cache.
- complexipy default threshold (docs example shows 15); ruff `PLR1702`/`PLR6301` preview state; mypy `explicit-any` behaviour; pyright `-p` flag; golangci-lint `--no-config`/`--config` flag names and default-linter list; gomodguard_v2 settings; `go list`-based coupling script; pylint `max-module-lines`.
- Kotlin: detekt 1.23.8 compatibility with Kotlin >= 2.1; detekt `ForbiddenAnnotation` forbidding `kotlin.Suppress`; whether `@Suppress("UNUSED_VARIABLE")` silences the compiler warning under `-Werror` (standard Kotlin behaviour, not tested); Gradle init-script approach; Kover XML to diff-cover end-to-end; Konsist and ArchUnit were not executed (only dependency resolution and README examples); PMD CPD Kotlin support; LCOM tooling for Go/Kotlin; Arcmutate pricing; PIT changed-file/SCM options.
- Literature: SIG "Building Maintainable Software" thresholds (publisher 403); Inozemtseva and Holmes beyond the headline; agent-vs-human mutation-score tables; Snyk VulnBench; OpenCodeReview; arXiv 2508.11717 findings; the Google "Does mutation testing improve testing practices" figures beyond the abstract.
- Tools I did not run: arch-go, go-mutesting, ooze, cosmic-ray (only `--help`), pytestarch, tach (only `check --help`), deptry (only `--help`), jscpd, pip-audit, OWASP dependency-check, gosec, govulncheck scanning (only `-version` and an error path), semgrep on Go/Kotlin.
