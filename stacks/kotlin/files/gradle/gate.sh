#!/bin/sh
# The Kotlin stack's gate commands: one place, pinned (a stack file, never edited by a build).
#
#   sh gradle/gate.sh setup     network on: check the build files, then fetch what the toolbox's read-only cache lacks into .gradle-home/
#   sh gradle/gate.sh format    ktlint (from the toolbox) with the factory's .editorconfig
#   sh gradle/gate.sh lint      detekt (from the toolbox) with type resolution and the factory's detekt.yml
#   sh gradle/gate.sh compile   Kotlin main and test, every warning an error (the factory's init script forces it)
#   sh gradle/gate.sh arch      the build files are declarations only; layout, import direction and "domain is pure"
#   sh gradle/gate.sh test      the tests with coverage; prints FACTORY-TESTS and FACTORY-COVERAGE once each, and the test ids (gradle/test_ids.py: FACTORY-TEST-IDS) once
#   sh gradle/gate.sh mutant    the tests without coverage, the first failure ends the run (the mutation check runs it on a changed copy of one source file)
#   sh gradle/gate.sh run ARGS  run the application with ARGS and exit with its own status (the contract's run_cmd)
#   sh gradle/gate.sh build     build the application once, for the hidden scenarios that run it (the stack's `[run] prepare`)
#
# Gradle, ktlint, detekt and a read-only cache of the common libraries are the factory's toolbox (`bin/factory stacks install kotlin`):
# its bin is first on PATH. There is no Gradle wrapper: a wrapper would download an unpinned judge. Every stage runs from the project
# root, offline (except setup) and with the Gradle user home inside the project, so nothing outside the project is read or written.
# The Gradle commands all carry --init-script gradle/factory.init.gradle, and the build files (build.gradle.kts, settings.gradle.kts,
# gradle.properties, gradle/libs.versions.toml) must hold declarations only (gradle/check_build.py) before Gradle reads any of them.

cd "$(dirname "$0")/.." || exit 1
stage=${1:-}
[ $# -gt 0 ] && shift

# A build that has the Postgres service (the orchestrator sets FACTORY_SERVICES and FACTORY_PG_TIMEZONE for it) runs its JVM in the server's own
# deliberately awkward time zone: pgjdbc sends the JVM's default zone as the session's TimeZone, which would beat the server's and give the host's.
# Set before any Gradle call, so the test workers and `run` inherit it. A build without the service has no TZ of the factory's: nothing changes for it.
case ",${FACTORY_SERVICES:-}," in
*,postgres,*) TZ=${FACTORY_PG_TIMEZONE:-Asia/Kolkata}; export TZ ;;
esac

# The JVM options of the operator's own environment (a `-Duser.timezone` among them) never reach a stage: `test` sets the one it needs for its own command
# below, and a mutant's run, `run`, `run-heap` and `build` have none, so every JVM of the gate has the zone TZ gives it (the orchestrator does not pass them on
# either: this is the same rule for a script that is run by hand).
unset JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS

gradle_bin=$(command -v gradle) || {
    echo "gate.sh: gradle is not on PATH. It comes from the factory's toolbox: ask the operator to run 'bin/factory stacks install kotlin'." >&2
    echo "gate.sh: do not add a Gradle wrapper or a Gradle of your own: the gate judges with the pinned one." >&2
    exit 1
}
export GRADLE_USER_HOME="$PWD/.gradle-home"
# A Gradle user home is read for init scripts and properties: whatever setup left there that is not a cache is removed.
rm -rf "$GRADLE_USER_HOME/init.d" "$GRADLE_USER_HOME/gradle.properties"
# The toolbox's read-only dependency cache: what is in it is neither downloaded nor copied into .gradle-home.
ro_cache=$(cd "$(dirname "$gradle_bin")/.." 2>/dev/null && pwd)/gradle-ro-cache
if [ -d "$ro_cache/modules-2" ]; then
    export GRADLE_RO_DEP_CACHE="$ro_cache"
