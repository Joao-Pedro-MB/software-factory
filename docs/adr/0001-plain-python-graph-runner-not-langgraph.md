---
status: accepted (2026-11-15); reviewed 2026-12-19, decision stands
---

# Keep the plain-Python graph runner; do not adopt LangGraph yet

The pipeline is driven by a hand-written runner (`factory/graph.py`, about 100 lines) instead of LangGraph or
LangChain. The runner already gives what LangGraph's core would: named nodes, routing by return value, a checkpoint
after every node, retries and resume. The code that is hard to maintain is elsewhere (sandbox, tree check, clean
exports, gate), and a graph framework replaces none of it. So adopting one now would add the factory's first
third-party dependency and force the state-handling guarantee to be re-proven, for no gain in what the factory can do.

## Considered options

- **LangGraph now, for maintainability.** Rejected: it would replace the smallest and simplest module. Resume
  semantics are the same as ours (an interrupted node re-runs from its start), and the tests that pin our state model
  would have to be rebuilt around a checkpointer.
- **LangGraph now, in anticipation of parallel issues.** Rejected for now: its fan-out runs nodes concurrently and
  merges state values, but the hard parts of parallel coding are ours to build either way: one worktree and one
  sandbox home per session, merging branches, re-running the gate on the merged tree, and a budget cap that holds
  across concurrent sessions. The concurrency itself is trivial in plain Python, because each node is a subprocess.
  The evidence gathered for `reports/Software factory improvement review.md` also argues against parallelism at our
  scale (at most 8 mostly linear issues per build).
- **Temporal, DBOS or another durable-execution engine.** Rejected: built for many concurrent agents and routine
  infrastructure outages; one operator on one machine has neither.

## Revisit when

Adopt LangGraph (the owner's stack allows it "when necessary") once two or more of these are true:

1. Builds routinely have several independent issues that should be fanned out and merged.
2. A human approval pause is wanted in the middle of the graph, not only between runs.
3. More than one pipeline shape has to be maintained (for example an existing-codebase mode next to greenfield).

## Consequences

- Every node stays a function `(ctx, state) -> next node name`. Keeping that shape is what makes a later migration
  mechanical, so new nodes must not reach into the runner.
- The prerequisite for parallelism is the same with or without LangGraph: dependency edges between issues
  (improvement 11 in the review report). Do that first.

## Notes

- 2026-12-02: the prerequisite for parallelism now exists. Issues declare `blocked_by`, the next issue is the first open
  one whose blockers are done at `HEAD`, and dependents of a blocked issue are blocked without attempts (ticket 23). The
  decision stands: issues are still worked one at a time, and no build has yet shown several independent slices.
- 2026-12-02: the second trigger is met: a human approval pause now sits in the middle of the graph (`factory new
  --pause-after plan_review`, then `factory approve`, ticket 25). It is built on the existing checkpoint: the runner
  records a `paused` entry in the run state and stops, and approving removes it, with no change to the shape of a node.
  The decision stands. One trigger of three is not enough to revisit LangGraph (the third, a second pipeline shape, may
  come with change mode).

## Reviewed 2026-12-19

The decision stands: keep the plain-Python runner and add no graph or agent orchestration library.

**Conditions of "Revisit when" that are now met.** Two of the three, which is the threshold the record set.
- Condition 2, a human approval pause in the middle of the graph: met since 2026-12-02 (`--pause-after`, `approve`, `reject`,
  `stop`; a `paused` entry in the run state).
- Condition 3, more than one pipeline shape: met. `factory change` builds a second graph from the same nodes
  (`build_graph("change")`: it starts at `change.intake`, drops research, decide and the scaffold, ends at `change.ship`).
- Condition 1, independent issues fanned out and merged: not met. Issues are still worked one at a time, in dependency
  order, and nothing in `factory/` runs two nodes at once.

**What the runner is today.** `factory/graph.py` is 289 lines (about 100 when this was decided); `factory/` as a whole is
about 25,000 lines, of which the runner is the smallest part that matters, and `factory/limits.py` (315 lines) holds the
usage-limit waits it calls. Beyond named nodes and routing by return value it provides:
- a checkpoint after every node and before every pause, and `resume` from the node a run was on;
- bounds on retries per node, on total steps, on the budget and on infrastructure retries, counted apart from a node's own
  failures;
- outage handling: a dropped connection or a 5xx is a transient failure that is retried with a bounded backoff and waited
  out up to a configured total, and a usage limit (429) is waited out on no counter;
- an interrupt (Ctrl-C, SIGTERM, a closed terminal) that is checkpointed and costs no retry, and a refund of the step a
  session that was waited out or lost to an outage would have used;
- pause gates, and `skip` edges that cross a node without running it.

Every node is still a function `(ctx, state) -> next node name`, so the shape the first record asked for has been kept.

**Why it stays.** None of what the factory needs is missing from the runner, and the work that is hard is not the
runner's: the sandbox, clean exports, the gate, the hidden scenarios and the budget guard. A library would add the first
third-party dependency and force the checkpoint and resume guarantees, which the tests pin, to be proved again.

**A test for adopting a library later.** Adopt one only when a capability the factory needs cannot be had in under a few
hundred lines of standard-library code. Such a capability would be: real concurrency between nodes (several sessions at
once with merged state and one budget), durable human-in-the-loop interrupts that survive across machines, or
distributed execution. A larger runner, more nodes or a third pipeline shape do not meet it by themselves.

**Libraries as tools, not as the orchestrator.** A library is welcome where a stack or a toolbox calls it (a linter, a
type checker, a test framework, a driver in a built product). The orchestrator that judges builds stays standard-library
Python so that what it does can be read, pinned and tested whole.
