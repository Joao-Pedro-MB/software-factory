#!/usr/bin/env python3
"""Check that the scenarios of bench/ideas/<id>/ can be satisfied and that they discriminate.

For each idea this runs every scenario of `scenarios.json` against the reference implementation `bench/reference/<id>/ref.py`
(standard library only, written from the brief), the way `holdout.run_scenarios` runs them for a build: `{app}` is replaced by the
reference's command, each scenario gets a new empty working directory and its own `$HOLDOUT_TMP`, and the expectations are the
holdout runner's own (`holdout.run_scenarios` is called, not copied; the factory is not changed).

    python3 bench/check_reference.py                      # the ideas that need no server: ledger sessions inventory ingest-retry tracker
    python3 bench/check_reference.py --ideas ledger -v    # one idea, with the reason of every failure
    python3 bench/check_reference.py --breaks             # also each seeded break of each reference: some scenario must fail
    python3 bench/check_reference.py --ideas orders-pg --pg-image IMAGE   # needs Docker and a local Postgres image (see below)

A *break* is the reference made wrong in one realistic way (`REF_BREAK=<name>`, read by `ref.py`: reload stores duplicates, money
in floating point, a transient failure not retried...). The scenarios bite when at least one of them fails for each break.

`orders-pg` needs a Postgres server. `--pg-image` names an image that is already present locally (nothing is pulled); the checker starts
one throwaway container from it with the factory's own service (`factory.services.start`: `--network none`, `--memory 1g`, a socket
directory, the time zone Asia/Kolkata, removed afterwards) and resets the database before every scenario (`Running.reset`). `{app}` gets
`PGHOST`, `PGUSER`, `PGDATABASE`, `PGSSLMODE`, `DATABASE_URL` and `JDBC_DATABASE_URL` from `Running.env`, as a run's scenarios do.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from factory import holdout, services  # noqa: E402  (the factory's own scenario runner and validator, and its Postgres service)

IDEAS = ("ledger", "sessions", "inventory", "ingest-retry", "tracker")
TIMEOUT = 30   # config.toml: holdout_scenario_timeout_s

# REF_BREAK names understood by each reference: what is wrong with the program, in a word.
BREAKS = {
    "ledger": ["dup", "float", "partial", "overwrite", "asof_exclusive", "daily_gaps", "daily_open", "header_line", "lenient_date",
               "exit0", "int64"],
    "sessions": ["first_copy", "gap_ge", "arrival_order", "tz_naive", "no_reject_file", "abort_on_reject", "tie_rowid",
                 "median_mean", "p95_interp", "dup_ingested", "csv_always_quote", "accept_fraction"],
    "inventory": ["dup", "dup_overwrite", "partial", "asof_exclusive", "no_tiebreak", "negative_every", "pair_by_ref", "same_wh_missing",
                  "export_unsorted", "text_time", "exit0"],
    "ingest-retry": ["no_retry", "retry_permanent", "extra_attempt", "partial_page", "no_resume", "dup_stored", "no_backoff_growth",
                     "retries_reset", "retries_lost_on_error", "malformed_commits", "end_counted", "keep_cr"],
    "tracker": ["cycle_direct", "done_open_dep", "touch_overlap", "iso_week", "no_midnight_split", "flat_precedence", "partial_import",
                "crlf_csv", "byte_id_order", "undo_counter", "undo_reads", "undo_unbounded", "overdue_inclusive", "blocked_any", "missing_first",
                "notfound_exit4", "title_case", "percent_round"],
    "orders-pg": ["lost_update", "lower_wins", "equal_replaces", "local_day", "no_backfill", "not_idempotent", "partial_import",
                  "report_desc", "no_schema_check", "wrong_counts", "unsorted_txn"],
}


def load(idea: str) -> list[dict]:
    d = ROOT / "bench" / "ideas" / idea
    data = holdout.validate(json.loads((d / "scenarios.json").read_text(encoding="utf-8")), 1000)
    if why := holdout.shell_problems(data):
        raise SystemExit(f"{idea}: {why}")
    for sc in data["scenarios"]:
        if "{app}" not in sc["cmd"]:
            raise SystemExit(f"{idea}: scenario {sc['id']} does not use {{app}}")
    return data["scenarios"]


class Pg:
    """One throwaway Postgres container, for orders-pg only: the factory's own service (`factory.services`: the same `docker run`, the
    same `start.sh`, `setup.sql` and `reset.sql` that a run's gates and scenarios get), started for this check and removed afterwards."""

    def __init__(self, image: str):
        self.image = image
        self.cfg = {"services": {"postgres": {"image": image}}}   # `services.start` is given the image too: nothing is pulled
        self.run: services.Running | None = None

    def start(self) -> None:
        try:
            self.run = services.start(self.cfg, "refcheck", "postgres", "refcheck", limit_s=3600, image=self.image)
        except services.ServiceFailed as e:
            raise SystemExit(f"postgres did not start: {e}") from None

    def reset(self) -> None:
        self.run.reset()

    def env(self) -> dict:
        return self.run.env(inside=False)

    def stop(self) -> None:
        if self.run is not None:
            self.run.stop()


