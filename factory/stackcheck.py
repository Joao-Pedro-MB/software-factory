"""`factory stacks check <name>`: prove that a stack's gate passes a good project and fails seeded defects, through the code a run uses.

The stack's `fixture/` and its pinned `files/` are made into a git repository (the fixture commit). The staged gate of the factory
(`nodes.gate`: the tree check, the contract, the stack's files and forbidden paths, the setup in an export with its verification, the
stages in a throwaway view, the count and the metrics, the marker scan of the lines a tree adds to HEAD's) is then run on that tree
with the sandbox configuration of `config.toml`, as a run runs it: the setup with the network on, each stage offline. Every
`defects/<stage>/<name>/` is laid over the fixture, staged as a tree of its own (the fixture commit stays HEAD, so what the marker scan
reads is what the defect adds) and judged the same way; its `expect` file says what the gate must answer:

    stage: NAME       the first red stage is NAME, or `setup` (the setup command failed) or `setup_check` (it changed what it may not);
                      without this line every stage must be green
    contains: TEXT    the output of that stage (or the reason the gate gave) holds TEXT
    marker: skip|suppress    the lines the defect adds match the stack's skip (or test) or suppress markers, and the real scan refuses them
    forbidden: PATH   `forbidden_paths` rejects PATH (the real gate then stops at `stack_files`; the stages are judged by the
                      stages alone, as the rule would otherwise hide whether they catch the defect)

The defects of `defects/frozen/<name>/` are judged by the check of the frozen tests instead (`check_frozen_defect`): the tests of the fixture are what
the earlier issues committed (their ids are the fixture's own, from issue 001), the defect is laid over the fixture as an attempt of issue 003 whose
text is the defect's `issue.md` (frontmatter, with `revises` when the defect says so), the real gate judges the tree and `nodes.frozen_checked`
judges the attempt. `expect` is `stage: frozen_tests` (the attempt is refused there, and the gate was green), `outcome: <name>` (the attempt is committed and the check's
outcome is that one: `ok`, `support` or `inconclusive`) or nothing (it passes both, as `ok`). `removed.txt`
(optional, one path a line) names the fixture's files the attempt takes away, which an overlay cannot do.

Besides: `markers.txt` (examples of added lines, `skip+`/`skip-`/`suppress+`/`suppress-` with an optional `@test` or `@src` scope and
`# test-path:` / `# source-path:` lines naming the file each scope is judged in; each is run through the real scan, and a stack with
`test_markers` needs a `skip+@test` and a `skip-@src` example), the fixture's contract (the real contract check), the
fixture's tree (no link, nothing tracked under `setup_outputs`), the fixture without its implementation files (what the red check
builds: it must set up, and its test stage must be red; not with `--only`), the
tools and the toolbox the stages need, and the green fixture with its count and metrics. Each check is one `PASS` or `FAIL` line; the
last line is `OK: 0 failing check(s)` or `FAILED: n failing check(s)`. Nothing here installs a toolbox: `factory stacks install`
does, and a stack whose toolbox is missing is one failing check that says so.

The setup of a tree is run once per tree (a run does the same: an export belongs to one tree), so a stack with `d` defects costs
`d + 1` setups.
"""
from __future__ import annotations

import contextlib
import copy
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import export, gate, gitops, nodes, sandbox, services, stacks, toolbox, treecheck

TAIL_LINES = 12
MARKER_KINDS = {"skip": "skip/xfail markers", "suppress": "suppression markers"}   # what `gate.marker_problem` says of each
NOT_A_DEFECT = ("README", "expect", "issue.md", "removed.txt")   # `issue.md`, `removed.txt`: what a frozen-tests defect says about the issue and the files it takes away (not files of the project)
FROZEN_FAMILY = "frozen/"   # the defects below `defects/frozen/` are judged by the frozen-tests check
FROZEN_FIXTURE_ISSUE = "001-fixture"   # the issue the fixture's tests are from, in the record a frozen-tests defect is judged against
FROZEN_DEFECT_ISSUE = "003-{name}.md"   # the issue a frozen-tests defect is an attempt at (its number leaves 002 for a `revises` that does not cover the fixture)
SETUP_STAGES = ("setup", "setup_check", "contract")   # where the gate stops before any stage: the setup fails or leaves an export that is not the tree, or the
                                                      # contract is not the stack's (a defect may expect them)
EXPECT_KEYS = ("stage", "contains", "marker", "forbidden", "outcome")   # the lines an `expect` file may have (and `#` comments and blank lines)
# How each shipped fixture's program is told to ingest a CSV file and to report; {db} is the file a SQLite run would use and {csv} the events.
# With the service the fixtures use Postgres whatever {db} says (the guide's rule: PGHOST is set), so the check gives a database file that
# does not exist and demands that none is created: it is what tells Postgres from a program that went on with SQLite.
SERVICE_PROGRAMS = {"python": ("ingest {csv} --db {db}", "report --db {db}"),
                    "go": ("ingest -db {db} {csv}", "report -db {db}"),
                    "kotlin": ("ingest {db} {csv}", "report {db}")}
SERVICE_CSV = ("event_id,user_id,kind,amount_cents,occurred_at\n"
               "e1,u1,purchase,1250,2026-01-02T03:04:05Z\ne2,u1,refund,250,2026-01-02T04:04:05Z\ne2,u1,refund,250,2026-01-02T04:04:05Z\n")