else
    unset GRADLE_RO_DEP_CACHE
fi

gw() {
    gradle --init-script gradle/factory.init.gradle --no-daemon --no-configuration-cache --no-build-cache \
        --console=plain -Dorg.gradle.jvmargs=-Xmx768m -Pkotlin.compiler.execution.strategy=in-process "$@"
}

# The build files may only declare (plugins, dependencies, the toolchain, the main class). Gradle runs nothing of them before this passes.
declarations() {
    python3 -I gradle/check_build.py || exit 1
}

# What `build` leaves beside the program, so that `run` uses the program it built and no other: a checksum of every file the build reads.
sources() {
    find src build.gradle.kts settings.gradle.kts gradle.properties gradle/libs.versions.toml -type f 2>/dev/null | LC_ALL=C sort | xargs cksum | cksum
}

has_kotlin() { [ -n "$(find "$1" -name '*.kt' -print -quit 2>/dev/null)" ]; }

case "$stage" in
setup)
    declarations
    # Resolve everything the offline stages need: the libraries and plugins that the toolbox's cache lacks are downloaded now.
    gw factoryResolve || exit 1
    # Nothing is compiled here (measured: a precompile saved the later stages nothing and cost twelve seconds). A tests-only tree, the
    # tests of what does not exist yet, does not compile, and must still set up: the compile error is the test stage's to report.
    ;;

format)
    has_kotlin src || { echo "no Kotlin files under src/: nothing was checked" >&2; exit 1; }
    ktlint --editorconfig=.editorconfig "src/**/*.kt" || {
        echo "ktlint found style violations. Fix them with: ktlint --editorconfig=.editorconfig -F \"src/**/*.kt\"" >&2
        exit 1
    }
    ;;

lint)
    declarations
    has_kotlin src/main/kotlin || { echo "no Kotlin files under src/main/kotlin: nothing was checked" >&2; exit 1; }
    has_kotlin src/test/kotlin || { echo "no Kotlin files under src/test/kotlin: the test sources were not checked" >&2; exit 1; }
    gw --offline factoryClasspath || exit 1
    [ -s build/factory/classpath.txt ] || { echo "the lint classpath is empty" >&2; exit 1; }
    # detekt reads the sources from a copy at a random path: its rule-level path excludes (**/test/**) are globs over the
    # absolute path, and a project that lives under a directory called "test" would lose them for main code too.
    work=$(mktemp -d /tmp/factory-lint.XXXXXX) || exit 1
    cp -r src "$work/src"
    out=$(detekt --input "$work/src/main/kotlin:$work/src/test/kotlin" --config detekt.yml --build-upon-default-config \
        --analysis-mode full --classpath "$(cat build/factory/classpath.txt)" --base-path "$work" 2>&1)
    code=$?
    printf '%s\n' "$out" | sed "s#$work/##"
    rm -rf "$work"
    [ "$code" -eq 0 ] || exit 1
    case "$out" in
    *"compiler errors found during analysis"*)
        echo "detekt could not analyse the sources cleanly (see above): rules that need type information were skipped." >&2
        echo "Run: sh gradle/gate.sh compile   to see the compiler error." >&2
        exit 1
        ;;
    esac
    ;;

compile)
    declarations
    has_kotlin src/main/kotlin || { echo "no Kotlin files under src/main/kotlin: nothing was compiled" >&2; exit 1; }
    rm -rf build/classes
    gw --offline --rerun-tasks compileKotlin compileTestKotlin || exit 1
    [ -n "$(find build/classes/kotlin/main -name '*.class' -print -quit 2>/dev/null)" ] || {
        echo "compileKotlin produced no class files" >&2
        exit 1
    }
    ;;

