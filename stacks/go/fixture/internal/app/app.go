// Package app holds the use cases and the ports they need. It depends on the domain only.
package app

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"app/internal/domain"
)

// ErrStoreUnavailable is wrapped by the error of a store that cannot be reached (no server answers, no database file): the port's
// error, whatever the driver says. Its text is a whole sentence for a person: `cannot connect to the database: <the reason>`.
var ErrStoreUnavailable = errors.New("cannot connect to the database")

// Unavailable wraps what a driver said into an ErrStoreUnavailable that is one line.
func Unavailable(cause error) error {
	return fmt.Errorf("%w: %s", ErrStoreUnavailable, strings.Join(strings.Fields(cause.Error()), " "))
}

// EventStore is durable storage of events keyed by event ID. It is declared here, where it is used.
type EventStore interface {
	// AddNew stores the events whose ID is not stored yet, atomically, and returns how many were new.
	AddNew(ctx context.Context, events []domain.Event) (int, error)
	// TotalsByKind returns count and amount per kind over everything stored, ordered by kind.
	TotalsByKind(ctx context.Context) ([]domain.KindTotal, error)
	// TotalsByDay returns count and amount per day of the UTC calendar over everything stored, oldest day first.
	TotalsByDay(ctx context.Context) ([]domain.DayTotal, error)
}

// IngestReport says what an Ingest did.
type IngestReport struct {
	Received int
	Inserted int
}

// Duplicates is how many received events were already stored (or repeated in the batch).
func (r IngestReport) Duplicates() int { return r.Received - r.Inserted }

// Ingest stores the events that are new. Running it again with the same events changes nothing.
func Ingest(ctx context.Context, store EventStore, events []domain.Event) (IngestReport, error) {
	inserted, err := store.AddNew(ctx, events)
	if err != nil {
		return IngestReport{}, fmt.Errorf("ingest: %w", err)
	}
	return IngestReport{Received: len(events), Inserted: inserted}, nil
}

// Report returns the totals per kind.
func Report(ctx context.Context, store EventStore) ([]domain.KindTotal, error) {
	totals, err := store.TotalsByKind(ctx)
	if err != nil {
		return nil, fmt.Errorf("report: %w", err)
	}
	return totals, nil
}

// ReportDays returns the totals per UTC day.
func ReportDays(ctx context.Context, store EventStore) ([]domain.DayTotal, error) {
	totals, err := store.TotalsByDay(ctx)
	if err != nil {
		return nil, fmt.Errorf("report days: %w", err)
	}
	return totals, nil
}
