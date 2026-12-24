"""After a change is delivered: `factory change --revise RUN_OR_BRANCH "<feedback>"` continues it with the reviewer's feedback.

A revision is an ordinary change run (`change.prepare`, the same nodes, budget and outcome rules) whose base is the tip of the branch the earlier run
delivered, and whose delivery goes to that same branch: the clean branch of the revision starts on the tip, so the delivery is a fast-forward and the
delivered commits are never rewritten (`deliver.deliver` refuses anything else, and refuses a branch that is not at the commit the factory delivered
there, which is the owner's commit on it). The owner's own branch is never written: the one write is the factory ref, as for any run.

What carries from the earlier run, and where it is read (all by the orchestrator; no session reads a hidden check):

- the request of the run is the feedback (so the fidelity units are the feedback's statements, not the earlier request's);
- the criteria of the earlier change are put at the end of `.factory/base/docs/PRD.md` (the project's earlier PRD of kinds A and A-lite), so `Changes:` names
  them by id, the new criteria are numbered after them, and the PRD writer is told the earlier request and that its criteria stay in force;
- the hidden checks of the earlier run's store (all of them, the ones that failed at its ship too) join the new store as regression, and the ones whose criterion `Changes:` names are
  retired, by the same `change.regression` that reads a project's earlier store (here the earlier run's own store, for any kind of project);
- the report and `CHANGE-REVIEW.md` say it is revision N of the change, with the feedback and the earlier request.

`factory change --refresh RUN_OR_BRANCH [PATH]` is the same chaining for a base that moved after delivery: the run is started on the delivered tip, the owner's base
(HEAD, or `--from REV`) is MERGED into it in the run's own clone (a merge commit with the tip as first parent: delivered commits are not rewritten, nothing is forced),
and that merge commit is the base the run's tree, tests, gates and hidden checks are judged against. A conflict is not resolved by code: the merge commit keeps the
markers, the project's tests are red there, and the run is a `--red-baseline` run whose request says what the two sides did (their logs, bounded), so the
implement session resolves it and the normal review follows. A tree that merged clean and is green delivers the merge commit itself once the final gate and the hidden
checks pass on it. The outcome is complete only when the merged tree passes everything and no conflict marker is left in a file the merge conflicted in.

The record of this is `state["change"]["revises"]`. Nothing is rewritten and nothing is moved: refused, in a sentence, are a run that did not end or did
not deliver, a branch that is gone, and a branch whose tip is not the commit the factory delivered (the owner's commits are on it: `--accept-tip` builds
on it as it is; a branch that no longer contains the delivered commit is refused whatever the flag).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import change, gitops, holdout, nodes, safefs, sandbox
from .graph import END, NodeError

MAX_STATE = 16 * 1024 * 1024
MAX_PRD = 120_000        # characters of the earlier criteria a state keeps (the cumulative text of every earlier revision)
MAX_TEXT = 2000          # characters of an earlier request or feedback shown in a prompt or a write-up
MAX_HISTORY = 8          # earlier revisions listed
MAX_IDS = 400
BASE_PRD = ".factory/base/docs/PRD.md"
REF_PREFIX = "refs/heads/"
SHA_RE = re.compile(r"[0-9a-f]{40}")


def _line(text: object, n: int = MAX_TEXT) -> str:
    return " ".join(safefs.text(str(text)).split())[:n]


# ---------------------------------------------------------------------------------------------------------------------------------- the run named

def _runs(cfg: dict):
    """`(workspace, state)` of every run of `builds_dir` that is a change run whose state can be read."""
    root = Path(cfg["builds_dir"]).expanduser()
    if not root.is_dir():
        return
    for ws in sorted(root.iterdir()):
        if ws.is_symlink() or not ws.is_dir():
            continue
        try:
            st = json.loads((sandbox.run_dir(cfg, ws) / "state.json").read_text()[:MAX_STATE])
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(st, dict) and isinstance(st.get("change"), dict):
            yield ws, st


def _delivered(st: dict) -> dict | None:
    d = st["change"].get("delivered")
    return d if isinstance(d, dict) and isinstance(d.get("ref"), str) and isinstance(d.get("sha"), str) and SHA_RE.fullmatch(d["sha"]) else None


def _is_ancestor(top: Path, old: str, new: str) -> bool:
    return gitops.host_git(top, "merge-base", "--is-ancestor", old, new)[0] == 0


def tip_of(top: Path, ref: str) -> str | None:
    code, out, _ = gitops.host_git(top, "rev-parse", "--verify", "-q", "--end-of-options", f"{ref}^{{commit}}")
    sha = out.decode(errors="replace").strip()
    return sha if code == 0 and SHA_RE.fullmatch(sha) else None


def locate(cfg: dict, what: str, path: str | None = None, *, accept_tip: bool = False) -> dict:
    """The delivered change `what` names (a run's slug, or its branch as `factory/x` or `refs/heads/factory/x`) and the commit a revision starts on:
    `{ws, state, top, ref, delivered, tip, accepted}`. `change.Refused` with the reason, in one sentence, for each thing that cannot be built on."""
    name = what.strip()
    if not name or any(c in name for c in "\0\n") or name.startswith("-"):
        raise change.Refused("--revise/--refresh needs the slug of a finished change run or the name of the branch it delivered")
    ref_name = name if name.startswith(REF_PREFIX) else REF_PREFIX + name
    runs = list(_runs(cfg))
    named = [(w, s) for w, s in runs if w.name == name]
    if named:
        ws, st = named[0]
        ch = st["change"]
        if st.get("node") != END:
            raise change.Refused(f"the run {name} has not finished (it is at {st.get('node')}): `factory resume {name}` first; a change is revised after it was delivered")
        if _delivered(st) is None:
            why = (ch.get("delivery_refused") or {}).get("reason") if isinstance(ch.get("delivery_refused"), dict) else ch.get("not_delivered")
            raise change.Refused(f"the run {name} delivered nothing ({_line(why or 'no branch was made', 300)}): there is no branch to continue; "
                                 f"`factory deliver {name}` first if it can be delivered")
        ref = _delivered(st)["ref"]
    else:
        ref = ref_name
        if not any((_delivered(s) or {}).get("ref") == ref for _, s in runs):
            raise change.Refused(f"no run delivered {_line(ref, 120)} (or {_line(name, 80)} is not a run of this machine's builds directory): name a finished change run or the "
                                 "branch it delivered")
    mine = [(w, s) for w, s in runs if s.get("node") == END and (_delivered(s) or {}).get("ref") == ref]
    ch0 = (named or mine)[0][1]["change"]
    target = str(ch0.get("target", ""))
    top = Path(target)
    if path and Path(path).expanduser().resolve() != top.resolve():
        raise change.Refused(f"the change was made on {_line(target, 200)}, not {_line(path, 200)}: leave the path out or name that repository")
    try:
        top = change._toplevel(top)
    except change.Refused as e:
        raise change.Refused(f"the repository the change was made on is not usable ({e})") from None
    tip = tip_of(top, ref)
    if tip is None:
        raise change.Refused(f"the branch {_line(ref[len(REF_PREFIX):], 120)} no longer exists in {_line(target, 200)}: nothing to continue (the run's workspace "
                             "still has the change; `factory deliver` puts it back)")
    if named and _delivered(named[0][1])["sha"] == tip:
        pick = named[0]
    else:
        pick = next(((w, s) for w, s in reversed(mine) if _delivered(s)["sha"] == tip), None)
    accepted = False
    if pick is None:
        known = [(w, s) for w, s in mine if _is_ancestor(top, _delivered(s)["sha"], tip)]
        if not known:
            raise change.Refused(f"the branch {_line(ref[len(REF_PREFIX):], 120)} is at {tip[:12]} and no longer contains a commit the factory delivered there "
                                 f"({', '.join(sorted(_delivered(s)['sha'][:12] for _, s in mine))}): it was rewritten, so it is not continued")
        last = [(w, s) for w, s in known if not any(o is not s and _is_ancestor(top, _delivered(s)["sha"], _delivered(o)["sha"]) and _delivered(o)["sha"] != _delivered(s)["sha"]
                                                   for _, o in known)]
        pick = (named[0] if named and named[0] in last else last[-1])
        n = gitops.host_git(top, "rev-list", "--count", f"{_delivered(pick[1])['sha']}..{tip}")[1].decode().strip()
        if not accept_tip:
            raise change.Refused(f"the branch {_line(ref[len(REF_PREFIX):], 120)} has {n} commit(s) the factory did not make after {_delivered(pick[1])['sha'][:12]} "
                                 f"(the last it delivered, run {pick[0].name}); it is now at {tip[:12]}. Pass --accept-tip to build on the branch as it is")
        accepted = True
    return {"ws": pick[0], "state": pick[1], "top": top, "ref": ref, "delivered": _delivered(pick[1])["sha"], "tip": tip, "accepted": accepted}


# ---------------------------------------------------------------------------------------------------------------------------------- what carries

def _earlier_prd(ws: Path) -> str:
    """The change PRD of the earlier run, as its workspace has it (read as data)."""
    text = gitops.git(ws, "cat-file", "blob", "HEAD:docs/PRD.md", check=False, strip=False)
    return text if isinstance(text, str) else ""


def chain_info(found: dict, name: str) -> dict:
    """The record `state["change"]["revises"]` of a revision of the run in `found`: cumulative over the earlier revisions."""
    st, ws = found["state"], found["ws"]
    before = st["change"].get("revises") if isinstance(st["change"].get("revises"), dict) else {}
    n = int(before.get("n") or 0) + 1
    request = before.get("request") or st.get("idea") or ""
    history = [*(before.get("history") or [])[-(MAX_HISTORY - 1):], {"n": n - 1, "slug": ws.name, "feedback": _line(st.get("idea", ""), 600)}] if before else []
    prd = (before.get("prd") or "") + (("\n\n" if before.get("prd") else "") + _earlier_prd(ws))
    if len(prd) > MAX_PRD:
        raise change.Refused(f"the criteria of the earlier revisions are {len(prd)} characters; the limit is {MAX_PRD}")
    passed = [i for i in ((st.get("holdout") or {}).get("passed_ids") or []) if isinstance(i, str)][:MAX_IDS]
    bug_open = change.unproven(st) or (bool(change.repro_paths(st)) and st["change"].get("repro_passes") is not True)
    return {"unproven": before.get("unproven") or (ws.name if bug_open else None), "slug": ws.name, "ws": str(ws), "ref": found["ref"], "n": n, "root": before.get("root") or ws.name, "request": _line(request, MAX_TEXT),
            "history": history, "delivered_sha": found["delivered"], "tip": found["tip"], "accepted_tip": bool(found["accepted"]),
            "outcome": st.get("outcome"), "passed": passed, "prd": prd}


def revision_slug(info: dict) -> str:
    return f"{info['root'][:38]}-rev{info['n']}"


def record(state: dict, info: dict) -> None:
    """Put the earlier run into the state of the new one: where its stories end, the record itself, and the branch and commit a delivery keeps."""
    ch = state["change"]
    stories = [int(i.split(".")[0][3:]) for i in nodes.prd_criteria(info["prd"])]
    ch["first_story"] = max(int(ch.get("first_story") or 1), max(stories, default=0) + 1)
    if ch["first_story"] > 999:
        raise change.Refused("the criteria of the earlier revisions already number their stories up to 999")
    ch["revises"] = info
    ch["intended"] = {"ref": info["ref"], "sha": info["tip"]}   # the branch a delivery keeps (`change.ship` takes the name from it), and the commit it expects there


def prepare(cfg: dict, what: str, feedback: str, path: str | None = None, *, accept_tip: bool = False, slug: str | None = None, **kw):
    """`factory change --revise`: `(workspace, state)` of a revision run, made as `change.prepare` makes any run (`change.Refused` for what cannot be built on,
    nothing made then), with the earlier run recorded in the state. `kw`: the arguments of `change.prepare` after `slug`."""
    feedback = (feedback or "").strip()
    if not feedback or "\0" in feedback:
        raise change.Refused("the feedback is empty")
    found = locate(cfg, what, path, accept_tip=accept_tip)
    info = chain_info(found, what)
    idea = f"# Revision {info['n']} of {info['root']}: the reviewer's feedback\n\n{feedback}\n"
    if len(idea) > change.MAX_REQUEST:
        raise change.Refused(f"the feedback is {len(feedback)} characters; the limit is {change.MAX_REQUEST - 200}")
    ws, state = change.prepare(cfg, idea, str(found["top"]), rev=info["tip"], slug=slug or revision_slug(info), **kw)
    try:
        record(state, info)
    except BaseException:
        safefs.remove_tree(ws)
        raise
    return ws, state


MAX_LOG = 3000       # characters of each side's log a refresh puts in its request
MAX_CONFLICTS = 40


def _log(top: Path, spec: str) -> str:
    out = gitops.host_git(top, "log", "--no-merges", "--format=%h %s", "-n", "30", spec)[1].decode(errors="replace")
    return "\n".join(f"  {_line(l, 160)}" for l in out.splitlines())[:MAX_LOG] or "  (none)"


def refresh_request(info: dict, base: str, files: list[str], mine: str, theirs: str) -> str:
    where = (f"The merge of `{base[:12]}` (the owner's base, which moved) into the branch left conflict markers in {len(files)} file(s): "
             + ", ".join(f"`{_line(f, 100)}`" for f in files[:10]) + ("..." if len(files) > 10 else "")
             + ". The project's tests are red until they are resolved. Resolve each conflict keeping what both sides meant (the two logs are below); do not drop the base's "
               "change or the earlier change's behaviour. No conflict marker may be left in any file." if files else
             f"The merge of `{base[:12]}` (the owner's base, which moved) into the branch had no conflict. The merged tree must pass the project's tests and every "
             "hidden check of the earlier change; if it does not, fix what the merge broke, and nothing else.")
    return (f"# Refresh of {info['root']}: bring the branch up to the owner's base {base[:12]}\n\n{where}\n\n"
            f"What the branch's side did since the two diverged:\n{mine}\n\nWhat the base's side did:\n{theirs}\n")


def prepare_refresh(cfg: dict, what: str, path: str | None = None, *, base_rev: str | None = None, accept_tip: bool = False, slug: str | None = None, **kw):
    """`factory change --refresh`: `(workspace, state)` of a run that has the owner's base merged into the delivered branch (see the module's text). `base_rev`: the
    commit to bring in (default: the project's HEAD). `change.Refused` for what cannot be done, nothing made then."""
    found = locate(cfg, what, path, accept_tip=accept_tip)
    top, tip = found["top"], found["tip"]
    base = change._resolve(top, base_rev or "HEAD")
    if _is_ancestor(top, base, tip):
        raise change.Refused(f"the branch {_line(found['ref'][len(REF_PREFIX):], 120)} already contains {base[:12]}: there is nothing to bring in")
    mb = gitops.host_git(top, "merge-base", tip, base)[1].decode().strip()
    if not SHA_RE.fullmatch(mb):
        raise change.Refused(f"the branch and {base[:12]} share no history: they are not merged")
    info = chain_info(found, what)
    info["refresh"] = True
    mine, theirs = _log(top, f"{mb}..{tip}"), _log(top, f"{mb}..{base}")
    kw.pop("red_baseline", None)
    ws, state = change.prepare(cfg, f"# Refresh of {info['root']}\n\n(the merge of {base[:12]})\n", str(top), rev=tip,
                               slug=slug or f"{info['root'][:38]}-ref{info['n']}", red_baseline=True, **kw)
    try:
        if gitops.host_git(ws, "cat-file", "-e", f"{base}^{{commit}}")[0] != 0:
            raise change.Refused(f"{base[:12]} is reachable from no branch of the project, so the run's clone does not have it: name a commit on a branch (--from)")
        code, _, err = gitops.host_git(ws, "merge", "--no-ff", "--no-commit", "--no-edit", "--no-verify", base)
        files = [f for f in gitops.host_git(ws, "diff", "--name-only", "--diff-filter=U", "-z")[1].decode("utf-8", "replace").split("\0") if f][:MAX_CONFLICTS]
        if code not in (0, 1) or (code == 1 and not files):
            raise change.Refused(f"the merge of {base[:12]} into the branch cannot be made: {_line(err, 200)}")
        gitops.host_git(ws, "add", "-A")
        message = f"merge: the owner's base {base[:12]} into {found['ref'][len(REF_PREFIX):]}" + (" (conflicts left for the next commit)" if files else "")
        code, _, err = gitops.host_git(ws, "commit", "-q", "--no-verify", "--no-gpg-sign", "-m", message)
        if code != 0:
            raise change.Refused(f"the merge commit cannot be made: {_line(err, 200)}")
        merged = gitops.head(ws)
        info["merge"] = {"base": base, "commit": merged, "conflicts": files}
        record(state, info)
        state["change"].update(target_rev=merged, target_tree=gitops.head_tree(ws))
        state["idea"] = refresh_request(info, base, files, mine, theirs)
    except BaseException:
        safefs.remove_tree(ws)
        raise
    return ws, state


def merged_commit(ws: Path, state: dict) -> str | None:
    """The merge commit itself, as the clean branch, when the run changed nothing after it (`change._clean`): a refresh that merged clean and needed no edit
    delivers the merge. None for any other run."""
    r = (state.get("change") or {}).get("revises")
    m = r.get("merge") if isinstance(r, dict) else None
    if not isinstance(m, dict):
        return None
    sha = m["commit"]
    gitops.git(ws, "update-ref", change.clean_ref(state["slug"]), sha)
    return sha


def merge_problems(ws: Path, state: dict, head_tree: str) -> list[str]:
    """Why a refresh is not complete when a conflict marker is left in a file the merge conflicted in (a mechanical check of the tree the run ends with)."""
    r = (state.get("change") or {}).get("revises")
    m = r.get("merge") if isinstance(r, dict) else None
    if not isinstance(m, dict):
        return []
    left = []
    for f in m.get("conflicts") or []:
        text = gitops.git(ws, "cat-file", "blob", f"{head_tree}:{f}", check=False, strip=False)
        if isinstance(text, str) and re.search(r"^(<{7}|>{7})( |$)", text, re.M):
            left.append(f)
    return [f"the merge's conflict markers are still in {len(left)} file(s): " + ", ".join(_line(f, 80) for f in left[:5])] if left else []


# ---------------------------------------------------------------------------------------------------------------------------------- hooks of change.py

def seed(ctx, state: dict) -> None:
    """In `change.intake`, before its commit: the criteria of the earlier change go at the end of `.factory/base/docs/PRD.md` (made when the project has no
    earlier PRD of its own), so that the PRD writer reads them, `Changes:` can name them and the plan review sees them."""
    r = state["change"]["revises"]
    ws = ctx.ws
    try:
        old = nodes.read_regular(ws, ws / BASE_PRD)
    except NodeError:
        old = ""
    safefs.ensure_dir(ws, ".factory/base/docs")
    head = (f"\n\n## Earlier change `{_line(r['root'], 60)}` and its revisions (criteria that stay in force)\n\n"
            f"Request of the first: {_line(r.get('request'), 600)}\n\n")
    nodes.put(ws, ws / BASE_PRD, (old.rstrip() + head if old.strip() else head.lstrip()) + r["prd"].strip() + "\n")


def prd_note(state: dict) -> str:
    r = state["change"].get("revises")
    if not isinstance(r, dict):
        return ""
    return (f" This change is revision {r['n']} of the change `{_line(r['root'], 60)}`, made for this request: \"{_line(r.get('request'), 600)}\". Its criteria are in "
            "`.factory/base/docs/PRD.md` after the project's own: they stay in force and a hidden check of each still runs. The request below is the reviewer's feedback "
            "on that change: write criteria for what the feedback asks (numbered as the rules say), and name in `Changes:` each earlier criterion the feedback makes false.")


def old_store(cfg: dict, ch: dict) -> Path | None:
    """The store `change.regression` reads for a revision: the earlier run's own, whatever kind of project it is."""
    r = ch.get("revises")
    if not isinstance(r, dict) or not cfg.get("holdout_dir"):
        return None
    return holdout.store_for(cfg, Path(r["ws"]))


def tip_for(ch: dict, ref: str) -> str | None:
    """The commit a delivery of a revision expects on its branch: the tip it started on (None when it is not a revision, or the ref is another)."""
    r = ch.get("revises")
    return r["tip"] if isinstance(r, dict) and r.get("ref") == ref and isinstance(r.get("tip"), str) else None


def is_refresh(ch: dict) -> bool:
    """A run that has the owner's base merged into a delivered branch (`prepare_refresh`): its first criterion is the gate's, as in a run with a red baseline."""
    r = ch.get("revises")
    return isinstance(r, dict) and isinstance(r.get("merge"), dict)


def keeps_ref(state: dict, ref: str) -> bool:
    """Whether a delivery keeps the name `ref` it intended (`change.ship`): a partial revision is not added to the branch it continues (which stays as it was, and
    may be complete) but goes to a `-partial` branch of its own."""
    r = (state.get("change") or {}).get("revises")
    return not (isinstance(r, dict) and state.get("outcome") == "partial" and ref == r.get("ref"))


def record_lines(state: dict) -> list[str]:
    r = (state.get("change") or {}).get("revises")
    return [f"- Revision {r['n']} of `{_line(r['root'], 60)}`, on the branch `{_line(r['ref'][len(REF_PREFIX):], 100)}` at {str(r['tip'])[:12]}"] if isinstance(r, dict) else []


def review_lines(state: dict) -> list[str]:
    """For `CHANGE-REVIEW.md`, after the request: that this is a revision, of what, and what it was built on."""
    r = (state.get("change") or {}).get("revises")
    if not isinstance(r, dict):
        return []
    m = r.get("merge") if isinstance(r.get("merge"), dict) else None
    if m:
        return [f"- **Refresh {r['n']}** of the change `{_line(r['root'], 60)}`: the owner's base `{str(m['base'])[:12]}` was merged into `{_line(r['ref'][len(REF_PREFIX):], 100)}` "
                f"(merge commit `{str(m['commit'])[:12]}`, first parent `{str(r['tip'])[:12]}`); " + (f"{len(m['conflicts'])} file(s) conflicted: " + ", ".join(_line(f, 80) for f in m['conflicts'][:8]) if m["conflicts"] else "no conflict"),
                "- Delivered commits are not rewritten; the commits after the merge are added to that branch"]
    out = [f"- **Revision {r['n']}** of the change `{_line(r['root'], 60)}` (run `{_line(r['slug'], 60)}`, which ended {_line(r.get('outcome'), 20)}): the request above is the feedback on it",
           f"- Earlier request: {_line(r.get('request'), 600)}",
           f"- Built on `{_line(r['ref'][len(REF_PREFIX):], 100)}` at {str(r['tip'])[:12]}; this revision's commits are added to that branch, nothing delivered before is rewritten"]
    for h in r.get("history") or []:
        out.append(f"- Earlier revision {h.get('n')} (`{_line(h.get('slug'), 60)}`): {_line(h.get('feedback'), 300)}")
    if r.get("accepted_tip"):
        out.append(f"- The branch had commits that are not the factory's after {str(r['delivered_sha'])[:12]}; they are part of the base (`--accept-tip`)")
    out.append("- Every hidden check of the earlier run is asked again, the ones that failed there too (those whose criterion `Changes:` names are retired)")
    return out


# ---------------------------------------------------------------------------------------------------------------------------------- the command

def refresh_command(a, load_config, run) -> int:
    """`factory change --refresh RUN_OR_BRANCH [PATH]`."""
    import sys
    for flag, bad in (("--queue", a.queue), ("--revise", a.revise)):
        if bad:
            sys.exit(f"{flag} cannot be used with --refresh")
    path = a.path
    if a.request is not None:   # `--refresh X PATH`: the one positional that is given is the project
        if path is not None:
            sys.exit("factory change --refresh RUN_OR_BRANCH [PATH]: no request is given, the base is the project's HEAD (or --from REV)")
        path = a.request
    cfg = load_config(a.profile)
    if problem := change.sandbox_problem(cfg):
        sys.exit(problem)
    try:
        ws, state = prepare_refresh(cfg, a.refresh, path, base_rev=a.rev, accept_tip=a.accept_tip, slug=a.slug, profile=a.profile, budget=a.budget,
                                    pause_after=a.pause_after, test_cmd=a.test_cmd, pause_if_changes=a.pause_if_changes, to_owner=not a.no_deliver)
    except change.Refused as e:
        sys.exit(f"refused: {e}")
    m = state["change"]["revises"]["merge"]
    print(f"refresh of {state['change']['revises']['root']}: {m['base'][:12]} merged into the branch ({len(m['conflicts'])} conflicted file(s)); merge commit {m['commit'][:12]}")
    cfg["total_budget_usd"] = state["budget_usd"]
    return run(ws.resolve(), state, cfg)


def command(a, load_config, run) -> int:
    """`factory change --revise RUN_OR_BRANCH "<feedback>"` (`a`: the parsed arguments; `load_config` and `run` are the CLI's)."""
    import sys
    for flag, bad in (("--queue", a.queue), ("--from", a.rev)):
        if bad:
            sys.exit(f"{flag} cannot be used with --revise (a revision starts on the tip of the branch it continues)")
    if a.request is None:
        sys.exit("factory change --revise RUN_OR_BRANCH \"<feedback>\": the feedback is needed (text, or @path/to/file.md)")
    cfg = load_config(a.profile)
    if problem := change.sandbox_problem(cfg):
        sys.exit(problem)
    try:
        feedback = Path(a.request[1:]).expanduser().read_text() if a.request.startswith("@") else a.request
    except (OSError, UnicodeDecodeError) as e:
        sys.exit(f"refused: the feedback file cannot be read ({getattr(e, 'strerror', None) or 'not UTF-8 text'})")
    try:
        ws, state = prepare(cfg, a.revise, feedback, a.path, accept_tip=a.accept_tip, slug=a.slug, profile=a.profile, budget=a.budget, pause_after=a.pause_after,
                            red_baseline=a.red_baseline, test_cmd=a.test_cmd, pause_if_changes=a.pause_if_changes, to_owner=not a.no_deliver)
    except change.Refused as e:
        sys.exit(f"refused: {e}")
    r = state["change"]["revises"]
    print(f"revision {r['n']} of {r['root']}: on {r['ref'][len(REF_PREFIX):]} at {r['tip'][:12]}; its commits are added to that branch")
    if note := change.dirty_notice(state):
        print(f"note: {note}")
    cfg["total_budget_usd"] = state["budget_usd"]
    return run(ws.resolve(), state, cfg)
