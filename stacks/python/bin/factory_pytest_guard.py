"""factory_pytest_guard: the pytest plugin the factory loads into the test stage of the Python stack (`factory-py-test` names it with `-p`).

The code under test runs inside the process that reports on it, so a test file can change what pytest reports: a hook in a
`conftest.py` that swallows an `AssertionError` (`pytest_pyfunc_call`), a plugin that rewrites a report, a module that shadows one of
pytest's own. The stack's marker scan refuses the spellings of those it knows; this guard does not read source at all. It looks, once
when collection is over and once when the session ends, at what pytest itself has registered, and it fails the session when

  * a plugin has a hook implementation whose code is not pytest's, pytest-cov's, pluggy's or this file's (a `conftest.py` and a test
    module may hold fixtures; a hook implementation is refused however it was bound: a `def`, an assignment, `import x as
    pytest_pyfunc_call`, `setattr` under a computed name), judged by where the function's code lives and not by what it calls itself; or
  * a module of pytest, pluggy, iniconfig, packaging, coverage or pytest_cov that was loaded comes from outside the interpreter's
    site-packages (a file of the project that took its place).

It fails the session in three ways that do not depend on each other: it sets `session.shouldfail` at the end of collection, it sets
`session.exitstatus` at the end of the session, and it writes a verdict file (`$FACTORY_GUARD_REPORT`, a path outside the project)
that `factory-py-test` reads after pytest has exited, red unless the guard reached the end of the session and found nothing: a test
process that ends in the middle (`os._exit`, however it was spelled) leaves no such verdict. Each problem is also printed as a line that
starts `FACTORY-GUARD:`, which the stage refuses in its output whatever the exit status says.

It also records which tests passed and which failed, by id, for the frozen tests (`factory-py-test` prints them as the one line `FACTORY-TEST-IDS v1
<base64 of zlib(JSON)>`). The id of a test is made when collection is over, from the item and not from a report: the node id of its parent
and the name of the function without its parametrisation (`tests/test_cli.py::TestLoad::test_rejects_bad_utf8`, whatever the `[...]` of a
parametrised case holds, a `::` or a `]` in it included), and a test that passed with n cases of one id is n. A report whose node id is not the one
the test started with (a fixture that rewrote `request.node._nodeid`) and a test that ran without having been collected are problems like a hook
is. A test that failed in its call is `failed`; one that did not pass and did not fail there (an
error in a fixture, a teardown) is in neither list, which the backward run reads as "did not run".

What it cannot see, and the README says so: a hook registered after the last look, results or coverage data written by code that
imports a module under a computed name, a test process that forges the verdict file (a thread or a child process that outlives the session and
writes after the guard did). Standard library and pytest only; it must work with whichever pytest the project locks.
"""
from __future__ import annotations

import json
import os
import re
import site
import sys
import sysconfig

import pytest

REPORT_ENV = "FACTORY_GUARD_REPORT"
REPORT_PATH = os.environ.get(REPORT_ENV)   # read once, when the guard is imported: a test that empties `os.environ` must not take the report away
OWN_MODULES = ("_pytest", "pytest", "pluggy", "iniconfig", "packaging", "coverage", "pytest_cov", "pygments", "py", "exceptiongroup", "tomli")
HOOK_HOMES = ("_pytest", "pytest", "pytest_cov", "pluggy")   # packages whose hook implementations are the runner's own
MAX_LINES = 8
# How pytest begins the one-line message of a call that failed because the test and the code it calls no longer fit together (a name that is not
# there, a module that cannot be imported, a call with other arguments): this says nothing about what the test expects. Any other failure of a call
# (an assertion, `pytest.fail`, an exception the code raised where the test expected a value) is the test's expectation not holding.
MISMATCH = re.compile(r"(?:[\w.]+\.)?(?:ImportError|ModuleNotFoundError|AttributeError|NameError|TypeError)\b")


def site_dirs() -> list[str]:
    """The site-packages directories of this interpreter (a virtual environment's own), as absolute paths."""
    found = {os.path.abspath(sysconfig.get_paths()[key]) for key in ("purelib", "platlib")}
    try:
        found.update(os.path.abspath(p) for p in site.getsitepackages())
        if site.ENABLE_USER_SITE and site.getusersitepackages():   # off in a virtual environment: the project's own interpreter never has it
            found.add(os.path.abspath(site.getusersitepackages()))
    except AttributeError:   # a site module without it
        pass
    return sorted(found)


