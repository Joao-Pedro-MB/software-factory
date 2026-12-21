
## Architecture and testing for this build's stack

The stack fixes three layers, and a gate stage rejects every import that points
outward:
- `domain`: entities, value objects and invariants; pure, with no I/O and no
  driver or framework.
- `application`: use cases and the ports they need, declared as interfaces;
  depends on `domain` only.
- `adapters`: stores, files, HTTP, CLI parsing; they implement the ports.
  One composition root builds the adapters and passes them to the use cases.

Add to **Architecture**:
- Every module with its layer. Nothing lives outside the three layers and the
  composition root. Name each module by its layer and the directory the stack
  section above gives that layer.
- Signatures (a port's methods, a use case's `execute`) use only types their own
  layer may import: a signature in `domain` or `application` that names a
  file, stream, connection or driver type cannot be built under the stack's
  import rules, so such a thing crosses the layer as a plain value (a string, a
  domain type) and the adapter turns it into the I/O type.
- Every port: its methods with inputs and outputs in domain types, the errors
  each raises, and whether each write is idempotent and inside a transaction.
  The real adapter and every test fake must honour this same contract.
- Variation points: only those the idea or a user story requires (a second
  input format, a second sink). Each gets a port; everything else is concrete
  code. An abstraction needs a variation point, a test seam at an I/O boundary
  or an invariant it protects, and plan review rejects one that has none.

If `docs/decisions.md` answers yes to `Is this a data-intensive application?`,
also add:
- **Data model**: each entity with its fields and types, and its invariants
  as checkable statements (`amount is a decimal >= 0 with 2 places`,
  `(account, date, ref) is unique`), never adjectives such as "valid".
- **Input and output contracts**: for each input and output, its fields,
  types, required or optional, encoding and record order, and what is done
  with a record that violates it, as decided.
- **Failure modes**: acceptance criteria, numbered like the others, for
  malformed input, a duplicate record, a re-run on the same input and a
  failure part-way through a write, each with the exact input, the expected
  output and exit code, and what a later read command shows of the stored
  data. The volume and the budget from the decisions, with any budget as a
  criterion.

Add to **Testing strategy**, by layer: `domain` with unit and property tests;
`application` with the use cases run against in-memory implementations of the
ports; `adapters` against the real store, running the same contract tests the
in-memory implementations pass.