arch)
    declarations
    root=src/main/kotlin/app
    bad=0
    problem() { echo "arch: $*"; bad=1; }

    # ---- layout: three layers and a composition root, nothing else ----
    [ -f "$root/Main.kt" ] || problem "$root/Main.kt (the composition root, package app) is missing"
    for layer in domain application adapters; do
        has_kotlin "$root/$layer" || problem "$root/$layer has no Kotlin files: the layers are app.domain, app.application and app.adapters"
    done
    stray=$(find src/main/kotlin -name '*.kt' -not -path "$root/domain/*" -not -path "$root/application/*" \
        -not -path "$root/adapters/*" -not -path "$root/Main.kt")
    [ -z "$stray" ] || problem "Kotlin files outside app/domain, app/application, app/adapters and app/Main.kt:
$stray"
    others=$(find . \( -path ./build -o -path ./.gradle -o -path ./.gradle-home -o -path ./.kotlin -o -path ./.git \) -prune -o \
        -type f \( -name '*.java' -o -name '*.kt' -o -name '*.kts' -o -name '*.groovy' -o -name '*.scala' \) -print |
        grep -vE '^\./(src/main/kotlin/|src/test/kotlin/|build\.gradle\.kts$|settings\.gradle\.kts$)')
    [ -z "$others" ] || problem "source or script files outside src/main/kotlin, src/test/kotlin and the two root Gradle scripts:
$others"
    srcdirs=$(find src -mindepth 1 -maxdepth 1 -not -name main -not -name test
        find src/main -mindepth 1 -maxdepth 1 -not -name kotlin -not -name resources 2>/dev/null
        find src/test -mindepth 1 -maxdepth 1 -not -name kotlin -not -name resources 2>/dev/null)
    [ -z "$srcdirs" ] || problem "other source sets: only src/main/{kotlin,resources} and src/test/{kotlin,resources} exist:
$srcdirs"
    modules=$(find . \( -path ./build -o -path ./.gradle -o -path ./.gradle-home -o -path ./.kotlin -o -path ./.git \) -prune -o \
        -type f \( -name 'build.gradle*' -o -name 'settings.gradle*' \) -print | grep -vE '^\./(build|settings)\.gradle\.kts$')
    [ -z "$modules" ] || problem "more than one Gradle script: the project is a single module (one build.gradle.kts and one settings.gradle.kts):
$modules"
    has_kotlin src/test/kotlin || problem "no Kotlin files under src/test/kotlin"
    # ---- assertions live on the test side: the frozen-tests check puts src/test back as the last commit had it, and nothing else ----
    hits=$(grep -rnE '(org\.junit|kotlin\.test|org\.opentest4j|org\.assertj|org\.hamcrest|io\.kotest|org\.mockito|io\.mockk|org\.testng)\.' src/main --include='*.kt')
    [ -z "$hits" ] || problem "src/main uses a test library (assertions belong under src/test/kotlin, which the frozen-tests check puts back as the last commit had it):
$hits"
    [ ! -f "$root/Main.kt" ] || [ "$(wc -l <"$root/Main.kt")" -le 40 ] || problem "$root/Main.kt has more than 40 lines: it is the composition root, keep it to wiring (its class is not counted in coverage)"

    # ---- each file's package says where it lives ----
    for layer in domain application adapters; do
        for f in $(find "$root/$layer" -name '*.kt' 2>/dev/null); do
            grep -qE "^package app\.$layer(\.|[[:space:]]*$)" "$f" || problem "$f must declare package app.$layer (or a sub-package of it)"
        done
    done
    [ ! -f "$root/Main.kt" ] || grep -qE '^package app[[:space:]]*$' "$root/Main.kt" || problem "$root/Main.kt must declare package app"

    # ---- import direction and purity: detekt's ForbiddenImport, one run per layer (imports) ----
    if [ "$bad" -eq 0 ]; then
        detekt --input "$root/domain" --config detekt-arch-domain.yml || problem "app.domain imports something it must not (see above)"
        detekt --input "$root/application" --config detekt-arch-application.yml || problem "app.application imports something it must not (see above)"
    fi

    # ---- the same names used fully qualified, without an import (ForbiddenImport cannot see those) ----
    io='java\.(sql|io|nio|net)\.|javax\.sql\.|kotlin\.io\.path\.|org\.(sqlite|h2|postgresql|mariadb|hsqldb)\.|com\.(mysql|zaxxer|oracle)\.|okhttp3\.|io\.ktor\.|org\.apache\.(http|hc)\.|retrofit2\.|kotlinx\.serialization\.|com\.(fasterxml|google\.gson)\.|org\.slf4j\.|java\.util\.logging\.|org\.jetbrains\.exposed\.'
    code_only='^[^:]*:[0-9]+:[[:space:]]*(import |//|\*|/\*)'
    hits=$(grep -rnE "$io|app\.(adapters|application)\." "$root/domain" --include='*.kt' | grep -vE "$code_only")
    [ -z "$hits" ] || problem "app.domain refers to I/O, drivers or other layers by qualified name:
