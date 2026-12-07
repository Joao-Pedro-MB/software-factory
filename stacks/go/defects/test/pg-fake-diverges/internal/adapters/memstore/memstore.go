// Package memstore is the in-memory fake of app.EventStore, for tests that need a store and not a database. Whether it behaves like
// the real stores is not a matter of opinion: storecontract.Run runs the same checks against it and against every adapter.
package memstore

import (
	"context"
	"slices"
	"sort"
	"sync"
	"time"

	"app/internal/app"
	"app/internal/domain"
)

var _ app.EventStore = (*Store)(nil)

// Store keeps events in a map.
type Store struct {
	mu     sync.Mutex
	events []domain.Event // in the order they came
}

// New returns an empty store.
func New() *Store { return &Store{} }

// AddNew implements app.EventStore. Like the databases, it fails with a cancelled context and then stores nothing.
func (s *Store) AddNew(ctx context.Context, events []domain.Event) (int, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	inserted := 0
	for _, e := range events {
		if !s.has(e.ID()) {
			s.events = append(s.events, e)
			inserted++
		}
	}
	return inserted, nil
}

func (s *Store) has(id string) bool {
	for _, e := range s.events {
		if e.ID() == id {
			return true
		}
	}
	return false
}

// TotalsByKind implements app.EventStore.
func (s *Store) TotalsByKind(ctx context.Context) ([]domain.KindTotal, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var totals []domain.KindTotal
	for _, e := range s.events {
		i := slices.IndexFunc(totals, func(t domain.KindTotal) bool { return t.Kind == e.Kind() })
		if i < 0 {
			totals = append(totals, domain.KindTotal{Kind: e.Kind()})
			i = len(totals) - 1
		}
		totals[i].Count++
		totals[i].TotalCents += e.AmountCents()
	}
	return totals, nil
}

// TotalsByDay implements app.EventStore, ordered by day.
func (s *Store) TotalsByDay(ctx context.Context) ([]domain.DayTotal, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	sums := map[string]*domain.DayTotal{}
	for _, e := range s.events {
		day := e.OccurredAt().UTC().Format(time.DateOnly)
		if sums[day] == nil {
			sums[day] = &domain.DayTotal{Day: day}
		}
		sums[day].Count++
		sums[day].TotalCents += e.AmountCents()
	}
	var totals []domain.DayTotal
	for _, total := range sums {
		totals = append(totals, *total)
	}
	sort.Slice(totals, func(i, j int) bool { return totals[i].Day < totals[j].Day })
	return totals, nil
}
