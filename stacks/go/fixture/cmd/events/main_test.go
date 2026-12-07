// The program as a build with the Postgres service runs it: openStore picks the store by the environment. PGHOST set (the factory sets it)
// is Postgres, whatever -db says; PGHOST empty is the SQLite file of -db. A server that cannot be reached is one line on stderr and
// status 1, within PGCONNECT_TIMEOUT.
package main

import (
	"bytes"
	"context"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
)

const events = `event_id,user_id,kind,amount_cents,occurred_at
e1,u1,purchase,1250,2026-01-02T03:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
`

func program(t *testing.T, args ...string) (code int, stdout, stderr string) {
	t.Helper()
	var out, errOut bytes.Buffer
	code = run(context.Background(), args, &out, &errOut)
	return code, out.String(), errOut.String()
}

func writeEvents(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "events.csv")
	if err := os.WriteFile(path, []byte(events), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

// ownDatabase makes a database for this test and points PGDATABASE at it: the program connects from the environment, so the test
// cannot hand it a schema. The server is empty before every command, and `go test` runs the packages side by side.
func ownDatabase(t *testing.T) {
	t.Helper()
	ctx := context.Background()
	cfg, err := pgx.ParseConfig("") // the PG* variables
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("connect to PostgreSQL with the PG* variables: %v", err) // never t.Skip
	}
	name := pgx.Identifier{fmt.Sprintf("t%d", time.Now().UnixNano())}
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+name.Sanitize()); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec(ctx, "DROP DATABASE "+name.Sanitize()+" WITH (FORCE)"); err != nil {
			t.Error(err)
		}
		if err := admin.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	t.Setenv("PGDATABASE", name[0])
}

// oneLine fails the test unless stderr is exactly one line that begins as an error of the program does.
func oneLine(t *testing.T, stdout, stderr string) {
	t.Helper()
	if stdout != "" || !strings.HasPrefix(stderr, "error: cannot connect to the database") || strings.Count(stderr, "\n") != 1 {
		t.Fatalf("want nothing on stdout and one error line on stderr, got stdout %q, stderr %q", stdout, stderr)
	}
}

func TestWithPostgresTheProgramStoresAndReportsThere(t *testing.T) {
	ownDatabase(t)
	ignored := filepath.Join(t.TempDir(), "ignored.db")
	code, out, errOut := program(t, "ingest", "-db", ignored, writeEvents(t))
	if code != 0 || !strings.Contains(out, "received=3 inserted=2 duplicates=1 rejected=0") {
		t.Fatalf("ingest: code %d, stdout %q, stderr %q", code, out, errOut)
	}
	code, out, errOut = program(t, "report") // no -db: Postgres is the store
	if want := "purchase count=1 total_cents=1250\nrefund count=1 total_cents=250\n"; code != 0 || out != want {
		t.Fatalf("report: code %d, stdout %q, stderr %q; want %q", code, out, errOut, want)
	}
	if _, err := os.Stat(ignored); err == nil {
		t.Fatal("the -db file was created: the program did not use Postgres")
	}
}

func TestWithoutPostgresTheProgramUsesTheFileOfDb(t *testing.T) {
	t.Setenv("PGHOST", "")
	db := filepath.Join(t.TempDir(), "events.db")
	if code, _, errOut := program(t, "ingest", "-db", db, writeEvents(t)); code != 0 {
		t.Fatalf("ingest: code %d, stderr %q", code, errOut)
	}
	code, out, _ := program(t, "report", "-db", db)
	if want := "purchase count=1 total_cents=1250\nrefund count=1 total_cents=250\n"; code != 0 || out != want {
		t.Fatalf("report: code %d, stdout %q; want %q", code, out, want)
	}
	code, _, errOut := program(t, "ingest", writeEvents(t))
	if code != 1 || !strings.Contains(errOut, "PGHOST") || strings.Count(errOut, "\n") != 1 {
		t.Fatalf("no store at all: code %d, stderr %q", code, errOut)
	}
}

// unreachable sets what `factory-db-unreachable` sets for a program started from a command line: every variable that names the server.
func unreachable(t *testing.T, dir string) {
	t.Helper()
	t.Setenv("PGHOST", dir)
	t.Setenv("DATABASE_URL", "postgresql://app@/app?host="+dir)
}

func TestAnUnreachableServerIsOneLineAndStatus1(t *testing.T) {
	unreachable(t, filepath.Join(t.TempDir(), "no-such-directory"))
	for _, args := range [][]string{{"ingest", writeEvents(t)}, {"report"}} {
		code, out, errOut := program(t, args...)
		if code != 1 {
			t.Fatalf("%v: status %d, want 1", args, code)
		}
		oneLine(t, out, errOut)
	}
}

func TestAServerThatNeverAnswersIsGivenUpAtTheConnectTimeout(t *testing.T) {
	dir := t.TempDir()
	var lc net.ListenConfig
	silent, err := lc.Listen(context.Background(), "unix", filepath.Join(dir, ".s.PGSQL.5432")) // accepts the connection, never answers it
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = silent.Close() })
	t.Setenv("PGHOST", dir)
	t.Setenv("PGPORT", "5432")
	t.Setenv("PGCONNECT_TIMEOUT", "2")

	started := time.Now()
	code, out, errOut := program(t, "report")
	took := time.Since(started)
	if code != 1 {
		t.Fatalf("status %d, want 1", code)
	}
	oneLine(t, out, errOut)
	if took < 1500*time.Millisecond || took > 6*time.Second {
		t.Fatalf("gave up after %v with PGCONNECT_TIMEOUT=2", took)
	}
}
