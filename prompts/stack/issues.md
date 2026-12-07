
## Slices in a layered build

- A slice carries the domain values, use case, port, adapter and entry point
  (CLI command, route) that its criteria need, and no more: a port method that
  no criterion of the slice calls belongs to a later slice.
- The first issue walks one record end to end through the real store: read
  one input record, validate it, store it, and show it through the read
  command or output the PRD defines. Later issues widen that path.
- A failure-mode criterion (malformed, duplicate, re-run, partial failure)
  goes in the slice whose path it exercises, not in a final error-handling
  issue.
- Each schema change and each new or changed port is made by exactly one
  issue, which writes the migration for a schema change. An issue that relies
  on it lists that issue in `blocked_by`.
- `## Interfaces` names each port the slice consumes or produces with its
  layer and the contract the PRD gives it. `## Constraints` copies the
  data-model invariants and the failure-mode decisions the slice touches.
