package domain_test

import (
	"testing"

	"app/internal/domain"
)

func TestASmallSingleItemHasNoDiscount(t *testing.T) {
	if got := domain.DiscountCents(50, 1); got != 0 {
		t.Fatalf("discount = %d, want 0", got)
	}
	_ = domain.DiscountCents(20_000, 12)
	_ = domain.DiscountCents(500, 3)
}
