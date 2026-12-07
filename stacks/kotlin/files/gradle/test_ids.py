"""The Kotlin stack's test ids: a stack file (pinned, never edited by a build), run by gradle/gate.sh after Gradle has exited:
`python3 -I gradle/test_ids.py` from the project root.

It reads the JUnit XML files Gradle wrote (`build/test-results/**/TEST-*.xml`) as data and prints, once and unindented, the line
`FACTORY-TEST-IDS v1 <base64 of zlib(JSON)>` with the JSON `{"passed": {id: cases}, "failed": [id]}` that the orchestrator's frozen-tests
check reads. An id is `<file>::<Class>.<method>`: the file under `src/test/kotlin` that declares the class (`class <Simple>` in `package <pkg>`,
read from the code with comments and string literals removed), the class (a nested one as `Outer.Inner`) and the name of the test method, with the
parameter types Gradle adds (`name(Path)`) and the invocation of a parameterised test (`[3]`) taken off. Its cases are the invocations that
passed (a plain test is 1). A test case with a `<failure>` or an `<error>` is failed; a skipped one is in neither list. gate.sh sets
`junit.jupiter.params.displayname.default={displayName}[{index}]` for the test run, so that an invocation of a parameterised test is written
`name(Types)[3]`, which names its method. A case whose name is not the name of a function some test file declares, followed by its parameter types
(an invocation with a name of its own, a repeated test, a dynamic test) belongs to no method we can name: all such cases of a class are
one id, `<file>::<Class>.[dynamic]`.

Every test case must be one a test file declares: a result for a class no file under `src/test/kotlin` declares (a results file a test wrote
itself) is a problem, printed after the line on standard error, with exit status 1. The line is printed whatever the tests did, so that a
red run can be told which of the old tests ran. Exit 0 and no output but the line when everything is as it should be.

Standard library only. What it cannot see, and the README says so: a results file a test writes, or edits, after Gradle did (a process that
outlives the test task), for a class that a test file does declare.
"""
import base64
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zlib

TESTS = os.path.join("src", "test", "kotlin")
RESULTS = os.path.join("build", "test-results")
MAX_XML_BYTES = 64 * 1024 * 1024


DYNAMIC = "[dynamic]"


def strip_kotlin(src: str) -> str:
    """`src` without comments (block comments nest), string literals (plain and raw) and character literals, each replaced by one space with
    its line breaks kept: what is left is the code, whatever a comment or a string says. A name in backticks is kept as it is."""
    out: list[str] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif src.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif src.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            out.append(" " + "\n" * src.count("\n", i, j))
            i = j
        elif src.startswith('"""', i):
            j = src.find('"""', i + 3)
            j = n if j < 0 else j + 3
            while j < n and src[j] == '"':   # a raw string may end in extra quotes
                j += 1
            out.append(" " + "\n" * src.count("\n", i, j))
            i = j
        elif c == "`":
            j = src.find("`", i + 1)
            j = n if j < 0 or "\n" in src[i:j] else j + 1
            out.append(src[i:j])
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            out.append(" ")
            i = min(j + 1, n) if j < n and src[j] == c else j
        else:
            out.append(c)
            i += 1
    return "".join(out)


PACKAGE = re.compile(r"^\s*package\s+([A-Za-z_][\w.]*)", re.MULTILINE)
DECLARED = re.compile(r"(?:^|[\s;{(])(?:class|object)\s+(?:`([^`]+)`|([A-Za-z_]\w*))")
ANNOTATIONS = re.compile(r"((?:@[\w.]+(?::?\s*)(?:\([^()]*(?:\([^()]*\)[^()]*)*\))?\s*)+)(?:(?:public|private|internal|protected|open|final|override|suspend)\b\s*)*$")
TEST_ANNOTATIONS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}
FUNCTION = re.compile(r"\bfun\s+(?:<[^>]*>\s*)?(?:[\w.<>?]+\.)?(?:`([^`\n]+)`|([A-Za-z_]\w*))\s*\(")


def is_test_function(code: str, at: int) -> bool:
    """Whether the `fun` at offset `at` of the (stripped) source carries a test annotation (`@Test`, `@ParameterizedTest`, `@RepeatedTest`,
    `@TestFactory`, `@TestTemplate`, with or without a package in front): a helper function is not a test, so a dynamic test whose display name
    is the name of a helper (`helper()`) is still `[dynamic]`. Annotations on lines before the `fun` count, with their arguments."""
    before = code[max(0, at - 600):at].rstrip()
    m = ANNOTATIONS.search(before)
    return bool(m) and any(a.rsplit(".", 1)[-1] in TEST_ANNOTATIONS for a in re.findall(r"@([\w.]+)", m.group(1)))