def under(path: str, directories: list[str]) -> bool:
    here = os.path.abspath(path)
    return any(here == d or here.startswith(d + os.sep) for d in directories)


def own_code(function: object) -> bool:
    """Whether `function`'s code is the runner's: in a package of `HOOK_HOMES` under site-packages, or in this file. What a hook is
    called, and what module it says it belongs to, is not looked at: only the file its code object came from."""
    code = getattr(getattr(function, "__func__", function), "__code__", None)   # a bound method: the function under it
    if code is None:
        return False   # a builtin, a partial, an object with __call__: not a function of the runner's
    file = os.path.abspath(code.co_filename)
    if file == os.path.abspath(__file__):
        return True
    return any(under(file, [os.path.join(d, home) for d in site_dirs()]) for home in HOOK_HOMES)


def label(plugin: object) -> str:
    name = getattr(plugin, "__name__", None) or type(plugin).__name__
    file = getattr(plugin, "__file__", None)
    if not isinstance(file, str):
        file = getattr(sys.modules.get(type(plugin).__module__), "__file__", None)
    where = os.path.relpath(file) if isinstance(file, str) and os.path.abspath(file).startswith(os.getcwd() + os.sep) else None
    return f"{name} ({where})" if where else str(name)


def hook_problems(config: pytest.Config) -> list[str]:
    """One line per registered plugin that implements a hook with code that is not the runner's, naming the plugin and its hooks."""
    manager, found = config.pluginmanager, []
    for plugin in list(manager.get_plugins()):
        names = sorted({caller.name for caller in manager.get_hookcallers(plugin) or []
                        for impl in caller.get_hookimpls() if impl.plugin is plugin and not own_code(impl.function)})
        if names:
            found.append(f"plugin {label(plugin)} implements the hook(s) {', '.join(names)}: a build needs fixtures, not hooks")
    return found


def module_problems() -> list[str]:
    """One line per module of pytest or of what it stands on that was loaded from somewhere other than site-packages."""
    dirs, found = site_dirs(), []
    for name, module in sorted(list(sys.modules.items())):
        if name.split(".")[0] not in OWN_MODULES:
            continue
        file = getattr(module, "__file__", None)
        if isinstance(file, str) and not under(file, dirs):
            found.append(f"module {name} was loaded from {os.path.relpath(file)}, outside site-packages: a file of the project took its place")
    return found


def problems(config: pytest.Config) -> list[str]:
    return hook_problems(config) + module_problems()


class Ids:
    """What ran, by id. `bases`: {node id of an item: its id} made when collection ended; `started`: how many times each node id has started;
    `phases`: the outcomes of the item that is running; `mismatch`: whether the call that failed failed because the test and the code do not fit
    (`MISMATCH`); `passed`: {id: cases}; `failed`: ids with a phase that failed; `errored`: those among them whose setup or teardown failed (an error
    in a fixture), `raised`: those whose call failed with a mismatch: the test did not run as its support code meant it to; `asserting`: those whose
    call failed in any other way (the expectation did not hold); `problems`: what went wrong."""
    bases: dict[str, str] = {}
    started: dict[str, int] = {}
    current: str | None = None
    phases: dict[str, str] = {}
    mismatch = False
    passed: dict[str, int] = {}
    failed: list[str] = []
    errored: list[str] = []
    raised: list[str] = []
    asserting: list[str] = []
    problems: list[str] = []


def base_id(item: pytest.Item) -> str:
    """The id of a test: its parent's node id and the name of its function without a parametrisation (`originalname`), or its node id when it
    has none (a doctest). Not cut out of the node id: a parameter may hold `::`, `[` and `]`."""
    name = getattr(item, "originalname", None)
    parent = getattr(item.parent, "nodeid", None)
    if isinstance(name, str) and name and isinstance(parent, str) and parent:
        return f"{parent}::{name}"
    return item.nodeid