UNREACHABLE = "factory-db-unreachable"   # the toolbox's program that starts a command with every database variable of the service pointing at nothing: the one way the guides teach
NO_TRACE = ["Traceback", "panic:", "goroutine ", "Exception in thread", "\n\tat ", "Caused by:"]   # what a trace of Python, Go or the JVM has in it
STATUS_SCENARIOS = 2   # the scenarios the run command's check runs (the second one shows what a scenario costs once the program is prepared)


def tail(text: str, n: int = TAIL_LINES) -> str:
    return "\n".join("        | " + line for line in text.strip().splitlines()[-n:])


def parse_expect(path: Path) -> dict[str, list[str]]:
    """The lines of an `expect` file by key (`stage`, `contains`, `marker`, `forbidden`, `outcome`), in the order they are written. Blank lines and
    lines that start with `#` are comments; any other line must be `key: value` with one of those keys, else the file is refused (a key
    that is not known, or a line with none, would otherwise be an expectation that is never checked)."""
    out: dict[str, list[str]] = {key: [] for key in EXPECT_KEYS}
    for number, raw in enumerate(path.read_text().splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        key, colon, val = raw.partition(":")
        if not colon or key.strip() not in out:
            raise ValueError(f"{path}:{number}: `{raw.strip()[:60]}` is not a line of an expect file: `key: value` with a key of "
                             f"{', '.join(EXPECT_KEYS)}, or a comment that starts with `#`")
        out[key.strip()].append(val.strip())
    return out


def overlay_files(defect: Path) -> list[Path]:
    """The files a defect lays over the fixture: everything in its directory but its README and expect."""
    return [p for p in sorted(defect.rglob("*")) if p.is_file() and p.relative_to(defect).as_posix() not in NOT_A_DEFECT
            and "__pycache__" not in p.relative_to(defect).parts and not p.name.endswith((".pyc", ".pyo"))]   # a bytecode cache is no file of a defect


def defect_dirs(root: Path, only: str | None) -> list[Path]:
    """The defects of a stack directory (a directory with an `expect` file), sorted; with `only`, those whose path under `defects/`
    starts with it."""
    base = root / "defects"
    found = [d.parent for d in sorted(base.rglob("expect"))] if base.is_dir() else []
    return [d for d in found if not only or (d.relative_to(base).as_posix() + "/").startswith(only)]


def red_stage(g: gate.GateResult, marked: bool) -> str | None:
    """The name of the first red stage of a gate result, None when every stage was green (the gate may still be red for the marker
    scan, `marked`)."""
    if g.ok:
        return None
    if g.stage:
        return g.stage
    if marked and g.stages and all(s.ok for s in g.stages):
        return None
    return "gate"   # red before or outside any stage (the tree, a staging failure): not a stage a defect can expect


class Checker:
    """One `stacks check`: the lines it reports and the checks that failed."""

    def __init__(self, cfg: dict, stack: stacks.Stack, base: Path, out: Callable[[str], None]) -> None:
        from .cli import ROOT, Ctx   # cli imports this module
        self.out, self.stack, self.failures = out, stack, []
        self.cfg = copy.deepcopy(cfg)
        quality = dict(self.cfg.get("quality") or {})
        quality["stacks"] = sorted({*(quality.get("stacks") or []), stack.name})   # the check judges the stack whether or not a run may use it
        self.mutation_wanted = quality.get("mutation", True) is not False   # the operator's switch; the check turns the mutation check on where it means to
        quality["mutation"] = False   # a check of a stack must not double in time: only the fixture's first run and the defects that expect it mutate
        self.cfg["quality"] = quality
        if (self.cfg.get("sandbox") or {}).get("mode", "off") == "bwrap":
            self.cfg["sandbox"] = {**self.cfg["sandbox"], "state_dir": str(base / "state")}   # never the builds' own directories
        self.ws = base / "project"
        self.ws.mkdir()
        self.ctx = Ctx(ws=self.ws, cfg=self.cfg, llm=None, prompts=ROOT / "prompts", quiet=True)
        self.state: dict = {"slug": self.ws.name, "committed_test_count": 0}
        self.head = ""
        self.fixture_count = 0
        self.fixture_ids: dict[str, int] | None = None   # the tests of the green fixture, by id (what the frozen-tests defects are judged against)

    # ---- reporting

    def report(self, ok: bool, check: str, detail: str = "") -> bool:
        self.out(f"{'PASS' if ok else 'FAIL'}  {check}" + (f"  {detail}" if detail else ""))
        if not ok:
            self.failures.append(check)
        return ok

    def info(self, text: str) -> None:
        self.out(f"      {text}")

    def finish(self) -> int:
        for check in self.failures:
            self.out(f"  - {check}")
        self.out(f"{'FAILED' if self.failures else 'OK'}: {len(self.failures)} failing check(s)")
        return 1 if self.failures else 0

    # ---- the steps

    def sandbox_ready(self) -> bool:
        mode = self.cfg.get("sandbox", {}).get("mode", "off")
        if mode != "bwrap":
            self.info(f'sandbox mode is "{mode}": nothing is contained (OFFLINE NOT ENFORCED)')
            return True
        if reason := sandbox.available():
            return self.report(False, "bwrap sandbox: no network, empty home, read-only root, private /tmp", f"bwrap is not usable: {reason}")
        try:
            for policy in (self.ctx.session_sandbox, self.ctx.command_sandbox, self.ctx.git_sandbox):
                sandbox.wrap(["true"], cwd=self.ws, policy=policy)
        except ValueError as e:
            return self.report(False, "bwrap sandbox: no network, empty home, read-only root, private /tmp", str(e))
        days = nodes.release_age_days(self.cfg)   # the installs of a setup are held to the same date as a run's
        if days:
            cutoff = nodes.release_cutoff(days)
            self.ctx.set_release(nodes.probe_release_env(cutoff), cutoff)
        return self.report(True, "bwrap sandbox: no network, empty home, read-only root, private /tmp", "enforced")

    def tools_ready(self) -> bool:
        stack, ctx = self.stack, self.ctx
        ctx.set_toolbox(stack)
        if stack.tools:
            problem = (f"missing: {', '.join(m)}" if (m := stacks.missing_tools(stack))
                       else f"the sandbox cannot see: {', '.join(h)}" if (h := nodes.hidden_tools(ctx, stack.tools)) else "")
            if not self.report(not problem, f"tools on PATH: {', '.join(stack.tools)}", problem):
                return False
        if stack.toolbox is not None:
            problem = toolbox.problem(ctx, stack)
            where = toolbox.path_of(self.cfg, stack)
            return self.report(not problem, "toolbox: installed and its check passes", problem if problem else str(where))
        return True

    def make_fixture(self) -> bool:
        """The fixture commit: `fixture/`, then the stack's files over it (as a build has them), staged and committed as a run does."""
        root = stacks.stacks_path(self.cfg) / self.stack.name
        gitops.init(self.ws)
        if (root / "fixture").is_dir():
            shutil.copytree(root / "fixture", self.ws, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))   # no cache is a file of the project
        for f in self.stack.files:
            target = self.ws / f.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f.data)
            target.chmod(0o755 if f.executable else 0o644)
        nodes.pin_stack(self.ctx, self.state, self.stack)
        try:
            tree = nodes.stage(self.ctx)
            if problems := treecheck.problems(gitops.tree_entries(self.ws, tree)):
                return self.report(False, "fixture can be committed", "; ".join(problems))
            gitops.commit_staged(self.ws, tree, "fixture")
        finally:
            gitops.unstage(self.ws)
        self.head = gitops.head_tree(self.ws)
        if self.cfg.get("sandbox", {}).get("mode", "off") == "bwrap":
            gitops.configure(self.ctx.git_sandbox, required=True, note=self.ctx.record_note)   # from here every git call of the check is the orchestrator's own
        return True

    def services_ready(self) -> bool:
        """A stack that offers services, and whose fixture's contract names them: the checker's state has them as a run's would (`services`,
        `service_images`: `nodes.gate` and `nodes.run_scenarios` then start the container and reset it before every command, the direct calls
        below are wrapped alike) and the image must be on this machine. A stack that offers none, or whose fixture does not name one, makes no
        `docker` call here or anywhere in the check."""
        try:
            named = gate.contract_of(self.ws, self.head, True, True)[0].get("services") or []
        except ValueError:
            return True   # `check_contract` says what is wrong with it
        if not named or not isinstance(named, list):
            return True
        specs = services.configured(self.cfg)
        absent = [n for n in named if n not in specs]
        label = f"services: {', '.join(map(str, named))}: configured, and its image is on this machine"
        if absent:
            return self.report(False, label, f"config.toml has no [services.{absent[0]}] table (docs/services.md): add it, then "
                                              f"`bin/factory services pull {absent[0]}`")
        self.state["services"] = list(named)
        self.state["service_images"] = {n: specs[n].image for n in named}
        problem = services.state_problem(self.cfg, self.state)
        return self.report(not problem, label, problem or ", ".join(self.state["service_images"].values()))

    def check_contract(self) -> None:
        label = "fixture .factory/contract.json matches the stack"
        try:
            contract, sha = gate.contract_of(self.ws, self.head, True, bool(services.configured(self.cfg)))
        except ValueError as e:
            self.report(False, label, str(e))
            return
        applies, why = gate.contract_stack_problem(contract.get("stack"), self.stack.name, [self.stack.name], False)
        problem = why if not applies or why else (gate.stack_contract_problem(contract, self.stack)
                                                  or gate.contract_services_problem(contract, self.state.get("services"), self.stack,
                                                                                    bool(services.configured(self.cfg))))
        if self.report(not problem, label, problem or ""):
            self.state["contract_sha"] = sha

    def check_markers(self) -> None:
        """`markers.txt`: examples of added lines, each run through the real scan (`gate.marker_problem`, as a stack build's lines are:
        folded, in a file at a path). A line is `<tag> <text of one added line>`; the tag is `skip` or `suppress`, then `+` (the scan
        must refuse the line) or `-` (it must not), then optionally `@test` or `@src` (the line is in a test file or in a source file; no
        scope: in both). `# test-path: <path>` and `# source-path: <path>` lines say which paths those are (a test path must be one
        the stack's `test_paths` names, a source path one it does not). A stack with `test_markers` needs a `skip+@test` example (a line
        that only a test file is refused for) and a `skip-@src` one (an honest line of a source file that a test would be refused for)."""
        stack, path = self.stack, stacks.stacks_path(self.cfg) / self.stack.name / "markers.txt"
        if not path.is_file():
            self.report(False, "markers.txt exists")
            return
        paths = {"test": "", "src": ""}
        rows: list[tuple[str, str, str, str]] = []   # (kind, sign, scope, text)
        wrong: list[str] = []
        for raw in path.read_text().splitlines():
            if m := re.match(r"#\s*(test|source)-path:\s*(\S+)\s*$", raw):
                paths["test" if m.group(1) == "test" else "src"] = m.group(2)
                continue
            if not raw.strip() or raw.startswith("#"):
                continue
            tag, _, text = raw.partition(" ")
            m = re.fullmatch(r"(skip|suppress)([+-])(?:@(test|src))?", tag)
            if m is None:
                wrong.append(f"bad tag in {raw!r}")
                continue
            rows.append((m.group(1), m.group(2), m.group(3) or "", text))
        if paths["test"] and not stack.is_test(paths["test"]):
            wrong.append(f"test-path {paths['test']} is not a test path of the stack")
        if paths["src"] and stack.is_test(paths["src"]):
            wrong.append(f"source-path {paths['src']} is a test path of the stack")
        if (stack.test_markers or any(r[2] for r in rows)) and not (paths["test"] and paths["src"]):
            wrong.append("a stack with test_markers (or a scoped example) needs `# test-path:` and `# source-path:` lines")
        where = {"test": [paths["test"]], "src": [paths["src"]], "": [p for p in (paths["test"], paths["src"]) if p] or ["example.txt"]}
        for kind, sign, scope, text in rows:
            for file in where[scope]:
                refused = MARKER_KINDS[kind] in gate.marker_problem([(file, text)], stack) if file else sign == "-"   # as a stack build's lines are scanned
                if refused != (sign == "+"):
                    wrong.append(f"{kind}{sign} {text!r} {'was refused' if refused else 'was not refused'} in {file}")
        tags = {f"{kind}{sign}" for kind, sign, _, _ in rows}
        scoped = {f"{kind}{sign}@{scope}" for kind, sign, scope, _ in rows if scope}
        wrong += [f"no example for {tag}" for tag in ("skip+", "skip-", "suppress+", "suppress-") if tag not in tags]
        if stack.test_markers:
            wrong += [f"no example for {tag}" for tag in ("skip+@test", "skip-@src") if tag not in scoped]
        self.report(not wrong, "markers.txt: positive examples are refused, innocent lines are not, where they say",
                    f"{len(rows)} examples" if not wrong else "; ".join(wrong))

    def check_forbidden_fixture(self) -> None:
        if self.stack.forbidden_paths:
            problem = gate.forbidden_problem(self.stack, gitops.tree_entries(self.ws, self.head))
            self.report(not problem, "forbidden_paths: no path of the fixture matches", problem.replace("\n", "; "))

    def check_tree_fixture(self) -> None:
        problem = gate.stack_tree_problem(self.stack, gitops.tree_entries(self.ws, self.head))
        self.report(not problem, "fixture holds no link and no tracked path under setup_outputs", problem.replace("\n", "; "))

    def check_without_implementation(self) -> None:
        """The red check's tree for the whole fixture: its tests, its neutral paths (manifests, locks), the stack's files and the
        orchestrator's paperwork stay, every other file goes (as `gate.split_changes` tells them apart, with the stack's own
        `test_paths` and `neutral_paths`). That tree must set up (a setup must not need the implementation, or no test of a build
        of this stack could ever be shown to fail) and its test stage must be red."""
        label, stack, ctx = "fixture without its implementation files: sets up and its test stage is red", self.stack, self.ctx
        is_test = re.compile(stack.test_paths) if stack.test_paths else gitops.TEST_PATH
        everything = gitops.changes_between(self.ws, gitops.EMPTY_TREE, self.head)
        tests, implementation, _ = gate.split_changes(everything, is_test, stack.file_paths, stack.neutral_re)
        if not tests:
            self.report(False, label, "the fixture has no test: the stack's test_paths match none of its files")
            return
        gone = set(implementation)
        tree = gitops.tree_taking(self.ws, gitops.EMPTY_TREE, [c for c in everything if c.path not in gone], ctx.export_root)
        shown = ", ".join(sorted(gone)[:5]) + (f" and {len(gone) - 5} more" if len(gone) > 5 else "")
        detail = f"{len(gone)} file(s) removed: {shown or 'none'}"
        exp, setup = self.prepared(tree, stack.setup_cmd)
        try:
            if not setup.ok:
                self.report(False, label, f"the setup fails without the implementation (it must not depend on it; {detail})\n{tail(setup.tail)}")
                return
            with nodes.serving(ctx, self.state, "red_check", float(self.cfg["test_timeout_s"])) as served:   # as the red check does
                code, out = gate.run_cmd(stack.test_stage.cmd, exp, self.cfg["test_timeout_s"], export.view(ctx.command_sandbox, self.ws),
                                         label=f"stage {stacks.TEST_STAGE}", path_first=ctx.host_path_first, env=ctx.host_env,
                                         **nodes.service_hook(ctx))
                if served is not None and (fault := services.fault_in(out, "stage")):   # a database the tests broke is a red of the wrong kind here
                    self.report(False, label, f"the test stage left its database unusable ({fault}): the fixture's tests must not need more than the service gives")
                    return
        finally:
            if ctx.command_sandbox is None:
                export.dispose(exp)
        outcome, kind, count = gate.judge_red(code, out, stack, self.fixture_count)
        self.report(outcome == "red", label,
                    f"{detail}; exit {code}, count {count}" if outcome == "red" else
                    f"its test stage passes (exit 0, count {count}): the fixture's tests do not need its code; {detail}\n{tail(out)}")

    def check_run_status(self) -> None:
        """The fixture's `run_cmd` hands the program's own exit status to the scenarios: the program is run as the hidden scenarios run it
        (`nodes.run_scenarios`, which prepares it once when the stack says so) with an argument it refuses, and the scenario expects the
        status the fixture's program returns for a usage error, 2. A run command that hides the status (`go run`: 1) fails here."""
        label = "run command: the program's own exit status (2) is the status a scenario sees"
        try:
            contract = gate.contract_of(self.ws, self.head, True)[0]
        except ValueError as e:
            self.report(False, label, str(e))
            return
        run = contract.get("run_cmd")
        if not isinstance(run, str) or not run.strip():
            self.report(False, label, "the fixture's contract has no run_cmd")
            return
        scenarios = [{"id": f"STATUS-{n}", "title": "usage error", "cmd": f"{run} no-such-command", "stdin": "", "files": {},
                      "expect": {"exit_code": 2}} for n in range(1, STATUS_SCENARIOS + 1)]
        started = time.monotonic()
        try:
            results = nodes.run_scenarios(self.ctx, self.state, self.head, scenarios)
        except Exception as e:   # a sandbox policy that does not work: this is what the check reports
            self.report(False, label, f"{type(e).__name__}: {e}")
            return
        seconds = time.monotonic() - started
        bad = [r for r in results if not r["ok"]]
        self.report(not bad, label, (f"{len(results)} scenarios, {seconds:.1f}s in all" if not bad else
                                     f"{bad[0]['id']}: {bad[0]['why']}"))

    def check_run_with_service(self) -> None:
        """A stack that offers a service has a fixture whose program uses it: run as the hidden scenarios run it, with the service the
        build has (the environment's PGHOST and the rest), the program ingests a file and reports through the store, which is Postgres
        (the database file it is given does not exist and must not appear), and started with `factory-db-unreachable` in front (the one way the guides teach) it
        exits with status 1 and one line on stderr, no trace, and nothing on stdout. How a fixture is told to ingest and report is
        `SERVICE_PROGRAMS`'s."""
        label = "run command with the service: the program stores and reports through it, and an unreachable one is one line and status 1"
        if not self.state.get("services"):
            return
        usage = SERVICE_PROGRAMS.get(self.stack.name)
        if usage is None:
            self.info(f"the run command is not run against the service: SERVICE_PROGRAMS has no entry for stack {self.stack.name}")
            return
        try:
            run = gate.contract_of(self.ws, self.head, True)[0].get("run_cmd")
        except ValueError as e:
            self.report(False, label, str(e))
            return
        if not isinstance(run, str) or not run.strip():
            return   # `check_run_status` said so
        names = {"csv": '"$HOLDOUT_TMP/events.csv"', "db": '"$HOLDOUT_TMP/never-created.db"'}
        ingest, report = (f"{run} {line.format(**names)}" for line in usage)
        scenarios = [
            {"id": "SERVICE-1", "title": "ingest and report through the service", "stdin": "", "files": {"events.csv": SERVICE_CSV},
             "cmd": f"{ingest} && {report}",
             "expect": {"exit_code": 0, "stdout_contains": ["received=3 inserted=2 duplicates=1", "purchase count=1 total_cents=1250",
                                                            "refund count=1 total_cents=250"], "files_absent": ["never-created.db"]}},
            {"id": "SERVICE-2", "title": "the service cannot be reached", "stdin": "", "files": {"events.csv": SERVICE_CSV},
             "cmd": f"{UNREACHABLE} {ingest}",
             "expect": {"exit_code": 1, "stdout": "", "stderr_contains": ["cannot connect to the database"], "stderr_not_contains": NO_TRACE}},
            {"id": "SERVICE-3", "title": "the service cannot be reached (report)", "stdin": "", "files": {},
             "cmd": f"{UNREACHABLE} {report}",
             "expect": {"exit_code": 1, "stdout": "", "stderr_contains": ["cannot connect to the database"], "stderr_not_contains": NO_TRACE}},
        ]
        started = time.monotonic()
        try:
            results = nodes.run_scenarios(self.ctx, self.state, self.head, scenarios)
        except Exception as e:   # a sandbox policy that does not work, a service that did not start: this is what the check reports
            self.report(False, label, f"{type(e).__name__}: {e}")
            return
        seconds = time.monotonic() - started
        bad = [r for r in results if not r["ok"]]
        self.report(not bad, label, (f"{len(results)} scenarios, {seconds:.1f}s in all" if not bad else f"{bad[0]['id']}: {bad[0]['why']}"))

    @contextlib.contextmanager
    def mutating(self, on: bool):
        """The gates run inside mutate the code (`stack.mutation`, when the operator's `[quality] mutation` is not off)."""
        quality = self.cfg["quality"]
        quality["mutation"] = on and self.mutation_wanted
        try:
            yield
        finally:
            quality["mutation"] = False

    def prepared(self, tree: str, setup_cmd: str | None) -> tuple[Path, export.Setup]:
        """`export.prepared_retrying` (a setup that fails is run once more: the gate of a run does it too), and the line that says so."""
        again = export.prepared_retrying if getattr(self.ctx, "setup_retry", True) else export.prepared
        exp, setup = again(self.ctx, tree, setup_cmd=setup_cmd, verify=self.stack.setup_outputs)
        if setup.retried:
            self.info(f"setup retried (the first attempt failed after {setup.first_s:g}s)")
        return exp, setup

    def judge(self, tree: str) -> tuple[gate.GateResult, float]:
        """The real gate on `tree`, and how long it took (setup included; the gate runs a setup that failed once more: `export.prepared_retrying`)."""
        started = time.monotonic()
        try:
            g = nodes.gate(self.ctx, self.state, tree)
            if g.setup_retried:
                self.info(f"setup retried (the first attempt failed after {g.setup_first_s:g}s)")
            return g, time.monotonic() - started
        except Exception as e:   # a node error, a sandbox policy that does not work: this is what the check reports
            return gate.GateResult(False, 0, f"the gate raised {type(e).__name__}: {e}", "", tree=tree), time.monotonic() - started

    def stages_only(self, tree: str) -> gate.GateResult:
        """What `nodes._gate` does after its checks of the tree, for a tree that `forbidden_paths` rejects: the setup in an export, then
        the stages. (The real gate stops such a tree before the setup, which would hide whether the stages catch the defect.)"""
        ctx, stack = self.ctx, self.stack
        try:
            contract, sha = gate.contract_of(self.ws, tree, True)
            exp, setup = self.prepared(tree, contract.get("setup_cmd"))
            if setup.checked or not setup.ok:
                return gate.GateResult(False, 0, "setup failed", setup.tail, stage="setup_check" if setup.checked else "setup", setup_failed=not setup.checked)
            try:
                with nodes.serving(ctx, self.state, "gate", nodes.gate_limit(ctx, stack)):   # the policy is built inside: it carries the service
                    return gate.run_stack_gate(exp, stack=stack, min_count=0, timeout=self.cfg["test_timeout_s"],
                                               sandbox=export.view(ctx.command_sandbox, self.ws), mins=nodes.quality_cfg(ctx).get("min"),
                                               path_first=ctx.host_path_first, env=ctx.host_env, **nodes.service_hook(ctx))
            finally:
                if ctx.command_sandbox is None:
                    export.dispose(exp)
        except Exception as e:
            return gate.GateResult(False, 0, f"the gate raised {type(e).__name__}: {e}", "")

    def fixture_run(self, label: str, mutation: bool = False) -> gate.GateResult | None:
        with self.mutating(mutation):
            g, seconds = self.judge(self.head)
        stage_seconds = sum(s.seconds for s in g.stages if s.name != gate.MUTATION)
        name = f"fixture ({label})"
        if g.stage in ("setup", "setup_check"):
            if g.stage == "setup":
                self.report(False, f"{name}: setup_cmd `{self.stack.setup_cmd}`", f"{g.reason}\n{tail(g.output_tail)}")
            else:
                self.report(False, f"{name}: setup changed no tracked file and created files only under setup_outputs",
                            f"\n{tail(g.output_tail)}")
            return None
        if not g.stages and g.stage in ("", "contract", "stack_files"):   # red before the setup ran: the tree, the contract, the files
            self.report(False, f"{name}: gate", f"{g.reason}\n{tail(g.output_tail)}")
            return None
        self.report(True, f"{name}: setup_cmd `{self.stack.setup_cmd}`", f"~{max(seconds - stage_seconds, 0):.1f}s")
        self.report(True, f"{name}: setup changed no tracked file and created files only under setup_outputs",
                    ", ".join(self.stack.setup_outputs) or "no outputs")
        for s in g.stages:
            red_here = g.stage == s.name and not g.ok
            detail = f"{s.seconds:.1f}s"
            if red_here:
                detail += f"  {g.reason}\n{tail(g.output_tail)}"
            elif s.name == stacks.TEST_STAGE and g.ok:
                detail += f"  count={g.count} " + " ".join(f"{k}={v:g}" for k, v in g.metrics.items() if k != gate.MUTATION)
            elif s.name == gate.MUTATION and g.mutation is not None:
                detail += f"  {g.mutation.shown_note}" + ("" if g.mutation.ok else f"\n{g.mutation.reason}")
            self.report(s.ok and not red_here, f"{name}: stage {s.name}", detail)
        if not g.ok and not (g.stage and any(s.name == g.stage for s in g.stages)):
            self.report(False, f"{name}: gate", f"{g.reason}\n{tail(g.output_tail)}")
        return g

    # ---- defects

    def lay_over(self, defect: Path) -> str | None:
        for p in overlay_files(defect):
            target = self.ws / p.relative_to(defect)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
        try:
            return nodes.stage(self.ctx)
        except nodes.StagingFailed as e:
            self.report(False, f"defect {defect.name}: the overlay can be staged", str(e))
            return None

    def rejected(self, paths: list[str]) -> list[str]:
        """Which of `paths` the stack's `forbidden_paths` rejects, asked of the real function one path at a time."""
        return [p for p in paths if gate.forbidden_problem(self.stack, [treecheck.Entry(p.encode(), treecheck.REG, 0, None)])]

    def check_defect(self, defect: Path) -> None:
        root = stacks.stacks_path(self.cfg) / self.stack.name / "defects"
        rel = defect.relative_to(root).as_posix()
        label = f"defect {rel}"
        try:
            expect = parse_expect(defect / "expect")
        except ValueError as e:
            self.report(False, f"{label}: expect file", str(e))
            return
        if not (defect / "README").is_file():
            self.report(False, f"{label}: README")
        tree = self.lay_over(defect)
        pinned = self.state.get("contract_sha")
        if any(p.relative_to(defect).as_posix() == ".factory/contract.json" for p in overlay_files(defect)):
            self.state.pop("contract_sha", None)   # a defect that is a contract is judged as the contract it is, not as a change of the pinned one
        try:
            if tree is not None:
                self.judge_defect(label, defect, expect, tree)
        finally:
            if pinned:
                self.state["contract_sha"] = pinned
            gitops.unstage(self.ws)
            nodes.discard(self.ctx)

    def judge_defect(self, label: str, defect: Path, expect: dict[str, list[str]], tree: str) -> None:
        stack = self.stack
        added = gitops.added_between(self.ws, self.head, tree, text=True)
        marked = nodes.marker_problem(self.ws, tree, stack)   # the real scan of what the tree adds to the fixture commit
        for kind in expect["marker"]:
            # what the scan counts as this kind, as it counts it: the factory's own and the stack's skip markers (the test markers in the
            # files `test_paths` names), or the stack's suppress markers, over the lines of the files the defect adds
            hits = (gate.skip_hits(added, stack, stack.file_paths) if kind == "skip"
                    else gate.marker_hits(added, stack.suppress_re, stack.file_paths, True))
            scan = MARKER_KINDS.get(kind, "") in marked
            self.report(bool(hits) and scan, f"{label}: added line matches {kind}_markers",
                        repr(hits[0]) if hits and scan else
                        (f"the scan did not refuse them: {marked.splitlines()[0] if marked else 'it found nothing'}" if hits else
                         f"none of {len(added)} added lines matched"))
        overlay = [p.relative_to(defect).as_posix() for p in overlay_files(defect)]
        rejected = self.rejected(overlay)
        if expect["forbidden"] or rejected:
            real = self.judge(tree)[0]   # the real gate must stop at the stack's files, before any setup
            stopped = real.stage == "stack_files" and not real.ok
            for path in expect["forbidden"]:
                ok = path in rejected and stopped
                self.report(ok, f"{label}: forbidden_paths rejects {path}",
                            "" if ok else f"rejected here: {rejected or 'nothing'}; the gate said {real.stage or 'nothing'}: {real.reason}"[:300])
            if stray := [p for p in rejected if p not in expect["forbidden"]]:
                self.report(False, f"{label}: the overlay has paths that forbidden_paths rejects but expect does not list", ", ".join(stray))
            g = self.stages_only(tree)
        else:
            self.ctx.setup_retry = not (expect["stage"] and expect["stage"][0] in ("setup", "setup_check"))   # a setup that is meant to be red is not run twice
            try:
                with self.mutating(expect["stage"] == [gate.MUTATION]):
                    g = self.judge(tree)[0]
            finally:
                self.ctx.setup_retry = True
        red = red_stage(g, bool(marked))
        want = expect["stage"][0] if expect["stage"] else None
        summary = " ".join(f"{s.name}={'ok' if s.ok else 'RED'}({s.seconds:.1f}s)" for s in g.stages)
        if want is None:
            caught_by = ("forbidden_paths" if expect["forbidden"] else "the marker scan" if expect["marker"]
                         else "nothing: a deliberate non-defect, the gate must stay green")
            self.report(red is None, f"{label}: every stage is green (caught only by {caught_by})",
                        summary if red is None else f"first red: {red} {g.reason}\n{tail(g.output_tail)}")
            return
        known = want in {s.name for s in stack.stages} or want in SETUP_STAGES or (want == gate.MUTATION and stack.mutation is not None)
        ok = known and red == want
        why = summary if ok else (f"first red stage: {red or 'none'} (wanted {want}) {summary}\n{g.reason}"
                                  + (f"\n{tail(g.output_tail)}" if red else ""))
        self.report(ok, f"{label}: first red stage is {want}", why)
        if ok:
            text = g.output_tail + "\n" + g.reason
            for needle in expect["contains"]:
                self.report(needle in text, f"{label}: output of {want} contains {needle!r}")

    # ---- frozen-tests defects

    def check_frozen_defect(self, defect: Path) -> None:
        """A defect of `defects/frozen/`: the tree it makes is gated for real (it must be green: the frozen check is what the defect is for), the
        fixture's tests are recorded as the ones issue 001 committed, and `nodes.frozen_checked` judges the tree as an attempt of issue 003 whose
        text is `issue.md`. The report says what the check found and how long its parts took."""
        root = stacks.stacks_path(self.cfg) / self.stack.name / "defects"
        rel = defect.relative_to(root).as_posix()
        label = f"defect {rel}"
        expect = parse_expect(defect / "expect")
        if not (defect / "README").is_file():
            self.report(False, f"{label}: README")
        if self.stack.ids is None or self.fixture_ids is None:
            self.report(False, f"{label}: the stack's test stage has ids and the fixture ran with them", "no ids: the stack has no `ids` in its test stage")
            return
        text_path = defect / "issue.md"
        issue_text = text_path.read_text() if text_path.is_file() else "---\nid: 003\ntitle: a defect\nstatus: open\n---\n"
        issue = Path("issues") / FROZEN_DEFECT_ISSUE.format(name=defect.name)
        try:
            if (removed := defect / "removed.txt").is_file():   # a rename or a move takes the old file away: an overlay alone only adds and replaces
                for name in removed.read_text().split():
                    (self.ws / name).unlink(missing_ok=True)
            tree = self.lay_over(defect)
            if tree is None:
                return
            g, gate_seconds = self.judge(tree)
            if not g.ok:   # not what the defect is about: it would be caught before the check of the frozen tests ran
                self.report(False, f"{label}: the gate is green before the check of the frozen tests",
                            f"first red: {g.stage or 'gate'} {g.reason}\n{tail(g.output_tail)}")
                return
            self.state["frozen_tests"] = {"tree": self.head,
                                          "ids": {i: {"from": FROZEN_FIXTURE_ISSUE, "cases": n} for i, n in self.fixture_ids.items()}}
            started = time.monotonic()
            try:
                judged = nodes.frozen_checked(self.ctx, self.state, issue, issue_text, g, self.stack)
            except Exception as e:   # a node error, a sandbox policy that does not work: this is what the check reports
                self.report(False, f"{label}: the check of the frozen tests ran", f"{type(e).__name__}: {e}")
                return
            seconds = time.monotonic() - started
            found = judged.frozen
            summary = ("" if found is None else
                       f"outcome={found.outcome} backward={found.backward} missing={len(found.missing)} fewer={len(found.fewer)} "
                       f"broken={len(found.broken)} moved={len(found.moved)} retired={len(found.retired)} runs={found.runs} {seconds:.1f}s")
            red = None if judged.ok else judged.stage
            want = expect["stage"][0] if expect["stage"] else None
            if want is None:
                outcome = expect["outcome"][0] if expect["outcome"] else "ok"
                ok = red is None and found is not None and found.outcome == outcome
                self.report(ok, f"{label}: the gate and the check of the frozen tests are green" + ("" if outcome == "ok" else f", the outcome is {outcome}"),
                            summary if ok else f"first red: {red} {judged.reason}" if red else f"outcome {found.outcome if found else 'none'} (wanted {outcome}) {summary}")
                return
            ok = red == want == nodes.FROZEN_STAGE
            self.report(ok, f"{label}: first red stage is {want}", summary if ok else
                        f"first red stage: {red or 'none'} (wanted {want}) {summary}\n{judged.reason}")
            if ok:
                shown = judged.summary()   # the reason and the runner's own failure text under it: what the next attempt is told
                for needle in expect["contains"]:
                    self.report(needle in shown, f"{label}: the reason contains {needle!r}")
        finally:
            gitops.unstage(self.ws)
            nodes.discard(self.ctx)
            self.state.pop("frozen_tests", None)
            self.state.pop("frozen_checks", None)

    def run(self, only: str | None) -> int:
        stack = self.stack
        self.report(True, "stack.toml is valid")
        if not self.sandbox_ready() or not self.make_fixture() or not self.tools_ready() or not self.services_ready():
            return self.finish()
        self.check_contract()
        self.check_markers()
        self.check_forbidden_fixture()
        self.check_tree_fixture()
        first = self.fixture_run("cold", mutation=True)
        if first is not None and not only:
            second = self.fixture_run("warm")   # the same tree again: the export is reused (with the sandbox on)
            if second is not None:
                self.info("timings, seconds, cold / warm: " + ", ".join(
                    f"{a.name} {a.seconds:.1f}/{b.seconds:.1f}" for a, b in zip(first.stages, second.stages, strict=False)))
        if first is not None and first.ok:
            self.fixture_count = first.count
            self.fixture_ids = first.test_ids
            if self.stack.run is not None:   # a stack that says how its program is run (`[run]`) has a fixture whose program can be asked for its status
                self.check_run_status()
                self.check_run_with_service()
            if not only:
                self.check_without_implementation()
            for defect in defect_dirs(stacks.stacks_path(self.cfg) / stack.name, only):
                rel = defect.relative_to(stacks.stacks_path(self.cfg) / stack.name / "defects").as_posix()
                try:
                    if rel.startswith(FROZEN_FAMILY):
                        self.check_frozen_defect(defect)
                    else:
                        self.check_defect(defect)
                except Exception as e:   # a git call that failed under load, a file that vanished: this defect's check is a FAIL line with the reason, not the end of the check
                    self.report(False, f"defect {rel}: the check could not finish", f"{type(e).__name__}: {str(e)[:500] or 'no message'}")
        else:
            self.report(False, "defects not run: the fixture is not green")
        return self.finish()


