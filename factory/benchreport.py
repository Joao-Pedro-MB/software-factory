"""`factory bench report <sweep>`: what a sweep's rows say, with the uncertainty a handful of trials leaves.

Per idea and variant: successes over finished trials with a 95% Wilson interval (a success is a trial where every one of
the owner's scenarios passed; a trial that crashed or could not be graded is not a trial of the idea: it is counted and listed
apart and is in no rate, mean or median), the mean scenario pass fraction, outcome counts, cost and wall time per success, the run
metrics `factory stats` shows (from each trial's own run state), how often the factory's own holdout verdict agrees
with the owner's grading, and what the rows record of the builds' quality (median coverage and mutation score, why the
partial builds are partial). Then one comparison per pair of variants: the difference, and whether the intervals overlap.

`bench report A --against B` compares two sweeps (two versions of the factory, or two stacks): per idea and variant a paired
row with the differences A minus B, and a list of the regressions of A against B.

It only reads. The rows and the manifest are data another process wrote: they are read through the validating readers
of `bench.py` (which the report asks not to tidy the file), and every text that reaches a cell is one bounded line that
cannot start a formula or break a table. Only a scenario's count and pass/fail reach the rows, and the report prints
no scenario id at all."""
from __future__ import annotations

import csv
import io
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Callable

from . import bench, sandbox, stats

Z = 1.96   # the 95% two-sided normal quantile
REGRESSION_DROP = 0.1   # a median pass fraction that fell by this much or more is a regression, whatever the intervals say
DECISIVE_TRIALS = 4     # trials a side needs for a regression to be called decisive: the success-rate rule cannot fire with fewer
UNFINISHED_OUTCOMES = ("error", "unknown", "stopped")   # the build never ended by itself (and `crashed (<node>)`: `bench.CRASHED_RE`); `stopped`: the operator at a gate, or the factory itself (`graph.MachineStopped`)
METRICS = ("issues_done", "issues_blocked", "attempts_per_issue", "red_attempt_share", "review_issue_share", "review_rounds",
           "denials_per_session", "interventions", "validation_share")
COLUMNS = ["idea", "variant", "planned", "finished", "successes", "rate", "ci_low", "ci_high", "mean_pass_fraction", "outcomes",
           "cost_usd_total", "cost_per_success", "wall_per_success", "agree", "agreement_n", "factory_pass_owner_fail",
           "factory_fail_owner_pass", "no_factory_verdict", "runs_with_record", *METRICS,
           "stack", "median_pass_fraction", "median_coverage", "median_mutation", "partial_reasons"]
MD_ESCAPE = re.compile(r"([\\|`*_\[\]~])")


