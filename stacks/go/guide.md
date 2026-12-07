# Stack: go

The factory judges a Go build with five stages: `format`, `vet`, `lint`, `arch`, `test`. Their commands and the tool
configuration are the factory's. You make the project conform; you do not change them.

## Layout (fixed: the `arch` stage depends on it)

```
go.mod  go.sum  .gitignore (must list vendor/)  .factory/contract.json
internal/domain/        entities, value objects, invariants. Pure: standard library only, and not os, net, database/sql, log, flag, encoding/csv|json.
internal/app/           use cases, and the ports they need declared as interfaces in this package. Imports internal/domain only.
internal/adapters/<x>/  SQLite/files/HTTP/CLI parsing implementing the ports. Imports internal/app and internal/domain, and drivers.
cmd/<name>/main.go      composition root: the only place that builds adapters and passes them to use cases.
*_test.go               next to the code it tests
internal/adapters/<x>contract/  (or any directory whose name ends in `test` or `contract`, like `httptest`) a package of test code the `_test.go` files share
```

Test code that is not a `_test.go` file (one contract that every implementation of a port is run through, a helper that makes events) lives in a directory
whose name ends in `test` or `contract`: the factory reads every file there as a test file, so it puts it back as the last commit had it when it checks
that an attempt kept the earlier tests, and the arch stage refuses a package outside such a directory whose code imports `testing`, and a program that is
built from a package inside one. Do not name a directory of the program that way (`latest`, `contest`).

The module path is always `app` (`module app`, imports look like `app/internal/domain`; keep `go` in go.mod at or below the
installed toolchain: `GOTOOLCHAIN=local`, nothing is downloaded). Dependencies point inward: `adapters -> app -> domain`.
Why: the domain stays testable with no database and the storage engine can change without touching rules. `arch` enforces
it (depguard): the domain imports nothing outside the standard library and nothing that does I/O, `internal/app` imports no
driver, no `os`, no adapter, and every Go file must live under `cmd/` or one of the three layers (no `pkg/`, no
`internal/util`). Declare what a use case needs as an interface in `internal/app`, implement it in an adapter, and make
invalid states unrepresentable: private fields plus a constructor that checks the invariants.

## Contract: write `.factory/contract.json` exactly like this

```json
{
  "stack": "go",
  "test_cmd": "factory-go-test",
  "setup_cmd": "GOTOOLCHAIN=local go mod vendor",
  "run_cmd": "factory-go-run <name>",
  "install_cmd": "go mod vendor"
}
```

`test_cmd` and `setup_cmd` must be these strings byte for byte (a mismatch is a red gate). Do not add `test_count_regex`.

`run_cmd` is how the hidden acceptance scenarios start your program, with their own arguments after it, and they compare the program's own
exit status with the one they expect (2 for a usage error, say). `<name>` is the directory under `cmd/`. `factory-go-run` is the factory's
(first on your PATH): it starts the program as a binary and returns its status, and the scenarios' copy has the program built once. A
`run_cmd` with `go run` is a red gate: `go run` reports every non-zero exit of the program as 1 and compiles it again at every call.

## The stages, in order (the first red one ends the gate); run them from the project root after `go mod vendor`

The factory sets `GOTOOLCHAIN=local` and `GOFLAGS=-mod=vendor` for the stage commands, the test-first check, the scenarios and your own commands:
type the commands bare, as below, with no `export` and no `env` in front. The gate has no network.

| stage | command | what it rejects |
|---|---|---|
| format | `gofmt -l -s` over every `.go` file outside `vendor/` | files gofmt would change (fix: `gofmt -s -w FILE`) |
| vet | `go vet ./...` | printf mismatches, copied locks, unreachable code, and the rest of `go vet`; it also stops at a compile error |
| lint | `golangci-lint run --config .golangci.yml ./...` | unchecked errors, unused code, cyclomatic complexity over 10, cognitive complexity over 15, functions over 60 lines or 40 statements, more than 5 arguments, nested ifs over 4, `fmt.Print*`/`println`, mutable globals and `init`, SQL built with Sprintf (gosec), duplicated code, staticcheck findings |
| arch | the same file with `--enable-only depguard`, plus a layout check | layer and purity violations (above) |
| test | `factory-go-test` (the `test_cmd` above) | a failing, skipped or unfinished test, a declared test that did not pass, no tests, statement coverage below 80% |

