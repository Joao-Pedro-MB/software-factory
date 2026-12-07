"""Command line: parses arguments, calls the use cases, prints. No business rules here."""

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

import click

from app.adapters.csv_source import parse_events
from app.application.ports import EventStore, StoreUnavailableError
from app.application.use_cases import ingest, report


class StoreOpener(Protocol):
    """Opens the store from the --db path (None when not given); `must_exist` for a command that reads."""

    def __call__(self, db_path: Path | None, *, must_exist: bool) -> AbstractContextManager[EventStore]: ...


def make_cli(open_store: StoreOpener) -> click.Group:
    """Build the command group around a way to open the store (the composition root supplies it)."""

    @click.group()
    def cli() -> None:
        """Ingest events from CSV into a database and report totals."""

    @cli.command("ingest")
    @click.argument("csv_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option(
        "--db",
        "db_path",
        type=click.Path(path_type=Path),
        help="SQLite file; ignored when PGHOST names a server.",
    )
    def ingest_command(csv_file: Path, db_path: Path | None) -> None:
        with csv_file.open(newline="", encoding="utf-8") as handle:
            parsed = parse_events(handle)
        try:
            with open_store(db_path, must_exist=False) as store:
                outcome = ingest(parsed.events, store)
        except StoreUnavailableError as exc:
            raise click.ClickException(str(exc)) from exc
        for rejected in parsed.rejected:
            click.echo(f"rejected line {rejected.line}: {rejected.reason}", err=True)
        click.echo(
            f"received={outcome.received} inserted={outcome.inserted} "
            f"duplicates={outcome.duplicates} rejected={len(parsed.rejected)}"
        )

    @cli.command("report")
    @click.option(
        "--db",
        "db_path",
        type=click.Path(path_type=Path),
        help="SQLite file; ignored when PGHOST names a server.",
    )
    def report_command(db_path: Path | None) -> None:
        try:
            with open_store(db_path, must_exist=True) as store:
                totals = report(store)
        except StoreUnavailableError as exc:
            raise click.ClickException(str(exc)) from exc
        for total in totals:
            click.echo(f"{total.kind.value} count={total.count} total_cents={total.total_cents}")

    return cli
