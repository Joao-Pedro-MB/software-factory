"""The Kotlin stack's build-file check: a stack file (pinned, never edited by a build), run by gradle/gate.sh before Gradle reads
anything: `python3 -I gradle/check_build.py` from the project root. Exit 0 when the build files only declare, 1 with the
problems (file, line, text) otherwise.

A Gradle Kotlin script is code: whatever it runs, runs in the judge's JVM. So the gate does not try to recognise bad code; it
accepts a short list of declaration forms and nothing else, line by line (comments are stripped first; nothing is joined; a line
that is not exactly one of the forms is a problem). The files:

  build.gradle.kts    plugins { kotlin("jvm") version "<pinned>"; kotlin("plugin.serialization") version "<pinned>"; application }
                      dependencies { implementation|api|runtimeOnly|testImplementation|testRuntimeOnly( "g:a[:v[:classifier]]"
                                     | platform("g:a:v") | platform(libs.x) | kotlin("test") | libs.x.y ) }
                      kotlin { jvmToolchain(N) }    application { mainClass.set("app.MainKt") }    tasks.test { useJUnitPlatform() }
                      group = "..."    version = "..."    (the three blocks may also be written on one line)
  settings.gradle.kts rootProject.name = "app"
  gradle.properties   kotlin.code.style=official   (nothing else: every other key can change what the stages do)
  gradle/libs.versions.toml   [versions] k = "v"; [libraries] k = "g:a:v" | { module = "g:a", version(.ref) = "v" } | { group, name, version };
                      [bundles] k = ["a", "b"]
  gradle/             only the factory's files and libs.versions.toml (no wrapper, no verification metadata, no scripts)

Text outside printable ASCII, a carriage return, `/*`, `;` and every identifier not in a form above are problems, and so are a
backslash, `$` or a backtick anywhere (a comment included): the script cannot hold a template, a lambda, a function, an import, an
escape or a second statement on one line. A version is literal: no range, no `+`, no `latest.release`/`latest.integration`.
"""
import os
import re
import sys

KOTLIN_VERSION = "2.4.21"          # the Kotlin Gradle plugin the toolbox's cache holds (guide.md)
MESSAGE = "build.gradle.kts may only declare plugins, dependencies, the toolchain and the main class"

NAME = r"[A-Za-z0-9_.\-]+"
VERSION = r"(?!latest\.)[A-Za-z0-9_.\-]+"   # a literal version: no range, no `+`, and not Gradle's dynamic latest.release / latest.integration
COORD = rf"{NAME}:{NAME}(?::{VERSION}(?::{NAME})?)?"
LIBS = r"libs(?:\.[A-Za-z][A-Za-z0-9_]*)+"
ARG = rf'(?:"{COORD}"|platform\(\s*(?:"{COORD}"|{LIBS})\s*\)|kotlin\("test"\)|{LIBS})'
MAIN = r'mainClass(?:\.set\(\s*"app\.MainKt"\s*\)|\s*=\s*"app\.MainKt")'
TOOLCHAIN = r"jvmToolchain\(\s*\d{1,2}\s*\)"
JUNIT = r"useJUnitPlatform\(\s*\)"

PLUGINS = [
    rf'kotlin\("jvm"\)\s+version\s+"{re.escape(KOTLIN_VERSION)}"',
    rf'kotlin\("plugin\.serialization"\)\s+version\s+"{re.escape(KOTLIN_VERSION)}"',
    r"application",
]
BLOCKS = {   # the head of a block that spans lines -> the lines that may stand inside it
    "plugins": PLUGINS,
    "dependencies": [rf"(?:implementation|api|runtimeOnly|testImplementation|testRuntimeOnly)\(\s*{ARG}\s*\)"],
    "kotlin": [TOOLCHAIN],
    "application": [MAIN],
    "tasks.test": [JUNIT],
}
ONE_LINE = {   # blocks that may also be written on one line: head { body }
    "kotlin": TOOLCHAIN,
    "application": MAIN,
    "tasks.test": JUNIT,
}
TOP = [r'(?:group|version)\s*=\s*"[A-Za-z0-9_.\-]*"']
OPEN = re.compile(r"(plugins|dependencies|kotlin|application|tasks\.test)\s*\{")


