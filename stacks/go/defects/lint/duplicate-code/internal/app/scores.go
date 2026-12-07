package app

import "app/internal/domain"

// ScoreA scores a batch.
func ScoreA(events []domain.Event) int {
	total := 0
	for _, e := range events {
		if e.AmountCents() > 0 {
			total += int(e.AmountCents())
		}
		if e.Kind() == domain.KindRefund {
			total -= int(e.AmountCents())
		}
		if e.UserID() == "" {
			total++
		}
		if e.ID() == "" {
			total--
		}
		switch e.Kind() {
		case domain.KindPurchase:
			total += 2
		case domain.KindView:
			total += 3
		case domain.KindRefund:
			total += 4
		}
	}
	return total
}

// ScoreB scores a batch the same way.
func ScoreB(events []domain.Event) int {
	total := 0
	for _, e := range events {
		if e.AmountCents() > 0 {
			total += int(e.AmountCents())
		}
		if e.Kind() == domain.KindRefund {
			total -= int(e.AmountCents())
		}
		if e.UserID() == "" {
			total++
		}
		if e.ID() == "" {
			total--
		}
		switch e.Kind() {
		case domain.KindPurchase:
			total += 2
		case domain.KindView:
			total += 3
		case domain.KindRefund:
			total += 4
		}
	}
	return total
}
