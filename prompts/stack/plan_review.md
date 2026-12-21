
## Design checks for this build's stack

The stack fixes three layers: `domain` (pure: entities, invariants),
`application` (use cases and the ports they need; depends on `domain` only)
and `adapters` (implement the ports), wired by one composition root. Answer
each question below from the PRD's text with yes, no or not applicable.
Questions 4 to 6 apply only when `docs/decisions.md` answers yes to
`Is this a data-intensive application?`; otherwise they are not applicable.

A no is a required revision even where the build would not fail without it:
set `approved: false` and add one problem per no that quotes the PRD line (or
names the missing section) and says what to write instead.

1. Is every module assigned to exactly one layer or to the composition root,
   with no dependency from `domain` to another layer and none from
   `application` to `adapters`? Does no signature in the technical design or
   a port use a type its layer may not import (a file, stream or driver type in
   `domain` or `application`)?
2. Does every port state its contract: inputs, outputs, errors, idempotency?
3. Is every abstraction (port, interface, strategy, base type) justified by a
   stated variation point, a test seam at an I/O boundary, or an invariant it
   protects?
4. Is every invariant of the data model a statement a test can violate (a
   value, a range, a uniqueness, a relation), not an adjective?
5. Does every failure mode named in the decisions (malformed, duplicate,
   re-run, partial failure) have an acceptance criterion with an exact input
   and the expected output and stored data?
6. Are volume and atomicity stated (a number or `none`; which writes succeed or
   fail together), so that the implementer does not have to choose them?