$hits"
    hits=$(grep -rnE "$io|app\.adapters\." "$root/application" --include='*.kt' | grep -vE "$code_only")
    [ -z "$hits" ] || problem "app.application refers to I/O, drivers or adapters by qualified name:
$hits"

    [ "$bad" -eq 0 ] || exit 1
    ;;

test)
    declarations
    has_kotlin src/test/kotlin || { echo "no Kotlin files under src/test/kotlin: no test was run" >&2; exit 1; }
    # The counts and the coverage are read here, after Gradle has exited, from the JUnit XML files and the JaCoCo CSV that
    # Gradle wrote, and printed once each. Nothing the build prints counts: a FACTORY- line from the build is red.
    rm -rf build/test-results build/reports/factory build/jacoco build/classes
    log=$(mktemp /tmp/factory-test.XXXXXX) || exit 1
    # An invocation of a parameterised test is named `method(Types)[3]` in the XML (the default says only `[3] arguments`, and loses the method):
    # the property is read by the test JVM through the standard JVM options variable, which is set for this one command (it makes each JVM
    # print a "Picked up JAVA_TOOL_OPTIONS" line). gradle/test_ids.py reads the names.
    (
        JAVA_TOOL_OPTIONS='-Djunit.jupiter.params.displayname.default={displayName}[{index}]'
        export JAVA_TOOL_OPTIONS
        gw --offline --rerun-tasks --continue test factoryCoverage
    ) >"$log" 2>&1
    code=$?
    cat "$log"
    # The ids of the tests that passed and failed, read from the XML files after Gradle has exited and printed once, whatever the tests did: a red
    # run's too (the frozen-tests check reads which of the old tests ran). A result for a class no test file declares is a problem it reports itself.
    ids_ok=0
    python3 -I gradle/test_ids.py || ids_ok=1
    if grep -qE '^FACTORY-' "$log"; then
        rm -f "$log"
        echo "factory: the build or a test printed a line that starts with FACTORY-: only the gate prints those, once each" >&2
        exit 1
    fi
    # Gradle's own failure lines ("Class > test() FAILED") count against the XML files: a build that deletes or rewrites the
    # result files after the tests ran still shows what the test task logged.
    if grep -qE '^[^ ].* > .* FAILED$' "$log"; then
        rm -f "$log"
        echo "factory: Gradle reported a failed test (see above), whatever the result files say" >&2
        exit 1
    fi
    rm -f "$log"
    [ "$ids_ok" -eq 0 ] || { echo "factory: the test results are not the results of the tests the project declares (see above)" >&2; exit 1; }
    suites=$(find build/test-results -name 'TEST-*.xml' -exec grep -h -o '<testsuite [^>]*>' {} + 2>/dev/null)
    [ -n "$suites" ] || { echo "factory: no test result was written: no test was run" >&2; exit 1; }
    attr() { printf '%s\n' "$suites" | sed -n "s/.* $1=\"\([0-9][0-9]*\)\".*/\1/p" | awk '{ s += $1 } END { print s + 0 }'; }
    tests=$(attr tests)
    skipped=$(attr skipped)
    failed=$(($(attr failures) + $(attr errors)))
    passed=$((tests - skipped - failed))
    [ "$tests" -gt 0 ] || { echo "factory: no test was run" >&2; exit 1; }
    if [ "$failed" -gt 0 ]; then
        echo "factory: $failed test(s) failed (the failures are listed above)" >&2
        exit 1
    fi
    [ "$code" -eq 0 ] || exit "$code"
    echo "FACTORY-TESTS passed=$passed failed=$failed skipped=$skipped"
    if [ "$skipped" -gt 0 ]; then
        # A skip is an outcome the gate refuses, whatever spelled it: @Disabled, an assumption that did not hold, an aborted test,
        # a test the runner did not execute. The count line above says skipped=N and its pattern requires skipped=0.
        echo "factory: $skipped test(s) were skipped (an assumption that did not hold, TestAbortedException, a disabled test): the gate accepts no skipped test; make each test run and pass, or delete it" >&2
        exit 1
    fi
    csv=build/reports/factory/coverage.csv
    [ -s "$csv" ] || { echo "factory: no coverage report was written" >&2; exit 1; }
    awk -F, 'NR > 1 { m += $8; c += $9 } END { printf "FACTORY-COVERAGE line=%.2f\n", (m + c) ? 100 * c / (m + c) : 0 }' "$csv"
    ;;

