# Stack: kotlin

The factory judges a Kotlin build with five stages: `format`, `lint`, `compile`, `arch`, `test`. Their commands and all tool
configuration are the factory's; you make the project conform. Gradle, ktlint and detekt come from the factory's toolbox (first on
`PATH`); there is **no Gradle wrapper**: never create `gradlew` or `gradle/wrapper/` (rejected). Run everything as `sh gradle/gate.sh <stage>`
(`setup`, `format`, `lint`, `compile`, `arch`, `test`, `run`); not `gradle` directly: the script adds the factory's init script and flags.

## Layout (fixed: the `arch` stage depends on it)

```
settings.gradle.kts  build.gradle.kts  gradle/libs.versions.toml (optional)  gradle.properties (optional)  .gitignore  .factory/contract.json
src/main/kotlin/app/Main.kt            composition root, package app, at most 40 lines: wiring only
src/main/kotlin/app/domain/            entities, value classes, sealed result types, invariants. Pure Kotlin.
src/main/kotlin/app/application/       use cases and the ports they need, declared as interfaces here. Imports domain only.
src/main/kotlin/app/adapters/<x>/      SQLite/CSV/CLI/HTTP implementing the ports. Imports application, domain and libraries.
src/test/kotlin/app/...                tests, mirroring the packages (plain JUnit 5 with kotlin.test)
```

One Gradle module, Kotlin only, no `src/main/java`, no other source set. Assertions live under `src/test/kotlin` (a contract that
every implementation of a port is run through included): the factory puts every file there back as the last commit had it when it checks that an attempt kept
the earlier tests, and a file under `src/main` that imports `org.junit`, `kotlin.test` or another test library is refused by the arch stage. Dependencies point inward: `adapters -> application -> domain`.
`app.domain` imports no `java.sql`, `java.io`, `java.nio`, `java.net`, driver, HTTP client, serialization framework or logger;
`app.application` imports no driver, I/O or adapter. A file's package matches its directory. Fully qualified names count too. A path, file or stream therefore crosses the application layer as a `String` (or a domain type): a use case or port declared with `java.nio.file.Path`, `java.io.File` or a stream cannot pass the `arch` stage, whatever a design says; the adapter turns the string into the type.

## Contract: write `.factory/contract.json` exactly like this

```json
{
  "stack": "kotlin",
  "test_cmd": "sh gradle/gate.sh test",
  "setup_cmd": "sh gradle/gate.sh setup",
  "run_cmd": "sh gradle/gate.sh run",
  "install_cmd": "sh gradle/gate.sh setup"
}
```

Byte for byte; `run_cmd` accepts arguments (`sh gradle/gate.sh run ingest events.csv store.db`). It is how the hidden acceptance scenarios start
your program, and they compare the program's own exit status with the one they expect (2 for a usage error, say): `gate.sh run` ends in `exec`, so
the status of your `main` is the status of the command, and the scenarios' copy has the program built once. A `run_cmd` that calls `gradle run` is a
red gate: Gradle's `run` task reports a program that exits with a status as a failed build (status 1).

## The build files are declarations, not code

`gradle/check_build.py` runs before Gradle reads a script (in `setup` and in every stage that runs Gradle) and accepts only these
lines, one per line, `//` comments allowed, printable ASCII only, no `$`, backtick or backslash (comments included), no `/* */`, no `;`:

- `build.gradle.kts`: `plugins { }` holding `kotlin("jvm") version "2.4.21"`, `kotlin("plugin.serialization") version "2.4.21"`,
  `application`; `dependencies { }` holding `implementation|api|runtimeOnly|testImplementation|testRuntimeOnly(` one of
  `"group:artifact:version"` (a literal version, not a range, `+` or `latest.release`; optional classifier), `platform("g:a:v")`, `kotlin("test")`, `libs.x.y`, `)`;
  `kotlin { jvmToolchain(21) }`; `application { mainClass.set("app.MainKt") }`; `tasks.test { useJUnitPlatform() }`;
  `group = "..."`, `version = "..."`. The three small blocks may be one line or several. Nothing else: no other `tasks.` line,
  `doFirst`, `doLast`, `afterEvaluate`, `buildscript`, `repositories`, `apply`, import, `val`, `fun`, `File`, `exec`, template.
  A refusal names the line: "build.gradle.kts may only declare plugins, dependencies, the toolchain and the main class".
- `settings.gradle.kts`: `rootProject.name = "app"` and nothing else (no `include`, no `pluginManagement`).
- `gradle.properties`: `kotlin.code.style=official` only. `gradle/libs.versions.toml`: `[versions]`, `[libraries]`, `[bundles]`
  with plain entries (`k = "g:a:v"`, `k = { module = "g:a", version.ref = "v" }`); no `[plugins]`. `gradle/` holds nothing else.
- Repositories are Maven Central and the Gradle plugin portal, set by the factory. `kotlin("jvm") version` is exactly `2.4.21`.

## Libraries that resolve without a network