def declared_classes(root: str) -> tuple[dict[tuple[str, str], str], set[str]]:
    """({(package, class name): path of the file from the root}, {function names}) for every `class` or `object` and every test `fun` (one with a test
    annotation) a Kotlin file under `src/test/kotlin` declares. Only a class or object at the top level of a file is filed: the results name a test by its
    top-level class and its nesting (`Outer$Inner`), so a nested class or object of the same simple name in another file (a helper object called like a
    test class) takes nothing and cannot take the ids of the real one. The functions of every file are taken together, since a test may be inherited from
    a base class in another. The first file wins for a class two files declare (the compiler refuses that)."""
    found: dict[tuple[str, str], str] = {}
    funs: set[str] = set()
    for here, dirs, files in os.walk(os.path.join(root, TESTS)):
        dirs.sort()
        for name in sorted(files):
            if not name.endswith(".kt"):
                continue
            path = os.path.join(here, name)
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    code = strip_kotlin(f.read())
            except OSError:
                continue
            m = PACKAGE.search(code)
            package = m.group(1) if m else ""
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            depth, seen = 0, 0
            for d in DECLARED.finditer(code):
                at = d.start() + re.search(r"class|object", d.group(0)).start()   # the keyword: the match may begin with the character before it
                depth += code.count("{", seen, at) - code.count("}", seen, at)   # the braces between two declarations: how deep this one is
                seen = at
                if depth <= 0:
                    found.setdefault((package, d.group(1) or d.group(2)), rel)
            funs.update(f.group(1) or f.group(2) for f in FUNCTION.finditer(code) if is_test_function(code, f.start()))
    return found, funs


def method_of(name: str, funs: set[str]) -> str:
    """The test method of a test case name: Gradle writes `method(ParamType, ...)` and, for an invocation of a parameterised test (with the display
    name gate.sh sets), `method(Type)[3]`. A name that is not a function a test file declares and its parameter list is `[dynamic]`."""
    base = re.sub(r"\[\d+\]$", "", name.strip())
    m = re.fullmatch(r"(.*)\([^()]*\)", base, flags=re.DOTALL)
    return m.group(1) if m and m.group(1) in funs else DYNAMIC


def split_class(classname: str) -> tuple[str, list[str]]:
    """(package, [outer class, inner class, ...]) of a class name as the XML writes it (`app.domain.EventTest` or `app.domain.Outer$Inner`)."""
    head, _, tail = classname.rpartition(".")
    return head, tail.split("$")


def ids_of(cases: list[tuple[str, str, str]], classes: dict[tuple[str, str], str], funs: set[str]) -> tuple[dict[str, int], list[str], list[str]]:
    """({id: cases that passed}, [failed ids], [problems]) from (classname, test case name, status) rows (status `passed`, `failed` or `skipped`).
    A row for a class that no test file declares is a problem and gives no id. `funs`: the functions the test files declare. Pure."""
    passed: dict[str, int] = {}
    failed: list[str] = []
    problems: list[str] = []
    for classname, name, status in cases:
        package, parts = split_class(classname)
        file = classes.get((package, parts[0]))
        if file is None:
            problems.append(f"a test result for {classname}, which no file under {TESTS} declares")
            continue
        test_id = f"{file}::{'.'.join(parts)}.{method_of(name, funs)}"
        if status == "failed":
            failed.append(test_id)
        elif status == "passed":
            passed[test_id] = passed.get(test_id, 0) + 1
    failed = list(dict.fromkeys(failed))
    for test_id in failed:   # an id with a failure is failed, whatever else it did
        passed.pop(test_id, None)
    return passed, failed, list(dict.fromkeys(problems))


def read_cases(root: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """The (classname, name, status) of every test case of the XML files under `build/test-results`, and the problems reading them."""
    cases: list[tuple[str, str, str]] = []
    problems: list[str] = []
    for here, dirs, files in os.walk(os.path.join(root, RESULTS)):
        dirs.sort()
        for name in sorted(files):
            if not (name.startswith("TEST-") and name.endswith(".xml")):
                continue
            path = os.path.join(here, name)
            try:
                if os.path.getsize(path) > MAX_XML_BYTES:
                    problems.append(f"{name} is larger than {MAX_XML_BYTES // (1024 * 1024)} MB")
                    continue
                tree = ET.parse(path)
            except (OSError, ET.ParseError) as e:
                problems.append(f"{name} cannot be read as XML ({type(e).__name__})")
                continue
            for case in tree.getroot().iter("testcase"):
                status = ("failed" if case.find("failure") is not None or case.find("error") is not None
                          else "skipped" if case.find("skipped") is not None else "passed")
                cases.append((case.get("classname") or "", case.get("name") or "", status))
    return cases, problems


def line_of(passed: dict[str, int], failed: list[str]) -> str:
    raw = json.dumps({"passed": passed, "failed": failed}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "FACTORY-TEST-IDS v1 " + base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def main() -> int:
    root = os.getcwd()
    cases, problems = read_cases(root)
    classes, funs = declared_classes(root)
    passed, failed, more = ids_of(cases, classes, funs)
    print(line_of(passed, failed))
    problems += more
    for problem in problems[:10]:
        print(f"factory: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
