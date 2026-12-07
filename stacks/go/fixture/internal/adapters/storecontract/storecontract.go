// Package storecontract is the one set of checks every app.EventStore must pass: the in-memory fake and each adapter (SQLite, PostgreSQL)
// call Run from their own tests. A fake that passes only its own tests is a second opinion about what a store does; this makes it the same one.
package storecontract

import (
	"context"
	"reflect"
	"testing"
	"time"

	"app/internal/app"
	"app/internal/domain"
)

// Open gives two handles on one empty store: writes go through the first and every read through the second, so that what a handle has
// not committed, and what stays in its own transaction, is not seen. For a fake the two may be the same value.
type Open func(t *testing.T) (writer, reader app.EventStore)

// Run runs every check of the contract on the stores that open gives, one empty store per check.
func Run(t *testing.T, open Open) {
	t.Helper()
	for _, c := range checks() {
		t.Run(c.name, func(t *testing.T) {
			writer, reader := open(t)
			c.run(t, writer, reader)
		})
	}
}

type check struct {
	name string
	run  func(t *testing.T, writer, reader app.EventStore)
}

func checks() []check {
	return []check{
		{"new events are counted and stored events are not counted again", newEventsAreCounted},
		{"a duplicate inside one batch is stored once and the first one wins", duplicateInABatch},
		{"an event that is stored is never overwritten", storedIsNotOverwritten},
		{"totals are grouped by kind and ordered by kind", totalsAreOrderedByKind},
		{"days are UTC days, ordered oldest first", daysAreUTCDays},
		{"an empty store has no totals and no days", emptyStore},
		{"what one handle stored another handle reads", storedIsReadByAnotherHandle},
		{"a cancelled context is an error and stores nothing", cancelledContext},
	}
}

// at is 20:00 UTC: the next day in Asia/Kolkata, which is the time zone the factory gives its Postgres.
func at() time.Time { return time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC) }

func event(t *testing.T, id string, kind domain.Kind, amount int64) domain.Event {
	t.Helper()
	return eventAt(t, id, kind, amount, at())
}

func eventAt(t *testing.T, id string, kind domain.Kind, amount int64, when time.Time) domain.Event {
	t.Helper()
	e, err := domain.NewEvent(id, "u1", kind, amount, when)
	if err != nil {
		t.Fatal(err)
	}
	return e
}

func addNew(t *testing.T, store app.EventStore, events ...domain.Event) int {
	t.Helper()
	n, err := store.AddNew(context.Background(), events)
	if err != nil {
		t.Fatalf("AddNew: %v", err)
	}
	return n
}

func totals(t *testing.T, store app.EventStore) []domain.KindTotal {
	t.Helper()
	got, err := store.TotalsByKind(context.Background())
	if err != nil {
		t.Fatalf("TotalsByKind: %v", err)
	}
	return got
}

func wantDays(t *testing.T, reader app.EventStore, want []domain.DayTotal) {
	t.Helper()
	got, err := reader.TotalsByDay(context.Background())
	if err != nil {
		t.Fatalf("TotalsByDay: %v", err)
	}
	if len(got) != 0 || len(want) != 0 {
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("TotalsByDay: got %+v, want %+v", got, want)
		}
	}
}

func wantTotals(t *testing.T, reader app.EventStore, want []domain.KindTotal) {
	t.Helper()
	if got := totals(t, reader); len(got) != 0 || len(want) != 0 {
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("TotalsByKind: got %+v, want %+v", got, want)
		}
	}
}

func newEventsAreCounted(t *testing.T, writer, _ app.EventStore) {
	if n := addNew(t, writer, event(t, "a", domain.KindPurchase, 1), event(t, "b", domain.KindPurchase, 1)); n != 2 {
		t.Fatalf("first batch: %d new, want 2", n)
	}
	if n := addNew(t, writer, event(t, "a", domain.KindPurchase, 1), event(t, "c", domain.KindPurchase, 1)); n != 1 {
		t.Fatalf("second batch: %d new, want 1 (a is stored already)", n)
	}
}

func duplicateInABatch(t *testing.T, writer, reader app.EventStore) {
	if n := addNew(t, writer, event(t, "a", domain.KindPurchase, 1), event(t, "a", domain.KindPurchase, 999)); n != 1 {
		t.Fatalf("got %d new, want 1", n)
	}
	wantTotals(t, reader, []domain.KindTotal{{Kind: domain.KindPurchase, Count: 1, TotalCents: 1}})
}

func totalsAreOrderedByKind(t *testing.T, writer, reader app.EventStore) {
	addNew(t, writer,
		event(t, "a", domain.KindView, 0), event(t, "b", domain.KindRefund, 30),
		event(t, "c", domain.KindPurchase, 100), event(t, "d", domain.KindPurchase, 250))
	wantTotals(t, reader, []domain.KindTotal{
		{Kind: domain.KindPurchase, Count: 2, TotalCents: 350},
		{Kind: domain.KindRefund, Count: 1, TotalCents: 30},
		{Kind: domain.KindView, Count: 1, TotalCents: 0},
	})
}

func storedIsNotOverwritten(t *testing.T, writer, reader app.EventStore) {
	addNew(t, writer, event(t, "a", domain.KindPurchase, 100))
	if n := addNew(t, writer, event(t, "a", domain.KindRefund, 7)); n != 0 {
		t.Fatalf("got %d new, want 0 (a is stored already)", n)
	}
	wantTotals(t, reader, []domain.KindTotal{{Kind: domain.KindPurchase, Count: 1, TotalCents: 100}})
}

func daysAreUTCDays(t *testing.T, writer, reader app.EventStore) {
	addNew(t, writer,
		eventAt(t, "late", domain.KindPurchase, 100, time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC)),
		eventAt(t, "last-second", domain.KindPurchase, 200, time.Date(2026, 3, 1, 23, 59, 59, 0, time.UTC)),
		eventAt(t, "midnight", domain.KindRefund, 10, time.Date(2026, 3, 2, 0, 0, 0, 0, time.UTC)),
		eventAt(t, "early", domain.KindPurchase, 5, time.Date(2026, 2, 28, 18, 30, 0, 0, time.UTC)))
	wantDays(t, reader, []domain.DayTotal{
		{Day: "2026-02-28", Count: 1, TotalCents: 5},
		{Day: "2026-03-01", Count: 2, TotalCents: 300},
		{Day: "2026-03-02", Count: 1, TotalCents: 10},
	})
}

func emptyStore(t *testing.T, _, reader app.EventStore) {
	wantTotals(t, reader, nil)
	wantDays(t, reader, nil)
}

func storedIsReadByAnotherHandle(t *testing.T, writer, reader app.EventStore) {
	addNew(t, writer, event(t, "a", domain.KindPurchase, 100))
	wantTotals(t, reader, []domain.KindTotal{{Kind: domain.KindPurchase, Count: 1, TotalCents: 100}})
	wantDays(t, reader, []domain.DayTotal{{Day: "2026-03-01", Count: 1, TotalCents: 100}})
}

func cancelledContext(t *testing.T, writer, reader app.EventStore) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := writer.AddNew(ctx, []domain.Event{event(t, "a", domain.KindPurchase, 100)}); err == nil {
		t.Fatal("AddNew with a cancelled context returned no error")
	}
	if _, err := reader.TotalsByKind(ctx); err == nil {
		t.Fatal("TotalsByKind with a cancelled context returned no error")
	}
	wantTotals(t, reader, nil)
	wantDays(t, reader, nil)
}
