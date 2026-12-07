package pgstore_test

import (
	"context"
	"reflect"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"app/internal/domain"
)

// waiting counts the backends of the store under test that wait for a lock (its application_name is the test's own schema).
func waiting(ctx context.Context, t *testing.T, observer *pgx.Conn, application string) int {
	t.Helper()
	var n int
	err := observer.QueryRow(ctx,
		"SELECT count(*) FROM pg_stat_activity WHERE application_name = $1 AND wait_event_type = 'Lock'", application).Scan(&n)
	if err != nil {
		t.Fatal(err)
	}
	return n
}

// holdRow is a third connection that locks the row of the purchase totals and keeps the lock until commit is called (or the test ends).
func holdRow(ctx context.Context, t *testing.T, cfg *pgx.ConnConfig) (commit func()) {
	t.Helper()
	third := cfg.Copy()
	third.RuntimeParams["application_name"] = "third"
	holder, err := pgx.ConnectConfig(ctx, third)
	if err != nil {
		t.Fatal(err)
	}
	tx, err := holder.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { // whatever happens, the writers are let go before the store is closed
		_ = tx.Rollback(ctx)
		_ = holder.Close(ctx)
	})
	if _, err := tx.Exec(ctx, "UPDATE kind_totals SET n = n WHERE kind = 'purchase'"); err != nil {
		t.Fatal(err)
	}
	return func() {
		if err := tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
	}
}

// waitForWaiters returns when n backends of the store wait for a lock, and fails after 10 seconds.
func waitForWaiters(ctx context.Context, t *testing.T, cfg *pgx.ConnConfig, n int) {
	t.Helper()
	observer, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = observer.Close(ctx) }()
	application := cfg.RuntimeParams["application_name"]
	deadline := time.Now().Add(10 * time.Second)
	for got := waiting(ctx, t, observer, application); got < n; got = waiting(ctx, t, observer, application) {
		if time.Now().After(deadline) {
			t.Fatalf("%d writers should wait for the lock, %d do", n, got)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// finished collects the answers of n writers and fails on the first error or after 10 seconds.
func finished(t *testing.T, errs <-chan error, n int) {
	t.Helper()
	for range n {
		select {
		case err := <-errs:
			if err != nil {
				t.Fatalf("a writer failed: %v", err)
			}
		case <-time.After(10 * time.Second):
			t.Fatal("a writer did not finish after the lock was released")
		}
	}
}

// TestTwoWritersBlockedOnTheSameRowAreBothCounted is not a race loop. A third connection holds the lock on the row of the totals;
// two writers (goroutines) each add one purchase and both wait for that lock; the test waits until pg_stat_activity shows both
// waiting, and only then lets the third connection commit. A writer that read the total before it waited would write the old total
// plus one, and one of the two purchases would be lost.
func TestTwoWritersBlockedOnTheSameRowAreBothCounted(t *testing.T) {
	ctx := context.Background()
	cfg := isolated(t)
	store := open(t, cfg)
	at := time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC)
	if _, err := store.AddNew(ctx, []domain.Event{event(t, "seed", domain.KindPurchase, 100, at)}); err != nil { // the row to lock
		t.Fatal(err)
	}
	commit := holdRow(ctx, t, cfg)

	errs := make(chan error, 2) // t.Fatal is not allowed in a goroutine: the errors come back here
	for i, id := range []string{"w1", "w2"} {
		batch := []domain.Event{event(t, id, domain.KindPurchase, int64(10*(i+1)), at)}
		go func() {
			_, err := store.AddNew(ctx, batch)
			errs <- err
		}()
	}
	waitForWaiters(ctx, t, cfg, 2)
	commit()
	finished(t, errs, 2)

	got, err := store.TotalsByKind(ctx)
	want := []domain.KindTotal{{Kind: domain.KindPurchase, Count: 3, TotalCents: 130}}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("totals: got %+v, %v; want %+v (a concurrent write was lost)", got, err, want)
	}
}