def wilson(successes: int, n: int) -> tuple[float, float] | None:
    """The 95% Wilson score interval for `successes` of `n`, as (low, high) in [0, 1]; None when n is 0 (nothing was seen,
    which is not the same as knowing nothing is possible). With p = k/n and z = 1.96:
    centre = (p + z^2/2n) / (1 + z^2/n), half-width = z * sqrt(p(1-p)/n + z^2/4n^2) / (1 + z^2/n)."""
    if n <= 0 or not 0 <= successes <= n:
        return None
    p, z2 = successes / n, Z * Z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def md_cell(text: object) -> str:
    """Text from a file as a Markdown table cell: one line, no formula start, nothing that breaks the table or the page."""
    t = stats.safe_cell(str(text)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return MD_ESCAPE.sub(r"\\\1", t)


def _verdicts(rows: list[dict]) -> dict:
    """Agreement between the factory's own holdout verdict and the owner's grading. The factory's verdict is a pass when
    every holdout scenario it ran passed (`ho_passed == ho_total`, at least one); a trial with no such verdict is left out."""
    out = dict.fromkeys(("agree", "n", "factory_pass_owner_fail", "factory_fail_owner_pass", "none"), 0)
    for r in rows:
        if not r["ho_total"] or r["ho_passed"] is None:
            out["none"] += 1
            continue
        factory = r["ho_passed"] == r["ho_total"]
        out["n"] += 1
        if factory == r["success"]:
            out["agree"] += 1
        elif factory:
            out["factory_pass_owner_fail"] += 1
        else:
            out["factory_fail_owner_pass"] += 1
    return out


def _run_row(cfg: dict, sweep_dir: Path, slug: str) -> dict | None:
    """The trial's own figures, as `factory stats` takes them, or None when its run state is gone or not its own."""
    run = sandbox.run_dir(cfg, (sweep_dir / slug).resolve())
    try:
        state = stats.read_state(run, "state.json")
    except ValueError:
        return None
    if state.get("slug") != slug:
        return None
    sessions = state.get("sessions")
    return stats.row_of(state, slug, stats.read_events(run, "events.jsonl"), sessions if isinstance(sessions, list) else None)


def crashed(row: dict) -> bool:
    """The trial's build never ended by itself: the orchestrator died (outcome `error`, or `crashed (<node>)` when it had saved a state), the state is
    of no known node (`unknown`), or it was stopped (`stopped`: the operator at a gate, or the factory itself because of the machine: the login, a
    service, a tool or an image that is not here). None of these is a trial of the idea."""
    return row.get("outcome") in UNFINISHED_OUTCOMES or bool(bench.CRASHED_RE.fullmatch(str(row.get("outcome"))))


def ungraded(row: dict) -> bool:
    """The build ended (it shipped) but nothing could be graded: no repository, tree or contract, or the grading raised. A build that failed
    before it had a contract is a failed build: it is graded at 0 and counts."""
    return not crashed(row) and row.get("graded_from") == "none" and row.get("outcome") != "failed"


def _group(cfg: dict, sweep_dir: Path, idea: str, variant: str, items: list[dict], rows: dict[str, dict]) -> dict:
    every = [rows[i["slug"]] for i in items if i["slug"] in rows]
    lost = {"crashed": [r for r in every if crashed(r)], "ungraded": [r for r in every if ungraded(r)]}
    apart = {id(r) for rs in lost.values() for r in rs}
    mine = [r for r in every if id(r) not in apart]   # the trials the rate, the mean and the median are made of
    n, wins = len(mine), sum(r["success"] for r in mine)
    cost, wall = sum(r["cost_usd"] for r in every), sum(r["wall_s"] for r in every)   # the money and the time of a crashed trial were spent all the same
    runs = [x for x in (_run_row(cfg, sweep_dir, r["slug"]) for r in mine) if x is not None]
    figures = lambda key: [r[key] for r in mine if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool)]
    median = lambda xs: statistics.median(xs) if xs else None
    return {"idea": idea, "variant": variant, "planned": len(items), "finished": n, "successes": wins,
            "crashed": len(lost["crashed"]), "ungraded": len(lost["ungraded"]),
            "apart": [f"t{r['trial']} ({'crashed' if crashed(r) else 'ungraded'}, {r['outcome']})" for r in every if id(r) in apart],
            "rate": wins / n if n else None, "ci": wilson(wins, n),
            "mean_pass_fraction": sum(r["pass_fraction"] for r in mine) / n if n else None,
            "median_pass_fraction": median([r["pass_fraction"] for r in mine]),
            "median_coverage": median(figures("coverage")), "median_mutation": median(figures("mutation")),
            "stacks": sorted({r["stack"] for r in mine if isinstance(r.get("stack"), str)}),
            "partials": dict(sorted(Counter(c for r in mine for c in r.get("partial_reasons") or []).items())),
            "red_checks": dict(sorted(sum((Counter(r.get("red_checks") or {}) for r in mine), Counter()).items())),
            "mean_session_s": (lambda xs: sum(xs) / len(xs) if xs else None)(figures("session_s")),   # from node_seconds, as the row kept it (older rows: none)
            "mean_gate_s": (lambda xs: sum(xs) / len(xs) if xs else None)(figures("gate_s")),
            "sessions": sum(r.get("sessions") or 0 for r in mine), "denials": sum(r.get("denials") or 0 for r in mine),
            "has_quality": any(k in r for r in mine for k in bench.NEW_ROW_KEYS),
            "per_trial_cost": cost / n if n else None, "per_trial_wall": wall / n if n else None,
            "outcomes": dict(sorted(Counter(r["outcome"] for r in mine).items())),
            "cost": cost, "cost_per_success": cost / wins if wins else None, "wall_per_success": wall / wins if wins else None,
            "agreement": _verdicts(mine), "runs": len(runs),
            "metrics": stats.cells(stats.total_of(runs)) if runs else None}