mutant)
    # The mutation check's command, run by the orchestrator after the test stage passed, on a copy of the export in which one source file has
    # been changed: compile and run the tests, stop at the first failing test, no coverage. The exit status is Gradle's own: a compile error
    # (the change did not compile: the orchestrator drops it, by the `[mutation] invalid` pattern) and a failing test are both non-zero.
    declarations
    has_kotlin src/test/kotlin || { echo "no Kotlin files under src/test/kotlin: no test was run" >&2; exit 1; }
    gw --offline test --fail-fast "$@"
    ;;

build)
    # Run once per hidden-scenario run, in a copy of the set-up export: the scenarios each run in a throwaway overlay of that copy, so what is
    # built here is built once and not at every scenario (Gradle takes longer than the scenario).
    declarations
    gw --offline -q installDist >/dev/null 2>&1 || gw --offline installDist || exit 1
    sources >build/install/app/.factory-built
    ;;

run)
    # `exec`: the program's own exit status is the status of this command (`gradle run` would report a failed program as a failed build).
    declarations
    if [ "$(cat build/install/app/.factory-built 2>/dev/null)" != "$(sources)" ]; then
        gw --offline -q installDist >/dev/null 2>&1 || gw --offline installDist || exit 1
    fi
    exec build/install/app/bin/app "$@"
    ;;

run-heap)
    # `sh gradle/gate.sh run-heap 64m ARGS`: `run` with the program's JVM held to a heap of that size (the start script reads JAVA_OPTS). It is
    # what a session uses to show that a program that streams its input stays inside a small heap: the allowlist takes no `env VAR=...`
    # prefix and the stack's [env] refuses JAVA_TOOL_OPTIONS, so this is the one way.
    size=${1:-}
    case "$size" in
        [1-9]*[mMgG]) shift ;;
        *) echo "usage: sh gradle/gate.sh run-heap <size, like 64m or 1g> [program arguments]" >&2; exit 2 ;;
    esac
    case "$size" in
        *[!0-9mMgG]*) echo "usage: sh gradle/gate.sh run-heap <size, like 64m or 1g> [program arguments]" >&2; exit 2 ;;
    esac
    JAVA_OPTS="-Xmx$size"
    export JAVA_OPTS
    exec sh gradle/gate.sh run "$@"
    ;;

*)
    echo "usage: sh gradle/gate.sh setup|format|lint|compile|arch|test|mutant|build|run|run-heap" >&2
    exit 2
    ;;
esac
