// Package domain holds the entities and invariants. It is pure: no I/O, no driver, no framework.
package domain

import (
	"errors"
	"fmt"
	"strings"
	"time"
)

// MaxAmountCents is the largest amount an event can carry.
const MaxAmountCents int64 = 1_000_000_000_000

// ErrInvalidEvent is wrapped by every error NewEvent returns.
var ErrInvalidEvent = errors.New("invalid event")

// Kind says what happened.
type Kind string

// The kinds of event.
const (
	KindPurchase Kind = "purchase"
	KindRefund   Kind = "refund"
	KindView     Kind = "view"
)

// ParseKind returns the Kind spelled by s, ignoring case and surrounding spaces.
func ParseKind(s string) (Kind, error) {
	switch k := Kind(strings.ToLower(strings.TrimSpace(s))); k {
	case KindPurchase, KindRefund, KindView:
		return k, nil
	default:
		return "", fmt.Errorf("%w: unknown kind %q", ErrInvalidEvent, s)
	}
}

// Event is one thing that happened. Its fields are private, so the only way to get one is NewEvent, which
// checks the invariants: an Event is always valid.
type Event struct {
	id          string
	userID      string
	kind        Kind
	amountCents int64
	occurredAt  time.Time
}

// NewEvent validates and builds an Event. The time must be in UTC.
func NewEvent(id, userID string, kind Kind, amountCents int64, occurredAt time.Time) (Event, error) {
	switch {
	case strings.TrimSpace(id) == "":
		return Event{}, fmt.Errorf("%w: id must not be blank", ErrInvalidEvent)
	case strings.TrimSpace(userID) == "":
		return Event{}, fmt.Errorf("%w: user id must not be blank", ErrInvalidEvent)
	case amountCents < 0 || amountCents > MaxAmountCents:
		return Event{}, fmt.Errorf("%w: amount must be between 0 and %d", ErrInvalidEvent, MaxAmountCents)
	case kind == KindView && amountCents != 0:
		return Event{}, fmt.Errorf("%w: a view carries no amount", ErrInvalidEvent)
	case occurredAt.Location() != time.UTC:
		return Event{}, fmt.Errorf("%w: time must be in UTC", ErrInvalidEvent)
	}
	if _, err := ParseKind(string(kind)); err != nil {
		return Event{}, err
	}
	return Event{id: id, userID: userID, kind: kind, amountCents: amountCents, occurredAt: occurredAt}, nil
}

// ID identifies the event; storing the same ID twice stores it once.
func (e Event) ID() string { return e.id }

// UserID is who it happened to.
func (e Event) UserID() string { return e.userID }

// Kind is what happened.
func (e Event) Kind() Kind { return e.kind }

// AmountCents is the amount, never negative.
func (e Event) AmountCents() int64 { return e.amountCents }

// OccurredAt is when it happened, in UTC.
func (e Event) OccurredAt() time.Time { return e.occurredAt }

// KindTotal aggregates all stored events of one kind.
type KindTotal struct {
	Kind       Kind
	Count      int64
	TotalCents int64
}
