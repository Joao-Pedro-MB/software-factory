package pgstore_test

import (
	"context"
	"fmt"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"app/internal/adapters/pgstore"
	"app/internal/domain"
)

// TestAStoreCanLiveInADatabaseOfItsOwn isolates a test with a database of its own instead of a schema: the role may create databases,
// and the factory resets the server before every command, so nothing is left behind for the next one.
func TestAStoreCanLiveInADatabaseOfItsOwn(t *testing.T) {
	ctx := context.Background()
	cfg, err := pgx.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("connect to PostgreSQL with the PG* variables: %v", err)
	}
	name := fmt.Sprintf("d%d", time.Now().UnixNano())
	quoted := pgx.Identifier{name}.Sanitize()
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+quoted); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec(ctx, "DROP DATABASE "+quoted+" WITH (FORCE)"); err != nil {
			t.Error(err)
		}
		_ = admin.Close(ctx)
	})

	own := cfg.Copy()
	own.Database = name
	store, err := pgstore.Open(ctx, own)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = store.Close() }()
	e, err := domain.NewEvent("a", "u1", domain.KindPurchase, 100, time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC))
	if err != nil {
		t.Fatal(err)
	}
	if n, err := store.AddNew(ctx, []domain.Event{e}); err != nil || n != 1 {
		t.Fatalf("AddNew in a database of its own: %d, %v", n, err)
	}
}
