"""The program as a build with the Postgres service runs it: the composition root picks the store.

PGHOST set (the factory sets it) is Postgres, whatever --db says; PGHOST unset is SQLite at --db. A server
that cannot be reached is one line on stderr and status 1, within PGCONNECT_TIMEOUT.
"""

import socket
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from app.__main__ import main, open_store
from app.adapters.cli import make_cli
from app.adapters.pg_store import open_store as open_pg_store
from app.domain.events import EventKind, KindTotal

CSV = """event_id,user_id,kind,amount_cents,occurred_at
e1,u1,purchase,1250,2026-01-02T03:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
"""


def run(*args: str, env: Mapping[str, str | None]) -> Result:
    return CliRunner().invoke(make_cli(open_store), list(args), env=env)


def unreachable(directory: Path) -> dict[str, str]:
    """What `factory-db-unreachable` sets for a program: the variables that name the server."""
    return {"PGHOST": str(directory), "DATABASE_URL": f"postgresql://app@/app?host={directory}"}


def refused_in_one_line(result: Result) -> None:
    """The command was refused: status 1, nothing on stdout, one line on stderr and no traceback."""
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert len(result.stderr.splitlines()) == 1
    assert result.stderr.startswith("Error: ")


def test_with_postgres_the_program_stores_and_reports_there(schema: str, tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text(CSV, encoding="utf-8")
    ignored = tmp_path / "ignored.db"
    env: dict[str, str | None] = {
        "PGOPTIONS": f"-c search_path={schema}"
    }  # the test's own schema; PGHOST and the rest are the factory's

    stored = run("ingest", str(source), "--db", str(ignored), env=env)
    assert stored.exit_code == 0, stored.output
    assert "received=3 inserted=2 duplicates=1 rejected=0" in stored.stdout

    reported = run("report", env=env)  # no --db: Postgres is the store
    assert reported.exit_code == 0, reported.output
    assert reported.stdout.splitlines() == [
        "purchase count=1 total_cents=1250",
        "refund count=1 total_cents=250",
    ]
    assert not ignored.exists()

    with open_pg_store(schema) as store:  # what the program wrote is in the schema, not in a file
        assert store.totals_by_kind() == [
            KindTotal(EventKind.PURCHASE, 1, 1250),
            KindTotal(EventKind.REFUND, 1, 250),
        ]


def test_without_postgres_and_without_a_database_file_the_program_says_so(tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text(CSV, encoding="utf-8")
    result = run("ingest", str(source), env={"PGHOST": None})
    refused_in_one_line(result)
    assert "PGHOST" in result.stderr


def test_an_unreachable_server_is_one_line_and_status_1(tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text(CSV, encoding="utf-8")
    env = unreachable(tmp_path / "no-such-directory")
    for args in (("ingest", str(source)), ("report",)):
        result = run(*args, env=env)
        refused_in_one_line(result)
        assert result.stderr.startswith("Error: cannot connect to the database")


def test_the_entry_point_prints_no_trace_for_an_unreachable_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for name, value in unreachable(tmp_path / "no-such-directory").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["app", "report"])
    with pytest.raises(SystemExit) as stop:
        main()
    captured = capsys.readouterr()
    assert stop.value.code == 1
    assert captured.out == ""
    assert captured.err.startswith("Error: cannot connect to the database")
    assert len(captured.err.splitlines()) == 1


def test_a_server_that_never_answers_is_given_up_at_the_connect_timeout(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    directory = tmp_path_factory.mktemp("silent")  # short: a socket path has a length limit
    with socket.socket(socket.AF_UNIX) as silent:
        silent.bind(str(directory / ".s.PGSQL.5432"))  # accepts the connection and never answers it
        silent.listen()
        env: dict[str, str | None] = {"PGHOST": str(directory), "PGPORT": "5432", "PGCONNECT_TIMEOUT": "2"}
        started = time.monotonic()
        result = run("report", env=env)
        seconds = time.monotonic() - started
    refused_in_one_line(result)
    assert "cannot connect to the database" in result.stderr
    assert 1.5 < seconds < 6, f"gave up after {seconds:.1f} s with PGCONNECT_TIMEOUT=2"
