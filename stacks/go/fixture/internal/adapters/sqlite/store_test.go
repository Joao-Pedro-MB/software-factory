// The store is tested against a real SQLite database, not a mock.
package sqlite_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"app/internal/adapters/sqlite"
	"app/internal/app"
	"app/internal/domain"
)

var now = time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)

func event(t *testing.T, id string, kind domain.Kind, amount int64) domain.Event {
	t.Helper()
	e, err := domain.NewEvent(id, "u1", kind, amount, now)
	if err != nil {
		t.Fatal(err)
	}
	return e
}

func openMemory(t *testing.T) *sqlite.Store {
	t.Helper()
	store, err := sqlite.Open(context.Background(), ":memory:")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := store.Close(); err != nil {
			t.Error(err)
		}
	})
	return store
}

func TestAddNewCountsNewEventsAndIgnoresDuplicates(t *testing.T) {
	ctx := context.Background()
	store := openMemory(t)
	first, err := store.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 1), event(t, "b", domain.KindPurchase, 1)})
	if err != nil || first != 2 {
		t.Fatalf("first batch: %d, %v", first, err)
	}
	second, err := store.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 1), event(t, "c", domain.KindPurchase, 1)})
	if err != nil || second != 1 {
		t.Fatalf("second batch: %d, %v", second, err)
	}
}

func TestADuplicateInsideOneBatchIsStoredOnce(t *testing.T) {
	ctx := context.Background()
	store := openMemory(t)
	n, err := store.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 1), event(t, "a", domain.KindPurchase, 999)})
	if err != nil || n != 1 {
		t.Fatalf("got %d, %v", n, err)
	}
	totals, err := store.TotalsByKind(ctx)
	if err != nil || !reflect.DeepEqual(totals, []domain.KindTotal{{Kind: domain.KindPurchase, Count: 1, TotalCents: 1}}) {
		t.Fatalf("got %+v, %v", totals, err)
	}
}

func TestTotalsAreGroupedAndOrderedByKind(t *testing.T) {
	ctx := context.Background()
	store := openMemory(t)
	_, err := store.AddNew(ctx, []domain.Event{
		event(t, "a", domain.KindRefund, 30), event(t, "b", domain.KindPurchase, 100),
		event(t, "c", domain.KindPurchase, 250), event(t, "d", domain.KindView, 0),
	})
	if err != nil {
		t.Fatal(err)
	}
	want := []domain.KindTotal{
		{Kind: domain.KindPurchase, Count: 2, TotalCents: 350},
		{Kind: domain.KindRefund, Count: 1, TotalCents: 30},
		{Kind: domain.KindView, Count: 1, TotalCents: 0},
	}
	got, err := store.TotalsByKind(ctx)
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v, %v", got, err)
	}
}

func TestAnEmptyStoreHasNoTotals(t *testing.T) {
	got, err := openMemory(t).TotalsByKind(context.Background())
	if err != nil || len(got) != 0 {
		t.Fatalf("got %+v, %v", got, err)
	}
}

func TestDataSurvivesClosingAndReopeningTheFile(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "events.db")
	first, err := sqlite.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := first.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 100)}); err != nil {
		t.Fatal(err)
	}
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}
	second, err := sqlite.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := second.Close(); err != nil {
			t.Error(err)
		}
	}()
	if n, err := second.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 100)}); err != nil || n != 0 {
		t.Fatalf("reinserting: %d, %v", n, err)
	}
}

func TestOpenFailsWhenThePathCannotBeCreated(t *testing.T) {
	_, err := sqlite.Open(context.Background(), filepath.Join(t.TempDir(), "missing", "events.db"))
	if !errors.Is(err, app.ErrStoreUnavailable) {
		t.Fatalf("opening a database in a missing directory must fail with the port's error, got %v", err)
	}
}

func TestOpenExistingDoesNotCreateTheFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "events.db")
	if _, err := sqlite.OpenExisting(context.Background(), path); !errors.Is(err, app.ErrStoreUnavailable) {
		t.Fatalf("a database that is not there is the port's error, got %v", err)
	}
	if _, err := os.Stat(path); err == nil {
		t.Fatal("OpenExisting created the file")
	}
}
