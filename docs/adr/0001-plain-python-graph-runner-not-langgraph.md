---
status: accepted (2026-11-15); revisit when a trigger below is met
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