def build(cfg: dict, sweep: str) -> dict:
    """Everything the report says, as data. BenchError when the sweep is not there or its manifest is not what it should be."""
    shown = stats.line(sweep)[:60]
    sweep_dir = bench.bench_root(cfg) / sweep
    if not bench.SWEEP_RE.fullmatch(sweep) or not sweep_dir.is_dir():
        raise bench.BenchError(f"no sweep {shown!r} in {bench.bench_root(cfg)}")
    manifest = bench.read_manifest(sweep_dir, sweep, reading=True)
    unreadable = list(manifest.get("unreadable", []))   # an item or a row the reader does not understand is listed, and never blocks the rest
    rows = bench.read_rows(sweep_dir, manifest, repair=False, unreadable=unreadable)
    if manifest.get("kind") == "change":   # a sweep of ticket cases has a report of its own
        from . import benchchange
        return benchchange.build_report(sweep, manifest, rows, unreadable)
    groups = [_group(cfg, sweep_dir, i, v, [x for x in manifest["items"] if x["idea"] == i and x["variant"] == v], rows)
              for i in manifest["ideas"] for v in manifest["variants"]]
    commits = Counter(r["factory_commit"] for r in rows.values() if isinstance(r.get("factory_commit"), str))
    return {"sweep": sweep, "profile": manifest["profile"], "planned": len(manifest["items"]), "finished": len(rows),
            "ideas": manifest["ideas"], "variants": manifest["variants"], "groups": groups,
            "fingerprints": manifest.get("fingerprints") or {}, "stack": manifest.get("stack"),
            "commits": [c for c, _ in commits.most_common()], "unreadable": unreadable}


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def _apart(ka: int, na: int, kb: int, nb: int) -> bool:
    """Whether the 95% Wilson intervals of `ka` of `na` and `kb` of `nb` do not overlap."""
    (alo, ahi), (blo, bhi) = wilson(ka, na), wilson(kb, nb)
    return not (alo <= bhi and blo <= ahi)


def smallest_fall(na: int, nb: int) -> tuple[int, int] | None:
    """The fall of the success rate (A below B) that the success-rate rule can see with `na` trials in A and `nb` in B, as (A's successes, B's
    successes) with the smallest difference of rates; None when no fall separates the intervals at those counts."""
    if na <= 0 or nb <= 0:
        return None
    found = [(kb / nb - ka / na, ka, kb) for ka in range(na + 1) for kb in range(nb + 1) if ka / na < kb / nb and _apart(ka, na, kb, nb)]
    return min(found)[1:] if found else None


def what_the_rule_shows(na: int, nb: int) -> str:
    """One sentence for a pair: what the success-rate rule (a fall with the intervals apart) can show at these trial counts."""
    fall = smallest_fall(na, nb)
    if fall is None:
        return f"{na} and {nb} trials: the success-rate rule cannot fire at these counts, only the median rule can"
    ka, kb = fall
    return f"{na} and {nb} trials: the success-rate rule fires for {ka}/{na} against {kb}/{nb} or a bigger fall"


def rule_table(counts: tuple[int, ...] = (1, 3, 5, 10)) -> str:
    """The table of the README (`n` trials on each side): what each rule can show. Made from `wilson`, so that the README says what the code does."""
    out = ["| trials a side | success-rate rule (a fall with the intervals apart) | smallest fall it can show | median rule (median pass fraction down by "
           f"{REGRESSION_DROP:g}) | a regression is |", "|---|---|---|---|---|"]
    for n in counts:
        fall = smallest_fall(n, n)
        shown = "never" if fall is None else f"{fall[0]} of {n} against {fall[1]} of {n}"
        out.append(f"| {n} | {'can fire' if fall else 'cannot fire'} | {shown} | can fire | "
                   + ("decisive" if n >= DECISIVE_TRIALS else "labelled `not decisive`") + " |")
    return "\n".join(out)


def _rate_text(g: dict) -> str:
    if not g["finished"]:
        return "no finished trials"
    lo, hi = g["ci"]
    return f"{g['successes']}/{g['finished']} ({_pct(g['rate'])}; 95% Wilson {_pct(lo)}-{_pct(hi)})"


def _fig(x: float | None) -> str:
    return "" if x is None else f"{x:.1f}"


def _usd(x: float | None, fmt: str) -> str:
    return "no success" if x is None else fmt.format(x)