def run_idea(idea: str, brk: str, pg: Pg | None, only: set[str]) -> list[dict]:
    """{id, title, ok, why} for every scenario, each in a new empty directory (the sandbox's throwaway overlay, as it were)."""
    app = f"REFAPP=1 python3 -I {HERE / 'reference' / idea / 'ref.py'}"
    out = []
    old = dict(os.environ)
    os.environ.pop("REF_BREAK", None)
    if brk:
        os.environ["REF_BREAK"] = brk
    if pg:
        os.environ.update(pg.env())
    try:
        for sc in load(idea):
            if only and sc["id"] not in only:
                continue
            if pg:
                pg.reset()
            sc = {**sc, "cmd": sc["cmd"].replace("{app}", app)}
            with tempfile.TemporaryDirectory(prefix="ref-cwd-") as cwd:
                out += holdout.run_scenarios(Path(cwd), [sc], TIMEOUT, sandbox=None)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ideas", default=",".join(IDEAS), help="comma-separated ideas (default: the ones that need no server)")
    ap.add_argument("--breaks", action="store_true", help="also run each seeded break; each must make some scenario fail")
    ap.add_argument("--break", dest="one", default="", help="run only this break (REF_BREAK) and print what fails")
    ap.add_argument("--only", default="", help="comma-separated scenario ids")
    ap.add_argument("--pg-image", default="", help="a local Postgres image, for orders-pg")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    ideas = [i for i in a.ideas.split(",") if i]
    only = {i for i in a.only.split(",") if i}
    bad = 0
    pg = None
    try:
        if "orders-pg" in ideas:
            if not a.pg_image:
                raise SystemExit("orders-pg needs --pg-image (an image already present locally; nothing is pulled)")
            pg = Pg(a.pg_image)
            pg.start()
        for idea in ideas:
            t0 = time.time()
            res = run_idea(idea, a.one, pg if idea == "orders-pg" else None, only)
            failed = [r for r in res if not r["ok"]]
            if a.one:
                print(f"{idea} REF_BREAK={a.one}: {len(failed)} of {len(res)} fail: {' '.join(r['id'] for r in failed) or 'NONE'}")
                bad += not failed
            else:
                print(f"{idea}: {len(res) - len(failed)} of {len(res)} pass in {time.time() - t0:.1f}s")
                bad += bool(failed)
            for r in failed if (a.verbose or not a.one) else []:
                print(f"  FAIL {r['id']} {r['title']}: {r['why']}")
            if a.breaks and not a.one:
                for brk in BREAKS.get(idea, []):
                    res = run_idea(idea, brk, pg if idea == "orders-pg" else None, only)
                    caught = [r["id"] for r in res if not r["ok"]]
                    print(f"  break {brk:18} caught by {len(caught):2}: {' '.join(caught) or 'NOTHING'}")
                    bad += not caught
    finally:
        if pg:
            pg.stop()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