def strip_comment(line: str, marker: str = "//") -> str:
    """The line without a trailing comment (from the first `marker`, `//` or `#`, that is not inside a string)."""
    inside = False
    for i, ch in enumerate(line):
        if ch == '"':
            inside = not inside
        elif not inside and line.startswith(marker, i):
            return line[:i]
    return line


def read(path: str) -> list[str] | None:
    """The lines of a text file: printable ASCII, LF line ends and tabs only (anything else could hide a line from this check
    and show it to Kotlin)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    bad = re.search(rb"[^\n\t\x20-\x7e]", data)
    if bad:
        raise ValueError(f"{path}: byte {bad.start()} is not printable ASCII, a tab or a line feed (no carriage returns, no other control characters)")
    return data.decode("ascii").split("\n")


def odd_characters(path: str, text_lines: list[str], problems: list[str], message: str) -> None:
    """A dollar sign (a template), a backtick (a quoted name) or a backslash (an escape) anywhere on a line, a comment included."""
    for number, raw in enumerate(text_lines, 1):
        if re.search(r"[$`\\]", raw):
            problems.append(f"{path}:{number}: {raw.strip()}\n    {message}: no dollar sign, backtick or backslash may appear in it, not even in a comment")


def form_lines(text_lines: list[str], marker: str = "//") -> list[tuple[int, str]]:
    """The non-blank lines of a build file without their comments, as (line number, stripped text)."""
    out = []
    for number, raw in enumerate(text_lines, 1):
        text = strip_comment(raw, marker).strip()
        if text:
            out.append((number, text))
    return out


def check_build(path: str, problems: list[str]) -> None:
    lines = read(path)
    if lines is None:
        problems.append(f"{path} is missing")
        return
    odd_characters(path, lines, problems, MESSAGE)
    stack: list[str] = []   # the block we are inside (at most one deep)
    for number, text in form_lines(lines):
        where = f"{path}:{number}: {text}"
        if text == "}":
            if not stack:
                problems.append(f"{where}\n    a closing brace that closes nothing")
            else:
                stack.pop()
            continue
        if stack:
            if any(re.fullmatch(form, text) for form in BLOCKS[stack[-1]]):
                continue
            problems.append(f"{where}\n    {MESSAGE} (inside {stack[-1]} {{ }})")
            continue
        m = OPEN.fullmatch(text)
        if m:
            stack.append(m.group(1))
            continue
        one = re.fullmatch(r"([a-z.]+)\s*\{\s*(.*?)\s*\}", text)
        if one and ONE_LINE.get(one.group(1)) and re.fullmatch(ONE_LINE[one.group(1)], one.group(2)):
            continue
        if any(re.fullmatch(form, text) for form in TOP):
            continue
        problems.append(f"{where}\n    {MESSAGE}")
    if stack:
        problems.append(f"{path}: the block {stack[-1]} {{ is not closed")


def check_settings(path: str, problems: list[str]) -> None:
    lines = read(path)
    if lines is None:
        problems.append(f"{path} is missing")
        return
    seen = False
    odd_characters(path, lines, problems, "settings.gradle.kts may only hold rootProject.name")
    for number, text in form_lines(lines):
        if re.fullmatch(r'rootProject\.name\s*=\s*"app"', text):
            seen = True
        else:
            problems.append(f'{path}:{number}: {text}\n    settings.gradle.kts may only hold: rootProject.name = "app"')
    if not seen:
        problems.append(f'{path}: it must hold rootProject.name = "app" (the run command starts build/install/app/bin/app)')


def check_properties(path: str, problems: list[str]) -> None:
    lines = read(path)
    if lines is None:
        return   # optional
    for number, raw in enumerate(lines, 1):
        text = raw.strip()
        if not text or text[0] in "#!":
            continue
        if not re.fullmatch(r"kotlin\.code\.style\s*[=:]\s*official", text):
            problems.append(f"{path}:{number}: {text}\n    gradle.properties may only hold kotlin.code.style=official: every other key can "
                            "change what the gate runs (JVM arguments, caches, daemons, console and warning modes, system properties)")


CATALOG_VALUE = VERSION
CATALOG_KEY = r"[A-Za-z][A-Za-z0-9_.\-]*"
CATALOG_LINES = {
    "[versions]": [rf'{CATALOG_KEY}\s*=\s*"{CATALOG_VALUE}"'],
    "[libraries]": [
        rf'{CATALOG_KEY}\s*=\s*"{COORD}"',
        rf'{CATALOG_KEY}\s*=\s*\{{\s*(?:module\s*=\s*"{NAME}:{NAME}"|group\s*=\s*"{NAME}"\s*,\s*name\s*=\s*"{NAME}")'
        rf'(?:\s*,\s*version(?:\.ref)?\s*=\s*"{CATALOG_VALUE}")?\s*\}}',
    ],
    "[bundles]": [rf'{CATALOG_KEY}\s*=\s*\[\s*(?:"{CATALOG_KEY}"(?:\s*,\s*"{CATALOG_KEY}")*)?\s*\]'],
}


def check_catalog(path: str, problems: list[str]) -> None:
    lines = read(path)
    if lines is None:
        return   # optional
    section = ""
    odd_characters(path, lines, problems, "libs.versions.toml may only hold plain entries")
    for number, text in form_lines(lines, "#"):
        if text in CATALOG_LINES:
            section = text
        elif section and any(re.fullmatch(form, text) for form in CATALOG_LINES[section]):
            continue
        else:
            problems.append(f"{path}:{number}: {text}\n    libs.versions.toml may only hold the sections [versions], [libraries] and [bundles] "
                            "with plain entries (no plugins: the plugins are the ones of build.gradle.kts)")


FACTORY_GRADLE_FILES = {"gate.sh", "check_build.py", "test_ids.py", "factory.init.gradle", "libs.versions.toml"}


def check_gradle_dir(problems: list[str]) -> None:
    """gradle/ holds the factory's files and the version catalog: a wrapper, verification metadata, a daemon JVM file or a
    script in it would be read by Gradle or run by someone."""
    for base, dirs, files in os.walk("gradle"):
        for name in dirs:
            problems.append(f"{os.path.join(base, name)}/: gradle/ holds only {', '.join(sorted(FACTORY_GRADLE_FILES))} (no wrapper, no other directory)")
        dirs[:] = []
        for name in files:
            if base != "gradle" or name not in FACTORY_GRADLE_FILES:
                problems.append(f"{os.path.join(base, name)}: gradle/ holds only {', '.join(sorted(FACTORY_GRADLE_FILES))}")
    for name in ("gradlew", "gradlew.bat"):
        if os.path.lexists(name):
            problems.append(f"{name}: there is no Gradle wrapper in this stack: the gate runs the toolbox's pinned Gradle")
    for name in ("buildSrc", "build-logic", "build.gradle", "settings.gradle", "init.gradle", "init.gradle.kts", "init.d"):
        if os.path.lexists(name):
            problems.append(f"{name}: Gradle would read it as code (project code, a Groovy script or an init script): the build is "
                            "build.gradle.kts and settings.gradle.kts, both declarations only")


def main() -> int:
    problems: list[str] = []
    try:
        check_build("build.gradle.kts", problems)
        check_settings("settings.gradle.kts", problems)
        check_properties("gradle.properties", problems)
        check_catalog(os.path.join("gradle", "libs.versions.toml"), problems)
        check_gradle_dir(problems)
    except ValueError as e:
        problems.append(str(e))
    if problems:
        print("build files: not declarations only")
        for p in problems:
            print("  " + p)
        print(f"build.gradle.kts allows: plugins {{ kotlin(\"jvm\") version \"{KOTLIN_VERSION}\"; kotlin(\"plugin.serialization\") version "
              f"\"{KOTLIN_VERSION}\"; application }}, dependencies {{ implementation|api|runtimeOnly|testImplementation|testRuntimeOnly("
              "\"group:artifact:version\" | platform(\"g:a:v\") | kotlin(\"test\") | libs.x) }, kotlin { jvmToolchain(N) }, "
              "application { mainClass.set(\"app.MainKt\") }, tasks.test { useJUnitPlatform() }, group = \"...\", version = \"...\"")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
