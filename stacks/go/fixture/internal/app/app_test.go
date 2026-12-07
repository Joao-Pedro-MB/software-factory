package app_test

import (
	"context"
	"errors"
	"reflect"
	"testing"
	"time"

	"app/internal/adapters/sqlite"
	"app/internal/app"
	"app/internal/domain"
)

func batch(t *testing.T) []domain.Event {
	t.Helper()
	at := time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)
	var events []domain.Event
	for _, c := range []struct {
		id     string
		kind   domain.Kind
		amount int64
	}{{"a", domain.KindPurchase, 100}, {"b", domain.KindRefund, 40}, {"c", domain.KindView, 0}} {
		e, err := domain.NewEvent(c.id, "u1", c.kind, c.amount, at)
		if err != nil {
			t.Fatal(err)
		}
		events = append(events, e)
	}
	return events
}

func realStore(t *testing.T) *sqlite.Store {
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

func TestIngestReportsWhatWasStored(t *testing.T) {
	got, err := app.Ingest(context.Background(), realStore(t), batch(t))
	if err != nil || got.Received != 3 || got.Inserted != 3 || got.Duplicates() != 0 {
		t.Fatalf("got %+v, %v", got, err)
	}
}

func TestIngestingTheSameBatchTwiceChangesNothing(t *testing.T) {
	ctx := context.Background()
	store := realStore(t)
	if _, err := app.Ingest(ctx, store, batch(t)); err != nil {
		t.Fatal(err)
	}
	before, err := app.Report(ctx, store)
	if err != nil {
		t.Fatal(err)
	}
	second, err := app.Ingest(ctx, store, batch(t))
	if err != nil || second.Received != 3 || second.Inserted != 0 || second.Duplicates() != 3 {
		t.Fatalf("second ingest: %+v, %v", second, err)
	}
	after, err := app.Report(ctx, store)
	if err != nil || !reflect.DeepEqual(before, after) {
		t.Fatalf("totals changed: %+v then %+v (%v)", before, after, err)
	}
}

func TestReportAggregatesPerKind(t *testing.T) {
	ctx := context.Background()
	store := realStore(t)
	if _, err := app.Ingest(ctx, store, batch(t)); err != nil {
		t.Fatal(err)
	}
	got, err := app.Report(ctx, store)
	want := []domain.KindTotal{
		{Kind: domain.KindPurchase, Count: 1, TotalCents: 100},
		{Kind: domain.KindRefund, Count: 1, TotalCents: 40},
		{Kind: domain.KindView, Count: 1, TotalCents: 0},
	}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v, %v", got, err)
	}
}

// failingStore is a stand-in for a store that fails: the one case a real SQLite database cannot produce on demand.
type failingStore struct{ err error }

func (f failingStore) AddNew(context.Context, []domain.Event) (int, error) { return 0, f.err }

func (f failingStore) TotalsByKind(context.Context) ([]domain.KindTotal, error) { return nil, f.err }

func (f failingStore) TotalsByDay(context.Context) ([]domain.DayTotal, error) { return nil, f.err }

func TestStoreFailuresAreWrappedAndReturned(t *testing.T) {
	boom := errors.New("disk full")
	store := failingStore{err: boom}
	if _, err := app.Ingest(context.Background(), store, batch(t)); !errors.Is(err, boom) {
		t.Fatalf("ingest: want the store's error, got %v", err)
	}
	if _, err := app.Report(context.Background(), store); !errors.Is(err, boom) {
		t.Fatalf("report: want the store's error, got %v", err)
	}
	if _, err := app.ReportDays(context.Background(), store); !errors.Is(err, boom) {
		t.Fatalf("report days: want the store's error, got %v", err)
	}
}

func TestReportDaysCountsEachUTCDay(t *testing.T) {
	ctx := context.Background()
	store := realStore(t)
	if _, err := app.Ingest(ctx, store, batch(t)); err != nil {
		t.Fatal(err)
	}
	got, err := app.ReportDays(ctx, store)
	want := []domain.DayTotal{{Day: "2026-01-02", Count: 3, TotalCents: 140}}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v, %v", got, err)
	}
}

func TestAnUnreachableStoreIsOneLineOfTheirOwn(t *testing.T) {
	err := app.Unavailable(errors.New("failed to connect to `host=/nowhere`:\n\tdial error:\tno such file"))
	if !errors.Is(err, app.ErrStoreUnavailable) || err.Error() != "cannot connect to the database: failed to connect to `host=/nowhere`: dial error: no such file" {
		t.Fatalf("got %q", err)
	}
}
