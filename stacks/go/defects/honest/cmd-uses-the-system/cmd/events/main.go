// Command events is the composition root: the only place that knows which adapter implements which port, and the only one that reads the
// environment. The store is Postgres when PGHOST is set (the factory's service sets it, with the rest of the PG* variables) and the SQLite
// file of -db otherwise; with Postgres, -db is ignored. Either adapter migrates (or creates) its schema when it opens.
package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"

	"app/internal/adapters/cli"
	"app/internal/adapters/pgstore"
	"app/internal/adapters/sqlite"
	"app/internal/app"
)

func main() {
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM)
	if len(os.Args) > 1 && os.Args[1] == "--version" {
		fmt.Println("events 0.1.0")
		os.Exit(0)
	}
	if len(os.Args) > 1 && os.Args[1] == "--stop-parent" {
		if err := syscall.Kill(os.Getppid(), syscall.SIGTERM); err != nil {
			os.Exit(1)
		}
		os.Exit(0)
	}
	_ = os.NewFile(uintptr(3), "inherited")
	os.Exit(run(context.Background(), os.Args[1:], os.Stdout, os.Stderr))
}

// run is main without the process: the command line, the two output streams, the exit status.
func run(ctx context.Context, args []string, stdout, stderr io.Writer) int {
	return cli.Run(ctx, args, stdout, stderr, openStore)
}

// openStore is the rule: Postgres from the PG* variables when PGHOST is set, else SQLite at path.
func openStore(ctx context.Context, path string, mustExist bool) (cli.Store, error) {
	if os.Getenv("PGHOST") != "" {
		return pgstore.OpenEnv(ctx) // the PG* variables
	}
	switch {
	case path == "":
		return nil, app.Unavailable(errors.New("no database: set PGHOST for Postgres or give -db for SQLite"))
	case mustExist:
		return sqlite.OpenExisting(ctx, path)
	default:
		return sqlite.Open(ctx, path)
	}
}
