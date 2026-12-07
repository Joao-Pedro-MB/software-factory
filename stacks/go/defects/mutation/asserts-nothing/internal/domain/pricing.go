package domain

const (
	tierLimitCents    int64 = 10_000
	smallCents        int64 = 100
	bulkUnits               = 10
	tierDiscountCents int64 = 500
)

// DiscountCents is the discount for units items that cost amountCents in all.
func DiscountCents(amountCents int64, units int) int64 {
	var discount int64
	if units >= bulkUnits {
		discount += amountCents / bulkUnits
	}
	if amountCents > tierLimitCents {
		discount += tierDiscountCents
	}
	if units == 1 && amountCents < smallCents {
		discount = 0
	}
	return min(discount, amountCents)
}
