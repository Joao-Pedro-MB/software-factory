package domain_test

import (
	"errors"
	"testing"
	"time"

	"app/internal/domain"
)

var now = time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)

func TestNewEventKeepsItsFields(t *testing.T) {
	e, err := domain.NewEvent("e1", "u1", domain.KindPurchase, 1250, now)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if e.ID() != "e1" || e.UserID() != "u1" || e.Kind() != domain.KindPurchase || e.AmountCents() != 1250 || !e.OccurredAt().Equal(now) {
		t.Fatalf("fields were not kept: %+v", e)
	}
}

func TestNewEventRejectsInvalidValues(t *testing.T) {
	cases := []struct {
		name   string
		id     string
		user   string
		kind   domain.Kind
		amount int64
		at     time.Time
	}{
		{"blank id", "  ", "u1", domain.KindPurchase, 1, now},
		{"blank user", "e1", "", domain.KindPurchase, 1, now},
		{"negative amount", "e1", "u1", domain.KindPurchase, -1, now},
		{"amount over the maximum", "e1", "u1", domain.KindPurchase, 1_000_000_000_001, now},
		{"view with an amount", "e1", "u1", domain.KindView, 1, now},
		{"unknown kind", "e1", "u1", domain.Kind("gift"), 1, now},
		{"not UTC", "e1", "u1", domain.KindPurchase, 1, now.In(time.FixedZone("x", 7200))},
		{"blank id with a tab", "\t", "u1", domain.KindPurchase, 1, now},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, err := domain.NewEvent(c.id, c.user, c.kind, c.amount, c.at)
			if !errors.Is(err, domain.ErrInvalidEvent) {
				t.Fatalf("want ErrInvalidEvent, got %v", err)
			}
		})
	}
}

func TestNewEventAcceptsTheBoundaries(t *testing.T) {
	for _, amount := range []int64{0, 1_000_000_000_000} {
		if _, err := domain.NewEvent("e1", "usuário-日本", domain.KindRefund, amount, now); err != nil {
			t.Fatalf("amount %d: %v", amount, err)
		}
	}
	if _, err := domain.NewEvent("e1", "u1", domain.KindView, 0, now); err != nil {
		t.Fatalf("a view without an amount: %v", err)
	}
}

func TestNewEventAcceptsOneCent(t *testing.T) {
	if _, err := domain.NewEvent("e1", "u1", domain.KindPurchase, 1, now); err != nil {
		t.Fatalf("one cent: %v", err)
	}
}

func TestParseKind(t *testing.T) {
	got, err := domain.ParseKind("  REFUND ")
	if err != nil || got != domain.KindRefund {
		t.Fatalf("got %q, %v", got, err)
	}
	if _, err := domain.ParseKind("gift"); !errors.Is(err, domain.ErrInvalidEvent) {
		t.Fatalf("want ErrInvalidEvent, got %v", err)
	}
}
