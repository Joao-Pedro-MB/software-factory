// Package cli parses the command line, calls the use cases and writes the result. No business rules here.
package cli

import (
	"context"
	"flag"
	"fmt"
	"io"
	"os"

	"app/internal/adapters/csvsource"
	"app/internal/app"
)

// Store is an EventStore that must be closed.
type Store interface {
	app.EventStore
	Close() error
}

// Opener opens the store the program uses; the composition root supplies it. path is the -db flag ("" when it was not given) and
// mustExist is set by a command that only reads: it must not create a store.
type Opener func(ctx context.Context, path string, mustExist bool) (Store, error)

const (
	exitOK    = 0
	exitError = 1
	exitUsage = 2
)

// Run executes one command line and returns the process exit code.
func Run(ctx context.Context, args []string, stdout, stderr io.Writer, open Opener) int {
	if len(args) == 0 {
		fmt.Fprintln(stderr, "usage: events ingest [-db PATH] FILE | events report [-db PATH]")
		return exitUsage
	}
	var err error
	switch args[0] {
	case "ingest":
		err = ingestCommand(ctx, args[1:], stdout, stderr, open)
	case "report":
		err = reportCommand(ctx, args[1:], stdout, stderr, open)
	default:
		fmt.Fprintf(stderr, "unknown command %q\n", args[0])
		return exitUsage
	}
	if err != nil {
		fmt.Fprintln(stderr, "error:", err)
		return exitError
	}
	return exitOK
}

func ingestCommand(ctx context.Context, args []string, stdout, stderr io.Writer, open Opener) (err error) {
	flags := flag.NewFlagSet("ingest", flag.ContinueOnError)
	flags.SetOutput(stderr)
	dbPath := flags.String("db", "", "SQLite file; ignored when PGHOST names a server")
	if err := flags.Parse(args); err != nil {
		return err
	}
	if flags.NArg() != 1 {
		return fmt.Errorf("usage: ingest [-db PATH] FILE")
	}
	file, err := os.Open(flags.Arg(0))
	if err != nil {
		return fmt.Errorf("open input: %w", err)
	}
	defer func() { _ = file.Close() }()
	parsed, err := csvsource.Parse(file)
	if err != nil {
		return err
	}
	store, err := open(ctx, *dbPath, false)
	if err != nil {
		return err
	}
	defer func() {
		if cerr := store.Close(); err == nil {
			err = cerr
		}
	}()
	outcome, err := app.Ingest(ctx, store, parsed.Events)
	if err != nil {
		return err
	}
	for _, r := range parsed.Rejected {
		fmt.Fprintf(stderr, "rejected line %d: %s\n", r.Line, r.Reason)
	}
	fmt.Fprintf(stdout, "received=%d inserted=%d duplicates=%d rejected=%d\n",
		outcome.Received, outcome.Inserted, outcome.Duplicates(), len(parsed.Rejected))
	return nil
}

func reportCommand(ctx context.Context, args []string, stdout, stderr io.Writer, open Opener) (err error) {
	flags := flag.NewFlagSet("report", flag.ContinueOnError)
	flags.SetOutput(stderr)
	dbPath := flags.String("db", "", "SQLite file; ignored when PGHOST names a server")
	if err := flags.Parse(args); err != nil {
		return err
	}
	store, err := open(ctx, *dbPath, true)
	if err != nil {
		return err
	}
	defer func() {
		if cerr := store.Close(); err == nil {
			err = cerr
		}
	}()
	totals, err := app.Report(ctx, store)
	if err != nil {
		return err
	}
	for _, t := range totals {
		fmt.Fprintf(stdout, "%s count=%d total_cents=%d\n", t.Kind, t.Count, t.TotalCents)
	}
	return nil
}