def comparison(a: dict, b: dict) -> tuple[str, str]:
    """(difference, verdict) of variant `a` against `b` on one idea. Different is said only when the intervals are apart."""
    if not a["finished"] or not b["finished"]:
        empty = a if not a["finished"] else b
        return "", f"no finished trial of {md_cell(empty['variant'])}: nothing to compare"
    diff = (a["rate"] - b["rate"]) * 100
    (alo, ahi), (blo, bhi) = a["ci"], b["ci"]
    gap = f"{diff:+.1f} pp"
    if alo <= bhi and blo <= ahi:
        return gap, ("the intervals overlap: these trials cannot be told apart; the data do not show either variant is better "
                     "(nor that they are the same)")
    higher, lower = (a, b) if diff > 0 else (b, a)
    return gap, f"the intervals do not overlap: {md_cell(higher['variant'])} is higher than {md_cell(lower['variant'])}"


def markdown(rep: dict) -> str:
    if rep.get("kind") == "change":
        from . import benchchange
        return benchchange.markdown(rep)
    groups = rep["groups"]
    out = [f"# Bench report: {md_cell(rep['sweep'])}", ""]
    if rep["profile"]:
        out += [f"Profile: {md_cell(rep['profile'])}.", ""]
    out += [f"{rep['finished']} of {rep['planned']} trials finished."
            + ("" if rep["finished"] else " There are no finished trials, so there is nothing to report yet."), ""]
    if lost := [g for g in groups if g["apart"]]:
        out += ["Not in any rate, mean or median below (a trial that crashed, or that could not be graded, is not a trial of the idea):", ""]
        out += [f"- {md_cell(g['idea'])} ({md_cell(g['variant'])}): {md_cell(', '.join(g['apart']))}" for g in lost]
        out.append("")
    if rep.get("unreadable"):
        out += ["Not readable, so in no rate below (a trial that has no readable row is counted as not finished; `bench resume` builds it):", ""]
        out += [f"- {md_cell(t)}" for t in rep["unreadable"][:20]] + ([f"- ... and {len(rep['unreadable']) - 20} more"] if len(rep["unreadable"]) > 20 else [])
        out.append("")
    if not rep["finished"]:
        return "\n".join(out) + "\n"
    out += ["## Success rate", "",
            "| idea | variant | finished | successes (95% Wilson interval) | mean pass fraction | outcomes | $ per success | wall s per success |",
            "|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if not g["finished"]:
            out.append(f"| {md_cell(g['idea'])} | {md_cell(g['variant'])} | 0 of {g['planned']} trials finished"
                       + (f" ({g['crashed']} crashed, {g['ungraded']} ungraded)" if g["crashed"] or g["ungraded"] else "") + " | no finished trials | | | | |")
            continue
        outcomes = "; ".join(f"{k} {v}" for k, v in g["outcomes"].items())
        out.append(f"| {md_cell(g['idea'])} | {md_cell(g['variant'])} | {g['finished']} of {g['planned']}"
                   + (f" (+ {g['crashed']} crashed, {g['ungraded']} ungraded)" if g["crashed"] or g["ungraded"] else "") + f" | {_rate_text(g)} "
                   f"| {g['mean_pass_fraction']:.2f} | {md_cell(outcomes)} | {_usd(g['cost_per_success'], '{:.2f}')} "
                   f"| {_usd(g['wall_per_success'], '{:.0f}')} |")
    out += ["", "## Run metrics", "", "From each trial's own run record, as `factory stats` computes them; a trial whose record is "
            "gone is left out of its row.", "",
            "| idea | variant | runs with a record | " + " | ".join(stats.HEADERS[k] for k in METRICS) + " |",
            "|---|---|---|" + "---|" * len(METRICS)]
    for g in groups:
        if g["metrics"]:
            out.append(f"| {md_cell(g['idea'])} | {md_cell(g['variant'])} | {g['runs']} of {g['finished']} | "
                       + " | ".join(md_cell(g["metrics"][k]) for k in METRICS) + " |")
    if any(g["has_quality"] for g in groups):
        out += ["", "## What the builds recorded", "", "From each trial's row: the stack it was built with, the median coverage and "
                "mutation score the gate measured (blank: none was measured), why the partial builds are partial (a count of builds "
                "per reason), the outcomes of the red check, the sessions and the calls they were denied, and the mean seconds per trial "
                "spent in sessions and in the gate (every stage, the setup and the mutation check). Rows written before "
                "these fields existed are blank.", "",
                "| idea | variant | stack | median coverage % | median mutation score % | partial reasons | red checks | sessions | denied calls | mean session s | mean gate s |",
                "|---|---|---|---|---|---|---|---|---|---|---|"]
        for g in groups:
            if g["finished"]:
                out.append(f"| {md_cell(g['idea'])} | {md_cell(g['variant'])} | {md_cell(', '.join(g['stacks']))} "
                           f"| {_fig(g['median_coverage'])} | {_fig(g['median_mutation'])} "
                           f"| {md_cell('; '.join(f'{k} {v}' for k, v in g['partials'].items()))} "
                           f"| {md_cell('; '.join(f'{k} {v}' for k, v in g['red_checks'].items()))} | {g['sessions']} | {g['denials']} "
                           f"| {_fig(g['mean_session_s'])} | {_fig(g['mean_gate_s'])} |")
    out += ["", "## Agreement between the factory's own holdouts and the owner's grading", "",
            "Definition: the factory's own holdout verdict is a pass when every one of its holdout scenarios passed; the owner's "
            "grading is a pass when every one of the owner's scenarios passed. A trial agrees when the two verdicts are the same. "
            "A trial with no factory verdict (the run never reached its holdouts) is left out and counted separately.", "",
            "| idea | variant | agree | factory pass, owner fail | factory fail, owner pass | no factory verdict |", "|---|---|---|---|---|---|"]
    for g in groups:
        if g["finished"]:
            a = g["agreement"]
            out.append(f"| {md_cell(g['idea'])} | {md_cell(g['variant'])} | {a['agree']} of {a['n']} "
                       f"| {a['factory_pass_owner_fail']} | {a['factory_fail_owner_pass']} | {a['none']} |")
    out += ["", "## Variant comparison", ""]
    if len(rep["variants"]) < 2:
        out += ["This sweep has only one variant: nothing to compare.", ""]
    else:
        out += ["Difference in success rate, first minus second, in percentage points, with the 95% Wilson intervals compared. "
                "A difference is claimed only when the two intervals are apart.", "",
                "| idea | first | second | difference | verdict |", "|---|---|---|---|---|"]
        for idea in rep["ideas"]:
            by = {g["variant"]: g for g in groups if g["idea"] == idea}
            names = rep["variants"]
            for i, first in enumerate(names):
                for second in names[i + 1:]:
                    gap, verdict = comparison(by[first], by[second])
                    out.append(f"| {md_cell(idea)} | {md_cell(first)} | {md_cell(second)} | {gap} | {verdict} |")
        out.append("")
    out += ["## Reading this", "",
            "- A success is a trial where every one of the owner's scenarios passed. A trial that failed, or never scaffolded, "
            "counts as a failure; a trial not yet finished is not counted at all. A trial that crashed (the orchestrator died, or the build "
            "never ended) or that could not be graded is not a failure of the idea: it is in no rate, mean or median, and is listed above.",
            "- The interval is the 95% Wilson score interval for the success rate. With a few trials it is wide: a rate of 3/3 "
            "is compatible with a true rate well under 100%.",
            "- Overlapping intervals mean the sweep cannot tell the variants apart, not that they are equal. Non-overlap is a "
            "conservative test of a difference.",
            "- $ and wall seconds per success are the total of every finished trial, failures included, divided by the number of "
            "successes.", ""]
    return "\n".join(out)


def csv_text(rep: dict) -> str:
    if rep.get("kind") == "change":
        from . import benchchange
        return benchchange.csv_text(rep)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    for g in rep["groups"]:
        if not g["finished"]:
            continue
        a, ci, m = g["agreement"], g["ci"], g["metrics"] or {}

        def f(x: float | None, fmt: str) -> str:
            return "" if x is None else fmt.format(x)
        cells = {"idea": g["idea"], "variant": g["variant"], "planned": g["planned"], "finished": g["finished"],
                 "successes": g["successes"], "rate": f(g["rate"], "{:.4f}"), "ci_low": f(ci[0], "{:.4f}"), "ci_high": f(ci[1], "{:.4f}"),
                 "mean_pass_fraction": f(g["mean_pass_fraction"], "{:.4f}"),
                 "outcomes": "; ".join(f"{k} {v}" for k, v in g["outcomes"].items()), "cost_usd_total": f"{g['cost']:.2f}",
                 "cost_per_success": f(g["cost_per_success"], "{:.2f}"), "wall_per_success": f(g["wall_per_success"], "{:.1f}"),
                 "agree": a["agree"], "agreement_n": a["n"], "factory_pass_owner_fail": a["factory_pass_owner_fail"],
                 "factory_fail_owner_pass": a["factory_fail_owner_pass"], "no_factory_verdict": a["none"],
                 "runs_with_record": g["runs"], **{k: m.get(k, "") for k in METRICS},
                 "stack": ", ".join(g["stacks"]), "median_pass_fraction": f(g["median_pass_fraction"], "{:.4f}"),
                 "median_coverage": f(g["median_coverage"], "{:.1f}"), "median_mutation": f(g["median_mutation"], "{:.1f}"),
                 "partial_reasons": "; ".join(f"{k} {v}" for k, v in g["partials"].items())}
        w.writerow([stats.safe_cell(str(cells[k])) for k in COLUMNS])
    return out.getvalue()


# ---- two sweeps against each other

def _delta(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _signed(x: float | None, fmt: str) -> str:
    return "" if x is None else format(x, fmt)


def _verdict(a: dict, b: dict) -> str:
    """Whether the 95% intervals of the two success rates are apart, and which is higher when they are (A: the sweep under test, B: the baseline)."""
    if not a["finished"] or not b["finished"]:
        return ""
    (alo, ahi), (blo, bhi) = a["ci"], b["ci"]
    if alo <= bhi and blo <= ahi:
        return "intervals overlap: not told apart"
    return "intervals apart: " + ("A" if a["rate"] > b["rate"] else "B") + " is higher"


def regression_reasons(a: dict, b: dict) -> list[str]:
    """Why group `a` (the sweep under test) is worse than `b` (the baseline), as texts; empty when it is not. Two rules, from the design:
    the success rate fell and the 95% intervals do not overlap, or the median pass fraction fell by `REGRESSION_DROP` or more."""
    if not a["finished"] or not b["finished"]:
        return []
    out = []
    (alo, ahi), (blo, bhi) = a["ci"], b["ci"]
    label = "" if min(a["finished"], b["finished"]) >= DECISIVE_TRIALS else (
        f" [not decisive: {what_the_rule_shows(a['finished'], b['finished'])}]")   # computed from the two counts: a fall the rule has just fired for is not "cannot fire"
    if a["rate"] < b["rate"] and not (alo <= bhi and blo <= ahi):
        out.append(f"success rate fell from {_pct(b['rate'])} ({b['successes']}/{b['finished']}) to {_pct(a['rate'])} "
                   f"({a['successes']}/{a['finished']}) and the 95% intervals do not overlap" + label)
    drop = b["median_pass_fraction"] - a["median_pass_fraction"]
    if drop >= REGRESSION_DROP - 1e-9:
        out.append(f"median pass fraction fell by {drop:.2f} (from {b['median_pass_fraction']:.2f} to {a['median_pass_fraction']:.2f})"
                   + label)
    return out


def not_comparable(a: dict, b: dict, ga: dict, gb: dict) -> dict[tuple[str, str], list[str]]:
    """Why a pair of the two sweeps is not like for like, by (idea, variant): the idea's text or scenarios differ (the two fingerprints), or a
    sweep has no fingerprint for it (a manifest from before they were kept: nothing says the idea is the same), or the two were built on
    another stack. Such a pair is shown, and is never a regression."""
    out: dict[tuple[str, str], list[str]] = {}
    for key in ga:
        if key not in gb:
            continue
        idea, reasons = key[0], []
        pa, pb = a["fingerprints"].get(idea), b["fingerprints"].get(idea)
        if pa is None or pb is None:
            reasons.append("the fingerprint of the idea is not recorded in " + " or ".join(n for n, f in (("A", pa), ("B", pb)) if f is None)
                           + ": nothing says its text and scenarios are the same")
        elif pa != pb:
            reasons.append("the idea's text or scenarios differ between the two sweeps")
        sa, sb_ = ga[key]["stacks"], gb[key]["stacks"]
        if sa and sb_ and sa != sb_:
            reasons.append(f"built on another stack (A: {', '.join(sa) or 'not recorded'}; B: {', '.join(sb_) or 'not recorded'})")
        elif not (sa and sb_) and a.get("stack") != b.get("stack"):
            reasons.append(f"the sweeps were run on another stack (A: {a.get('stack') or 'none'}; B: {b.get('stack') or 'none'})")
        if reasons:
            out[key] = reasons
    return out


def compare(cfg: dict, sweep: str, against: str) -> dict:
    """Sweep `sweep` against the baseline `against`, as data: a pair for every idea and variant both ran, what only one ran, the
    ideas whose text or scenarios changed between them (their numbers are not like for like) and the regressions. BenchError when a
    sweep is not there or is not what it should be."""
    a, b = build(cfg, sweep), build(cfg, against)
    if a.get("kind") == "change" or b.get("kind") == "change":
        raise bench.BenchError("--against compares sweeps of ideas: a sweep of ticket cases is read with its own report, and two are not compared yet")
    gb = {(g["idea"], g["variant"]): g for g in b["groups"]}
    ga = {(g["idea"], g["variant"]): g for g in a["groups"]}
    pairs = []
    why = not_comparable(a, b, ga, gb)
    for key, x in ga.items():
        y = gb.get(key)
        if y is None:
            continue
        reasons = why.get(key, [])
        pairs.append({"idea": key[0], "variant": key[1], "a": x, "b": y, "not_comparable": reasons,
                      "d_rate": _delta(x["rate"], y["rate"]), "d_mean": _delta(x["mean_pass_fraction"], y["mean_pass_fraction"]),
                      "d_cost": _delta(x["per_trial_cost"], y["per_trial_cost"]), "d_wall": _delta(x["per_trial_wall"], y["per_trial_wall"]),
                      "d_mutation": _delta(x["median_mutation"], y["median_mutation"]),
                      "verdict": _verdict(x, y),
                      "regressions": [] if reasons else regression_reasons(x, y),   # a pair that is not like for like is not a regression
                      "shows": what_the_rule_shows(x["finished"], y["finished"])})
    changed = sorted(i for i in set(a["fingerprints"]) & set(b["fingerprints"]) if a["fingerprints"][i] != b["fingerprints"][i])
    return {"a": a, "b": b, "pairs": pairs, "not_comparable": [(p["idea"], p["variant"], r) for p in pairs for r in p["not_comparable"]], "only_a": [f"{i}/{v}" for i, v in ga if (i, v) not in gb],
            "only_b": [f"{i}/{v}" for i, v in gb if (i, v) not in ga], "changed": changed,
            "regressions": [(p["idea"], p["variant"], r) for p in pairs for r in p["regressions"]]}


def _lost(g: dict) -> str:
    return f"{g['crashed']} + {g['ungraded']}" if g["crashed"] or g["ungraded"] else "0"


def compare_markdown(cmp: dict) -> str:
    a, b = cmp["a"], cmp["b"]
    shown = lambda r: md_cell(", ".join(c[:12] for c in r["commits"]) or "not recorded")
    out = [f"# Bench comparison: {md_cell(a['sweep'])} against {md_cell(b['sweep'])}", "",
           f"A is {md_cell(a['sweep'])} (the sweep under test) and B is {md_cell(b['sweep'])} (the baseline). Every difference is A minus B. "
           f"A regression is a place where A is worse than B.", "",
           f"- factory commit of A: {shown(a)}; of B: {shown(b)}",
           f"- trials finished: A {a['finished']} of {a['planned']}, B {b['finished']} of {b['planned']}", ""]
    if cmp["changed"]:
        out += [f"**Not like for like:** the text or the scenarios of {md_cell(', '.join(cmp['changed']))} differ between the two sweeps, "
                "so the numbers for these ideas compare two different tests.", ""]
    out += ["## Regressions of A against B", ""]
    if cmp["regressions"]:
        out += [f"- {md_cell(i)} ({md_cell(v)}): {md_cell(r)}" for i, v, r in cmp["regressions"]]
        if any("not decisive" in r for _, _, r in cmp["regressions"]):
            out += ["", f"A regression marked `not decisive` rests on fewer than {DECISIVE_TRIALS} trials a side: the median of a few builds, one "
                    "of which can move it. It is a reason to run more trials of that idea, not a finding."]
    else:
        out.append("None found. (That is not a proof that nothing got worse: with a few trials the intervals are wide.)")
    if cmp["not_comparable"]:
        out += ["", "## Not comparable", "", "These pairs are in the table below but are never listed as regressions (nor as improvements): the two "
                "sweeps did not test the same thing.", ""]
        out += [f"- {md_cell(i)} ({md_cell(v)}): {md_cell(r)}" for i, v, r in cmp["not_comparable"]]
    out += ["", "## Paired results", "",
            "| idea | variant | stack A | stack B | successes A | successes B | intervals | success rate difference (pp) | mean pass fraction difference "
            "| $ per trial difference | wall s per trial difference | median mutation score difference | crashed or ungraded (A / B) | what the rule can show |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in cmp["pairs"]:
        x, y = p["a"], p["b"]
        if not x["finished"] or not y["finished"]:
            out.append(f"| {md_cell(p['idea'])} | {md_cell(p['variant'])} | | | {x['successes']}/{x['finished']} | {y['successes']}/{y['finished']} "
                       f"| no finished trial on one side: nothing to compare | | | | | | {_lost(x)} / {_lost(y)} | |")
            continue
        out.append(f"| {md_cell(p['idea'])} | {md_cell(p['variant'])} | {md_cell(', '.join(x['stacks']))} | {md_cell(', '.join(y['stacks']))} "
                   f"| {_rate_text(x)} | {_rate_text(y)} | {p['verdict']} | {_signed(None if p['d_rate'] is None else p['d_rate'] * 100, '+.1f')} "
                   f"| {_signed(p['d_mean'], '+.2f')} | {_signed(p['d_cost'], '+.2f')} | {_signed(p['d_wall'], '+.0f')} | {_signed(p['d_mutation'], '+.1f')} "
                   f"| {_lost(x)} / {_lost(y)} | {md_cell(p['shows'])} |")
    for label, names in (("A", cmp["only_a"]), ("B", cmp["only_b"])):
        if names:
            out += ["", f"Only in {label}, not compared: {md_cell(', '.join(names))}."]
    out += ["", "## Reading this", "",
            "- The intervals are 95% Wilson intervals of the success rate. Overlapping intervals mean the two sweeps cannot be told apart.",
            f"- A regression is listed when the success rate fell and the intervals do not overlap, or when the median pass fraction fell by "
            f"{REGRESSION_DROP:g} or more. The first rule cannot fire below {DECISIVE_TRIALS} trials a side, so a regression on fewer is the second "
            "rule alone and is marked `not decisive` (the last column says what the first rule can show at the pair's counts).",
            "- Trials that crashed or could not be graded are in no rate, mean or median: the column before the last counts them (crashed + "
            "ungraded). A rise on one side is worth a look in its own right.",
            "- The differences of $ and wall seconds are of means per finished trial, failures included; of the mutation score, of medians.", ""]
    return "\n".join(out)


def compare_csv(cmp: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["idea", "variant", "successes_a", "finished_a", "successes_b", "finished_b", "d_rate", "d_mean_pass_fraction", "d_cost_per_trial",
                "d_wall_per_trial", "d_median_mutation", "regression", "not_comparable"])
    for p in cmp["pairs"]:
        x, y = p["a"], p["b"]
        cells = [stats.safe_cell(p["idea"]), stats.safe_cell(p["variant"]), x["successes"], x["finished"], y["successes"], y["finished"], _signed(p["d_rate"], "+.4f"),
                 _signed(p["d_mean"], "+.4f"), _signed(p["d_cost"], "+.4f"), _signed(p["d_wall"], "+.1f"), _signed(p["d_mutation"], "+.1f"),
                 stats.safe_cell("; ".join(p["regressions"])), stats.safe_cell("; ".join(p["not_comparable"]))]   # the figures are ours: a signed number is not a formula
        w.writerow(cells)
    return out.getvalue()


def _write(dest: Path, name: str, text: str) -> None:
    tmp = dest / (name + ".tmp")
    tmp.write_text(text)
    tmp.replace(dest / name)


def main_report(load_config: Callable[[str | None], dict], args) -> int:
    try:
        if against := getattr(args, "against", None):
            cmp = compare(load_config(None), args.sweep, against)
            md, table, name = compare_markdown(cmp), compare_csv(cmp), "comparison"
        else:
            rep = build(load_config(None), args.sweep)
            md, table, name = markdown(rep), csv_text(rep), "report"
        if args.out:
            dest = Path(args.out).expanduser()
            dest.mkdir(parents=True, exist_ok=True)
            _write(dest, f"{name}.md", md)
            _write(dest, f"{name}.csv", table)
            print(f"wrote {dest / (name + '.md')} and {dest / (name + '.csv')}")
        else:
            print(table if args.csv else md, end="")
    except (bench.BenchError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0