The toolbox holds a read-only cache with these, at exactly these versions: Kotlin 2.4.21 (plugin, compiler, stdlib, kotlin-test),
JUnit `org.junit:junit-bom:5.14.5` (`org.junit.jupiter:junit-jupiter`, `org.junit.platform:junit-platform-launcher`),
`io.kotest:kotest-property:6.2.7`, `org.xerial:sqlite-jdbc:3.54.1.0`, `org.postgresql:postgresql:42.7.15`,
`org.jetbrains.kotlinx:kotlinx-coroutines-core:1.11.0`, `kotlinx-serialization-json:1.13.0` (with the `plugin.serialization` plugin),
`kotlinx-datetime:0.8.0`, `com.zaxxer:HikariCP:7.1.0`, `org.apache.commons:commons-csv:1.14.1`, `org.slf4j:slf4j-api:2.0.20`,
`ch.qos.logback:logback-classic:1.5.38`, and JaCoCo 0.8.15 (the factory's). Any other library, or another version of these, is downloaded by `setup`.

**Adding a dependency**: add the line with a literal version from Maven Central (a release at least a week old; check the
coordinates, a mistyped group is a different library; no ranges, no `+`), run `sh gradle/gate.sh setup` (the only step with a
network), then the stages (offline). Commit `build.gradle.kts` (or the catalog): that is the manifest the gate sets up from. What setup
downloads lives in `.gradle-home/` (git-ignored, never committed). Do not add jqwik: its licence forbids use by AI systems.

## The stages, in order (the first red one ends the gate)

| stage | what it runs | what it rejects |
|---|---|---|
| format | `ktlint` with the factory's `.editorconfig` over `src/**/*.kt` | style (ktlint_official, 120 columns, trailing commas). Fix: `ktlint --editorconfig=.editorconfig -F "src/**/*.kt"` |
| lint | `detekt` 2.0 with type resolution and `detekt.yml` | complexity over 10, cognitive over 15, methods over 60 lines, more than 5 parameters, nesting over 4, unused private members/parameters/variables/imports, swallowed or generic exceptions, empty blocks, magic numbers (not in tests), `println` in main code, `@Suppress` anywhere |
| compile | Gradle `compileKotlin compileTestKotlin` | any compiler warning (with `-Wextra`) is an error, in main and test code |
| arch | the build-file check, layout checks, detekt `ForbiddenImport` per layer, a scan of qualified names | everything under Layout and the build files above |
| test | Gradle `test` with JaCoCo | a failing or missing test, **any skipped test**, line coverage under 80% |

Each stage runs alone, offline, in a throwaway copy. Lint prints the rule name in brackets. Split a function that does too much; do not annotate it.

## What the gate refuses

- **Skips in any spelling.** `test` prints `FACTORY-TESTS passed=N failed=0 skipped=0` and the gate requires exactly that: `@Disabled`,
  `@Ignore`, a failed `assumeTrue`, a `TestAbortedException`, a conditional annotation all show as `skipped`, and the stage says so.
  The scan also refuses `@Disabled`/`@Enabled...`, `@Tag`, `Assumptions.`, `assume...(`, `xit(`, `enabled = false`, `exitProcess(0)` in lines you add.
  `@Test` functions return `Unit` (block body): JUnit silently skips one that returns a value, and the count looks smaller.
- **Suppressions**: `@Suppress`, `@file:Suppress`, `@SuppressWarnings`, `detekt:` and `ktlint-disable` comments, `// noinspection`,
  `@Generated`-style annotations, `@JvmSynthetic`, `@ExcludeFromJacoco`. `@OptIn` is allowed. Fix the cause.
- **Links**: a symbolic link anywhere in the tree. **Anything but declarations in the build files.** A line starting with `FACTORY-`
  printed by a test or script. Never write into `build/test-results` or `build/reports`.
- **The factory's files**, byte for byte: `.editorconfig`, `detekt.yml`, `detekt-arch-domain.yml`, `detekt-arch-application.yml`,
  `gradle/gate.sh`, `gradle/check_build.py`, `gradle/factory.init.gradle`. Rejected anywhere: other `.editorconfig` or `detekt*.yml`
  files, `*baseline*.xml`, `*.gradle` scripts, `init.gradle.kts`, `buildSrc/`, `build-logic/`, `local.properties`, `.mvn/`, `gradlew`.

## Data-intensive code

Method: the skill `factory-stack:data-intensive`. In short:
- Test the SQLite adapter on `jdbc:sqlite::memory:` or a `@TempDir` file, not a mock; close what you open with `use {}`; one
  transaction per batch; values through `?` placeholders, never string concatenation.
- Property tests: `io.kotest:kotest-property` from plain JUnit tests, `runBlocking { checkAll(PropTestConfig(seed = ..., iterations = ...), arb) { ... } }`,
  a fixed seed, against a plain-Kotlin reference model; `@OptIn` for the experimental API. An idempotency test for every ingest path.
- Boundaries: empty input, header only, 0 and the maximum, one past each limit, blank and Unicode ids, a malformed row among good ones.
- Domain: value classes with private constructors and `of(raw)` factories, sealed results, `when` without `else`; constructor injection; `main` wires.
- Bounded memory: to show that a program that streams its input stays inside a small heap, run it with `sh gradle/gate.sh run-heap 64m ARGS`
  (the same as `sh gradle/gate.sh run ARGS`, the JVM held to `-Xmx64m`). `env JAVA_TOOL_OPTIONS=...` or `JAVA_OPTS=...` in front of a command is
  not available to a session (the allowlist takes no assignment before a command, and the stack's `[env]` refuses variables that load code
  into the JVM): this is the way.
- Write the failing test first: a test that passes without the implementation is not accepted.