def ids_report(session: pytest.Session | None = None) -> tuple[dict, list[str]]:
    """(the ids that ran, the problems with them). A test with a case that failed is failed, whatever its other cases did. With the `session`
    the ids are held to the items it collected, counted again from the session itself: an id that was never collected, or one that claims more cases
    than there were items for it (a test that wrote into this module's `Ids` from inside the run: the module is the one pytest loaded), is dropped
    and is a problem of its own."""
    failed = set(Ids.failed)
    asserting = set(Ids.asserting)   # a case that failed an assertion makes the id broken, whatever the other cases did
    errored, raised = (set(Ids.errored) & failed) - asserting, (set(Ids.raised) & failed) - asserting
    passed = {i: n for i, n in sorted(Ids.passed.items()) if i not in failed}
    found: list[str] = []
    if session is not None:
        items: dict[str, int] = {}
        for item in session.items:
            items[base_id(item)] = items.get(base_id(item), 0) + 1
        kept = {}
        for i, n in passed.items():
            if i not in items or n > items[i]:
                found.append(f"the ids of the tests that ran are not the ones that were collected: {i[:120]}")
            else:
                kept[i] = n
        passed = kept
        found += [f"a failed id that was never collected: {i[:120]}" for i in sorted(failed) if i not in items]
        failed = {i for i in failed if i in items}
        errored &= failed
        raised &= failed
    return {"passed": passed, "failed": sorted(failed), **({"errored": sorted(errored)} if errored else {}),
            **({"raised": sorted(raised)} if raised else {})}, found


def write_report(found: list[str], finished: bool, ids: dict | None = None) -> None:
    if not REPORT_PATH:
        return
    try:
        with open(REPORT_PATH, "w", encoding="utf-8") as f:
            json.dump({"finished": finished, "problems": found[:MAX_LINES], **({"ids": ids} if ids is not None else {})}, f)
    except OSError:
        pass   # the wrapper then has no verdict, and says so


def say(config: pytest.Config, found: list[str]) -> None:
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    for line in found[:MAX_LINES]:
        text = f"FACTORY-GUARD: {line}"
        if reporter is not None:
            reporter.write_line(text, red=True)
        else:
            print(text, file=sys.__stderr__, flush=True)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    Ids.bases = {item.nodeid: base_id(item) for item in session.items}
    Ids.started, Ids.passed, Ids.failed, Ids.errored, Ids.raised, Ids.asserting, Ids.problems = {}, {}, [], [], [], [], []
    found = problems(session.config)
    write_report(found, finished=False)
    if found:
        say(session.config, found)
        session.shouldfail = "the factory's guard found a problem (see the lines that start FACTORY-GUARD)"


def pytest_runtest_logstart(nodeid: str, location: object) -> None:
    Ids.current, Ids.phases, Ids.mismatch = nodeid, {}, False
    Ids.started[nodeid] = Ids.started.get(nodeid, 0) + 1
    if nodeid not in Ids.bases:
        Ids.problems.append(f"a test ran that was not collected: {nodeid[:120]}")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.nodeid != Ids.current:   # the node id a test started with is the one it is reported under
        Ids.problems.append(f"a test was reported under another node id than the one it started with: {str(Ids.current)[:100]} became {report.nodeid[:100]}")
        return
    if report.when in ("setup", "call", "teardown"):
        Ids.phases[report.when] = report.outcome
    if report.when == "call" and report.outcome == "failed":
        message = getattr(getattr(report.longrepr, "reprcrash", None), "message", "")
        Ids.mismatch = isinstance(message, str) and MISMATCH.match(message) is not None


def pytest_runtest_logfinish(nodeid: str, location: object) -> None:
    base = Ids.bases.get(nodeid)
    phases, Ids.current = Ids.phases, None
    if base is None:
        return
    if "failed" in phases.values():   # a failed setup, call or teardown: an error in a fixture is a failure of the test
        Ids.failed.append(base)
        if phases.get("setup") == "failed" or phases.get("teardown") == "failed":
            Ids.errored.append(base)   # ... which the backward run reads as "did not run" and not as a broken expectation
        elif Ids.mismatch:
            Ids.raised.append(base)
        else:
            Ids.asserting.append(base)
    elif all(phases.get(w) == "passed" for w in ("setup", "call", "teardown")):
        Ids.passed[base] = Ids.passed.get(base, 0) + 1


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    ids, forged = ids_report(session)
    found = problems(session.config) + Ids.problems + forged[:MAX_LINES]
    write_report(found, finished=True, ids=ids)
    if found:
        say(session.config, found)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
