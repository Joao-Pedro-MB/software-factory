import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from app.__main__ import main, open_store
from app.adapters.cli import make_cli

CSV = """event_id,user_id,kind,amount_cents,occurred_at
e1,u1,purchase,1250,2026-01-02T03:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e3,u2,view,0,2026-01-03T00:00:00Z
bad,u2,gift,1,2026-01-03T00:00:00Z
"""


def run(*args: str) -> tuple[int, str]:
    """Run the command line as a build without the Postgres service does: no PGHOST, the store is --db."""
    result = CliRunner().invoke(make_cli(open_store), list(args), env={"PGHOST": None})
    return result.exit_code, result.output


def test_ingest_then_report_end_to_end(tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text(CSV, encoding="utf-8")
    db = tmp_path / "events.db"

    code, output = run("ingest", str(source), "--db", str(db))
    assert code == 0
    assert "received=4 inserted=3 duplicates=1 rejected=1" in output
    assert "rejected line 6" in output

    code, output = run("report", "--db", str(db))
    assert code == 0
    assert output.splitlines() == [
        "purchase count=1 total_cents=1250",
        "refund count=1 total_cents=250",
        "view count=1 total_cents=0",
    ]


def test_ingesting_the_same_file_twice_reports_only_duplicates(tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text(CSV, encoding="utf-8")
    db = tmp_path / "events.db"
    run("ingest", str(source), "--db", str(db))
    code, output = run("ingest", str(source), "--db", str(db))
    assert code == 0
    assert "inserted=0 duplicates=4" in output


def test_report_on_a_missing_database_fails(tmp_path: Path) -> None:
    code, _ = run("report", "--db", str(tmp_path / "missing.db"))
    assert code != 0


def test_main_wires_the_real_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["app", "--help"])
    with pytest.raises(SystemExit) as stop:
        main()
    assert stop.value.code == 0
