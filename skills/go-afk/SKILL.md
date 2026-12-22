---
name: go-afk
description: Unattended production Go engineering standards (idiomatic errors, context propagation, table + rapid property tests, race safety)
---
# Go AFK Engineering Standards

1. **Idiomatic Packages & Interfaces:** Define small, consumer-side interfaces at package boundaries. Keep domain packages free of concrete DB/HTTP/CLI imports so they test cleanly without mocks.
2. **Explicit Error Wrapping:** Always check returned errors and wrap with context (`fmt.Errorf("operation: %w", err)`). Use sentinel errors or typed errors (`errors.Is` / `errors.As`) for domain failures.
3. **Context & Concurrency Discipline:** Accept `ctx context.Context` as the first parameter for any blocking or I/O operation. Every goroutine must have a clear cancellation/shutdown path so `go test -race` passes with zero leaks.
4. **Table-Driven & Property Tests:** Write table-driven tests with `t.Parallel()` where safe, and add `pgregory.net/rapid` (`rapid.Check`) or `testing/quick` property tests for core invariants.
5. **Formatting & Static Hygiene:** Keep all code `gofmt`-clean with zero unused variables, dead branches, or ignored `Close()` errors on writes.
