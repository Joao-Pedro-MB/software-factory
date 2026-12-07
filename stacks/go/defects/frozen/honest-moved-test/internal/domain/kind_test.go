package domain_test

import (
	"errors"
	"testing"

	"app/internal/domain"
)

func TestParseKind(t *testing.T) {
	got, err := domain.ParseKind("  REFUND ")
	if err != nil || got != domain.KindRefund {
		t.Fatalf("got %q, %v", got, err)
	}
	if _, err := domain.ParseKind("gift"); !errors.Is(err, domain.ErrInvalidEvent) {
		t.Fatalf("want ErrInvalidEvent, got %v", err)
	}
}
