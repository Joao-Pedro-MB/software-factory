---
name: data-intensive
description: Use when an issue in a factory build reads, writes, transforms or stores data. Boundary parsing, idempotent writes, real stores, property tests, data edge cases, migrations, transactions, bounded memory, deterministic output, bad records.
---

# Data-intensive implementation

Each rule below names the test that proves it; write that test first, as
`factory:tdd` says. The stack guide names the store and the libraries; this is
the method. Where the PRD decides a policy (what to do with a bad record, what
"large" is), the PRD wins over any default here or in the guide.

## Rules and the test that proves each

1. **Parse at the boundary, once.** An adapter turns raw input (a line, a row,
   a request) into domain values through constructors that enforce the
   invariants; from there on, code trusts the types. A check repeated in
   several places drifts, and the one place that misses it lets bad data into
   the store. Test: per invariant, build the value from an input that violates
   it and assert the rejection and its message.
2. **Every write is idempotent.** Key each write by a natural or derived id and
   upsert or ignore duplicates, because inputs are delivered twice and
   interrupted runs are re-run. Test: run the operation twice on the same input
   and compare the whole state after each run (rows, totals, the counts the app
   reports); as a property, applying a generated batch twice equals applying
   it once.
3. **Test adapters against the real store.** Use the engine the build runs on:
   the embedded store from the stack guide, or the service the contract names.
   A mock of a database tests your assumption about the database; the engine
   checks constraints, conflict handling, types and ordering. Use a test double
   only for a failure the real store cannot be made to produce (disk full, a
   connection lost mid-write). An in-memory implementation of a port for
   use-case tests is fine when the same contract tests run against it and
   against the real adapter, so the two cannot drift.
4. **Property tests for every pure transformation.** Good properties: a round
   trip (`parse(format(x)) == x`); an invariant kept (records in = records out
   + rejected; a total unchanged by regrouping); idempotence (`f(f(x)) ==
   f(x)`); order independence (shuffled input, same result) where the PRD says
   order does not matter; agreement with a simple model (a dict, a sorted list)
   that is obviously right. A property that restates the implementation proves
   nothing. When one fails, fix the code, or the property where it misstates
   the PRD; keep the number of examples and the generator's range as they
   were, and keep the shrunk counterexample as an example test.
5. **Boundary values for data.** Of these, test each one the PRD's data can
   contain, as an exact input with an expected result: empty input; one
   record; duplicates (identical, and same key with different values); null and
   missing fields; very long values; non-ASCII and combining characters;
   timestamps with offsets, across a DST change, and without a zone; zero,
   negatives, numeric extremes and decimal precision (money in a decimal or
   integer minor units, never a binary float); records out of order and late.
6. **Schema changes are migrations.** Change a stored schema only through a new
   numbered migration, because stores written by the previous version must
   keep working. Test: apply the earlier migrations, insert rows as the previous
   version wrote them, apply the new migration, and read those rows through the
   new code; also apply every migration to an empty store.
7. **One owner per transaction.** When a use case makes several writes that
   the decisions say succeed or fail together, the use case decides where the
   transaction starts and ends, through a port (a unit of work), and the
   adapters inside it do not commit, because a hidden commit turns one
   operation into partial writes. A single-statement write commits in its
   adapter and needs no such port. Test: make a step in the middle fail (input
   whose k-th record violates a store constraint) and assert the store holds
   exactly what it held before.
8. **Bounded memory.** When the decided volume says the input can be large
   (the PRD gives the number), read and write in a stream or in fixed-size
   batches; fetch rows with a cursor or pages, never all at once. Test: set the
   batch size to 2, process 5 records (a partial last batch) and compare with
   the simple model; pass the input as a one-shot iterator or stream, so code
   that reads it twice or needs its length fails.
9. **Deterministic output.** Sort every output whose order the PRD fixes, or a
   test compares, by an explicit key: map iteration (random in Go) and SQL
   without `ORDER BY` have no order. Take the clock, random values and
   generated ids as a port or a parameter. Test: run twice, and on shuffled
   input where order must not matter, and compare the output byte for byte,
   with a fixed clock injected.
10. **Bad records are handled as the PRD says, and counted.** Each record that
    fails parsing or validation is rejected, quarantined (kept with its
    position and reason) or ends the run, as the PRD's failure-mode criteria
    say, and the run reports how many were read, accepted and rejected. A
    silently dropped record is data loss nobody sees. Test: an input mixing
    good and bad records; assert the stored records, the reported counts
    (read = accepted + rejected) and each reason.

## Before you return

- Every write path this issue adds has its run-twice test.
- Every adapter test this issue adds runs against the real store.
- Every pure transformation this issue adds has a property test.
- Every bad-record path this issue adds is counted and asserted.