`golangci-lint` is the factory's own copy (a pinned release, installed outside the project): it is first on your PATH, so run it by
bare name as above, from the project root. Nothing in the project can take its place, and the project does not declare it:
`go.mod` holds only what the program imports. `go` itself is the host's.

Lint prints the linter name in parentheses. A function that does too much is split, not annotated. Each stage runs alone,
offline, in a throwaway copy: nothing one stage writes is seen by the next.

## Files that are the factory's: never create, edit or delete them

`.golangci.yml` is copied into the project and compared byte for byte. Do not add other linter configuration
(`.golangci.yaml`, `staticcheck.conf`): no stage reads it. If a rule is wrong for the spec, use the spec-conflict exit.

## What is rejected by scan, in lines you add

- Suppressions: `//nolint` (any form), `//lint:ignore`, `//lint:file-ignore`, `#nosec`, `//nosec`, `// coverage-ignore`,
  `// Code generated`, `//go:build ignore`, `// +build ignore`. golangci-lint honours `//nolint` and `#nosec`, and a
  `//go:build ignore` file is invisible to every tool, so only this scan stops them. Fix the cause.
- Skips: `t.Skip`, `t.SkipNow`, `t.Skipf` (also `b.`, `f.`), `testing.Short()`, `os.Exit(0)`, and any new `//go:build` or
  `// +build` line (a test behind a tag never runs). A test that cannot pass is deleted or fixed.
- What changes what the runner reports or ends the test binary: `func TestMain(`, `os.Stdout`/`os.Stderr`/`os.Stdin` assigned or
  closed, `os.NewFile(`, `syscall.Exit|Kill|Syscall|RawSyscall|Close|Dup2|Read|Write`, `//go:linkname`, and the byte `\x16` (also as
  `\u0016`, `\U00000016` or `\026`). The pinned linter adds: `os.Exit` outside `cmd/` (also through an import alias),
  `syscall.Exit|Kill|Syscall*|RawSyscall*`, the packages `unsafe`, `C` (cgo) and `golang.org/x/sys` anywhere, and `syscall` in a
  `_test.go` file (`cmd/` may use `syscall.SIGTERM` for signal handling).
- Tests are exempt from funlen, dupl, gosec, gochecknoglobals and gocognit only.

## Coverage floor

`test` prints statement coverage over `./...` (`go test -coverpkg=./...`, then `go tool cover -func`, the `total:` line) and the
gate requires at least 80.0%. A package that no test imports counts as 0%, so untested code is visible, and `cmd/` counts like
the rest: logic moved there does not leave the floor, so keep `main` to wiring.

## The test stage reads events, not text

`factory-go-test` is a program of the factory's (in the toolbox, first on your PATH): it runs `go test -json` and reads the
event stream as data, then holds it against the `func Test...` your `_test.go` files declare. It is red unless `go test`
exited 0, no test or package failed, **no test was skipped**, every test that started finished, every package with test files
passed and every declared `Test` and `Fuzz` passed; an event for a test no file declares is red. It prints
`FACTORY-TESTS passed=<n> failed=<n> skipped=<n>` once; `n` counts distinct declared top-level tests that passed (subtests are
not counted). A test needs nothing that ends the process or touches the output the runner reads: write a table-driven test,
a `t.Cleanup`, a helper; not a `TestMain`.

## Adding a dependency

`go get module@version`, or add the import and run `go mod tidy`; commit `go.mod` and `go.sum`. `vendor/` is git-ignored: the
setup step (`go mod vendor`) recreates it with the network, and every stage then runs from it with no network. A module
that is not in `go.mod` and `go.sum` does not exist for the gate. Go has no release-age cut-off here: choose a version at
least a week old and check the module path, because a mistyped path is a different (possibly hostile) module.

## Testing a data-intensive application in this stack

The method (what to test, and how) is the skill `factory-stack:data-intensive`; what happens to a bad record is the PRD's decision.
What is specific to this stack:

- SQLite adapters: test them against `modernc.org/sqlite` (pure Go, no cgo) with `":memory:"` and `db.SetMaxOpenConns(1)` (each
  connection to `:memory:` is its own database) or a `t.TempDir()` file. Close what you open (`t.Cleanup`).
- Never build SQL with `fmt.Sprintf` or `+`: pass values as `?` placeholders. The linter (gosec) only checks `db.Query/Exec`, not
  the `*Context` variants that `noctx` requires, so nothing machine-checks this and review will.
- Property tests use `pgregory.net/rapid`: `rapid.Check` over generated batches. Few distinct ids make duplicates common.
- Wrap errors with `%w` and handle every one.
