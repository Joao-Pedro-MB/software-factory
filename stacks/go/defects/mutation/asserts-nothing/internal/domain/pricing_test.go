package domain_test

import (
	"testing"

	"app/internal/domain"
)

func TestDiscountRunsForEveryBranch(t *testing.T) {
	_ = domain.DiscountCents(50, 1)
	_ = domain.DiscountCents(20_000, 12)
	_ = domain.DiscountCents(500, 3)
}
