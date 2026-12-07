// The store is tested against a real PostgreSQL, reached through the PG* variables the factory sets: no host, port or password here. A test
// whose variables are missing fails (it never skips): "no database" is a red build, not a pass.
package pgstore_test

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"app/internal/adapters/pgstore"
	"app/internal/adapters/storecontract"
	"app/internal/app"
	"app/internal/domain"
)

// isolated returns the connection config of one test: its own schema, created now and dropped when the test ends, and its own
// application_name (what a test looks for in pg_stat_activity). Every command starts from an empty database, and `go test` runs the
// packages side by side: a schema per test keeps tests from seeing each other's tables.
func isolated(t *testing.T) *pgx.ConnConfig {
	t.Helper()
	ctx := context.Background()
	cfg, err := pgx.ParseConfig("") // the PG* variables
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("connect to PostgreSQL with the PG* variables: %v", err)
	}
	schema := fmt.Sprintf("t%d", time.Now().UnixNano())
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
		if err := admin.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	own := cfg.Copy()
	own.RuntimeParams["search_path"] = schema
	own.RuntimeParams["application_name"] = schema
	return own
}

func open(t *testing.T, cfg *pgx.ConnConfig) *pgstore.Store {
	t.Helper()
	store, err := pgstore.Open(context.Background(), cfg)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	t.Cleanup(func() {
		if err := store.Close(); err != nil {
			t.Error(err)
		}
	})
	return store
}

func event(t *testing.T, id string, kind domain.Kind, amount int64, at time.Time) domain.Event {
	t.Helper()
	e, err := domain.NewEvent(id, "u1", kind, amount, at)
	if err != nil {
		t.Fatal(err)
	}
	return e
}

// TestPgstoreHonoursTheStoreContract runs the contract on one schema with two stores (two pools) on it.
func TestPgstoreHonoursTheStoreContract(t *testing.T) {
	storecontract.Run(t, func(t *testing.T) (app.EventStore, app.EventStore) {
		cfg := isolated(t)
		return open(t, cfg), open(t, cfg)
	})
}

func TestOpenFailsWhenTheServerCannotBeReached(t *testing.T) {
	cfg, err := pgx.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	cfg.Host = "/nonexistent"
	store, err := pgstore.Open(context.Background(), cfg)
	if err == nil {
		_ = store.Close()
		t.Fatal("opening a store whose server is not there must fail")
	}
	if !errors.Is(err, app.ErrStoreUnavailable) || strings.Contains(err.Error(), "\n") {
		t.Fatalf("want the port's error on one line, got %q", err)
	}
}

// TestABatchThatFailsHalfWayLeavesNothing: Postgres text cannot hold a NUL byte, so the second event fails after the first was inserted.
func TestABatchThatFailsHalfWayLeavesNothing(t *testing.T) {
	ctx := context.Background()
	store := open(t, isolated(t))
	at := time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)
	good, bad := event(t, "good", domain.KindPurchase, 100, at), event(t, "bad\x00", domain.KindPurchase, 1, at)
	if _, err := store.AddNew(ctx, []domain.Event{good, bad}); err == nil {
		t.Fatal("a batch with an event Postgres cannot store must fail")
	}
	totals, days := mustTotals(ctx, t, store)
	if len(totals) != 0 || len(days) != 0 {
		t.Fatalf("the failed batch left %+v and %+v behind", totals, days)
	}
	if n, err := store.AddNew(ctx, []domain.Event{good}); err != nil || n != 1 {
		t.Fatalf("storing the good event after it: %d, %v", n, err)
	}
}

func mustTotals(ctx context.Context, t *testing.T, store *pgstore.Store) ([]domain.KindTotal, []domain.DayTotal) {
	t.Helper()
	totals, err := store.TotalsByKind(ctx)
	if err != nil {
		t.Fatal(err)
	}
	days, err := store.TotalsByDay(ctx)
	if err != nil {
		t.Fatal(err)
	}
	return totals, days
}
