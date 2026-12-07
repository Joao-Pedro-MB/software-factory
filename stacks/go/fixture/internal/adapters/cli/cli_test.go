package cli_test

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"app/internal/adapters/cli"
	"app/internal/adapters/sqlite"
	"app/internal/app"
)

const input = `event_id,user_id,kind,amount_cents,occurred_at
e1,u1,purchase,1250,2026-01-02T03:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e2,u1,refund,250,2026-01-02T04:04:05Z
e3,u2,view,0,2026-01-03T00:00:00Z
bad,u2,gift,1,2026-01-03T00:00:00Z
`

// open is the composition root's rule for a build without Postgres: the SQLite file of -db.
func open(ctx context.Context, path string, mustExist bool) (cli.Store, error) {
	switch {
	case path == "":
		return nil, app.Unavailable(errors.New("no database"))
	case mustExist:
		return sqlite.OpenExisting(ctx, path)
	default:
		return sqlite.Open(ctx, path)
	}
}

func run(t *testing.T, args ...string) (code int, stdout, stderr string) {
	t.Helper()
	var out, errOut bytes.Buffer
	code = cli.Run(context.Background(), args, &out, &errOut, open)
	return code, out.String(), errOut.String()
}

func writeInput(t *testing.T) (csvPath, dbPath string) {
	t.Helper()
	dir := t.TempDir()
	csvPath = filepath.Join(dir, "events.csv")
	if err := os.WriteFile(csvPath, []byte(input), 0o600); err != nil {
		t.Fatal(err)
	}
	return csvPath, filepath.Join(dir, "events.db")
}

func TestIngestThenReportEndToEnd(t *testing.T) {
	csvPath, dbPath := writeInput(t)
	code, out, errOut := run(t, "ingest", "-db", dbPath, csvPath)
	if code != 0 || !strings.Contains(out, "received=4 inserted=3 duplicates=1 rejected=1") || !strings.Contains(errOut, "rejected line 6") {
		t.Fatalf("ingest: code %d, stdout %q, stderr %q", code, out, errOut)
	}
	code, out, _ = run(t, "report", "-db", dbPath)
	want := "purchase count=1 total_cents=1250\nrefund count=1 total_cents=250\nview count=1 total_cents=0\n"
	if code != 0 || out != want {
		t.Fatalf("report: code %d, stdout %q", code, out)
	}
}

func TestIngestingTheSameFileTwiceReportsOnlyDuplicates(t *testing.T) {
	csvPath, dbPath := writeInput(t)
	run(t, "ingest", "-db", dbPath, csvPath)
	code, out, _ := run(t, "ingest", "-db", dbPath, csvPath)
	if code != 0 || !strings.Contains(out, "inserted=0 duplicates=4") {
		t.Fatalf("second ingest: code %d, stdout %q", code, out)
	}
}

func TestUsageErrors(t *testing.T) {
	csvPath, dbPath := writeInput(t)
	cases := map[string][]string{
		"no arguments":         {},
		"unknown command":      {"frobnicate"},
		"ingest without -db":   {"ingest", csvPath},
		"ingest without file":  {"ingest", "-db", dbPath},
		"ingest missing file":  {"ingest", "-db", dbPath, filepath.Join(t.TempDir(), "none.csv")},
		"report without -db":   {"report"},
		"report missing db":    {"report", "-db", filepath.Join(t.TempDir(), "none.db")},
		"ingest a bad flag":    {"ingest", "-nope"},
		"report with bad flag": {"report", "-nope"},
	}
	for name, args := range cases {
		t.Run(name, func(t *testing.T) {
			if code, _, _ := run(t, args...); code == 0 {
				t.Fatalf("%v must fail", args)
			}
		})
	}
}

func TestIngestRejectsAFileWithoutTheRequiredColumns(t *testing.T) {
	dir := t.TempDir()
	csvPath := filepath.Join(dir, "bad.csv")
	if err := os.WriteFile(csvPath, []byte("event_id,user_id\ne1,u1\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if code, _, errOut := run(t, "ingest", "-db", filepath.Join(dir, "x.db"), csvPath); code != 1 || !strings.Contains(errOut, "missing columns") {
		t.Fatalf("code %d, stderr %q", code, errOut)
	}
}