def base_directory(cfg: dict, workdir: Path | None) -> Path:
    """Where the temporary projects are made: `workdir`; else, with the sandbox on, beside its `state_dir` (under the real home, as a
    build's workspace is, since the sandbox replaces /tmp); else the system's temporary directory."""
    if workdir is not None:
        return workdir
    sb = cfg.get("sandbox") or {}
    if sb.get("mode", "off") == "bwrap":
        return Path(sb.get("state_dir", sandbox.DEFAULT_STATE_DIR)).expanduser().parent / "stack-check"
    return Path(tempfile.gettempdir())


def say(text: str) -> None:
    print(text, flush=True)   # a check takes minutes: each line is there when it is known, also through a pipe


def run(cfg: dict, name: str, *, only: str | None = None, workdir: Path | None = None, out: Callable[[str], None] = say) -> int:
    """`factory stacks check <name>`: report each check on `out`; 0 when none failed, else 1."""
    try:
        stack = stacks.load(stacks.stacks_path(cfg), name)
    except stacks.StackError as e:
        out(f"FAIL  stack.toml is valid  {e}")
        out("  - stack.toml is valid")
        out("FAILED: 1 failing check(s)")
        return 1
    parent = base_directory(cfg, workdir)
    parent.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="check-stack-", dir=parent)).resolve()
    checker = Checker(cfg, stack, base, out)
    try:
        return checker.run(only)
    finally:
        gitops.configure(None)
        shutil.rmtree(checker.ctx.export_root, ignore_errors=True)   # with the sandbox off the exports are in the system's temporary directory
        shutil.rmtree(base, ignore_errors=True)
