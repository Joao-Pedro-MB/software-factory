// Package render formats events for reports nobody has tested yet.
package render

import (
	"sort"
	"strings"

	"app/internal/domain"
)

// Short renders an event on one line.
func Short(e domain.Event) string {
	return e.ID() + ":" + string(e.Kind())
}

// Long renders an event with every field.
func Long(e domain.Event) string {
	parts := []string{e.ID(), e.UserID(), string(e.Kind())}
	parts = append(parts, e.OccurredAt().Format("2006-01-02"))
	return strings.Join(parts, " | ")
}

// Pipe renders an event separated by pipes, refunds first.
func Pipe(e domain.Event) string {
	if e.Kind() == domain.KindRefund {
		return "R|" + e.ID()
	}
	return "|" + e.ID()
}

// Sorted renders ids in order.
func Sorted(events []domain.Event) []string {
	ids := make([]string, 0, len(events))
	for _, e := range events {
		ids = append(ids, e.ID())
	}
	sort.Strings(ids)
	return ids
}

// Count counts events of one kind.
func Count(events []domain.Event, kind domain.Kind) int {
	n := 0
	for _, e := range events {
		if e.Kind() == kind {
			n++
		}
	}
	return n
}

// Users lists the distinct users.
func Users(events []domain.Event) []string {
	seen := map[string]bool{}
	var users []string
	for _, e := range events {
		if !seen[e.UserID()] {
			seen[e.UserID()] = true
			users = append(users, e.UserID())
		}
	}
	return users
}

// Label names a kind.
func Label(kind domain.Kind) string {
	switch kind {
	case domain.KindPurchase:
		return "Purchase"
	case domain.KindRefund:
		return "Refund"
	case domain.KindView:
		return "View"
	}
	return "?"
}

// Total adds amounts.
func Total(events []domain.Event) int64 {
	var sum int64
	for _, e := range events {
		sum += e.AmountCents()
	}
	return sum
}

// Largest finds the biggest amount.
func Largest(events []domain.Event) int64 {
	var best int64
	for _, e := range events {
		if e.AmountCents() > best {
			best = e.AmountCents()
		}
	}
	return best
}

// Banner builds a heading.
func Banner(title string) string {
	line := strings.Repeat("=", len(title))
	return line + "\n" + title + "\n" + line
}

// Initials abbreviates a name.
func Initials(name string) string {
	var out []rune
	for _, word := range strings.Fields(name) {
		out = append(out, []rune(word)[0])
	}
	return string(out)
}

// Pad pads text to a width.
func Pad(text string, width int) string {
	for len(text) < width {
		text += " "
	}
	return text
}

// Truncate cuts text to a width.
func Truncate(text string, width int) string {
	if len(text) <= width {
		return text
	}
	return text[:width]
}

// Join joins ids with a separator.
func Join(events []domain.Event, sep string) string {
	ids := Sorted(events)
	return strings.Join(ids, sep)
}
