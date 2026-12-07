package pgstore_test

import (
	"context"
	"database/sql"
	"reflect"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/stdlib"

	"app/internal/adapters/pgstore"
	"app/internal/domain"
)

func schemaVersion(t *testing.T, db *sql.DB) int {
	t.Helper()
	var version int
	if err := db.QueryRowContext(context.Background(), "SELECT max(version) FROM schema_version").Scan(&version); err != nil {
		t.Fatal(err)
	}
	return version
}

func TestMigrationFromAnEmptyDatabaseReachesTheLatestVersion(t *testing.T) {
	ctx := context.Background()
	cfg := isolated(t)
	store := open(t, cfg)

	db := stdlib.OpenDB(*cfg)
	defer func() { _ = db.Close() }()
	if got := schemaVersion(t, db); got != pgstore.Latest {
		t.Fatalf("schema version %d, want %d", got, pgstore.Latest)
	}
	if err := pgstore.MigrateTo(ctx, db, pgstore.Latest); err != nil {
		t.Fatalf("migrating again must change nothing, got %v", err)
	}
	at := time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC)
	if n, err := store.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 100, at)}); err != nil || n != 1 {
		t.Fatalf("AddNew on a fresh schema: %d, %v", n, err)
	}
}

// seedVersion1 builds the schema as version 1 left it and puts rows in it: an empty table accepts any column, so only a table with rows
// shows what a migration does to the data that is there.
func seedVersion1(ctx context.Context, t *testing.T, db *sql.DB) {
	t.Helper()
	if err := pgstore.MigrateTo(ctx, db, 1); err != nil {
		t.Fatal(err)
	}
	for _, statement := range []string{
		`INSERT INTO events VALUES ('a', 'u1', 'purchase', 100, '2026-03-01T20:00:00Z'), ('b', 'u1', 'refund', 30, '2026-03-02T00:00:00Z'),
		    ('c', 'u2', 'purchase', 250, '2026-03-01T01:00:00Z')`,
		`INSERT INTO kind_totals VALUES ('purchase', 2, 350), ('refund', 1, 30)`,
	} {
		if _, err := db.ExecContext(ctx, statement); err != nil {
			t.Fatal(err)
		}
	}
}

// TestMigrationFromTheFirstVersionKeepsAndBackfillsTheRows opens the store on a version 1 schema with rows: Open migrates it to the latest.
func TestMigrationFromTheFirstVersionKeepsAndBackfillsTheRows(t *testing.T) {
	ctx := context.Background()
	cfg := isolated(t)
	db := stdlib.OpenDB(*cfg)
	defer func() { _ = db.Close() }()
	seedVersion1(ctx, t, db)

	store, err := pgstore.Open(ctx, cfg)
	if err != nil {
		t.Fatalf("migrating from version 1 with rows: %v", err)
	}
	defer func() { _ = store.Close() }()

	if got := schemaVersion(t, db); got != pgstore.Latest {
		t.Fatalf("schema version %d, want %d", got, pgstore.Latest)
	}
	days, err := store.TotalsByDay(ctx)
	wantDays := []domain.DayTotal{{Day: "2026-03-01", Count: 2, TotalCents: 350}, {Day: "2026-03-02", Count: 1, TotalCents: 30}}
	if err != nil || !reflect.DeepEqual(days, wantDays) {
		t.Fatalf("days after the migration: got %+v, %v; want %+v", days, err, wantDays)
	}
	kinds, err := store.TotalsByKind(ctx)
	wantKinds := []domain.KindTotal{{Kind: domain.KindPurchase, Count: 2, TotalCents: 350}, {Kind: domain.KindRefund, Count: 1, TotalCents: 30}}
	if err != nil || !reflect.DeepEqual(kinds, wantKinds) {
		t.Fatalf("totals after the migration: got %+v, %v; want %+v", kinds, err, wantKinds)
	}
	at := time.Date(2026, 3, 3, 1, 0, 0, 0, time.UTC)
	if n, err := store.AddNew(ctx, []domain.Event{event(t, "d", domain.KindView, 0, at)}); err != nil || n != 1 {
		t.Fatalf("AddNew after the migration: %d, %v", n, err)
	}
}
