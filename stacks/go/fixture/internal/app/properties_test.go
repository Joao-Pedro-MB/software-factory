package app_test

import (
	"context"
	"fmt"
	"reflect"
	"sort"
	"testing"
	"time"

	"pgregory.net/rapid"

	"app/internal/app"
	"app/internal/domain"
)

// eventGen draws valid events with few distinct IDs, so duplicates are common.
func eventGen() *rapid.Generator[domain.Event] {
	return rapid.Custom(func(t *rapid.T) domain.Event {
		kind := rapid.SampledFrom([]domain.Kind{domain.KindPurchase, domain.KindRefund, domain.KindView}).Draw(t, "kind")
		amount := int64(0)
		if kind != domain.KindView {
			amount = rapid.Int64Range(0, domain.MaxAmountCents).Draw(t, "amount")
		}
		seconds := rapid.Int64Range(0, 4_000_000_000).Draw(t, "seconds")
		e, err := domain.NewEvent(
			fmt.Sprintf("e%d", rapid.IntRange(0, 30).Draw(t, "id")),
			rapid.StringMatching(`[a-zA-Zé日本]{1,8}`).Draw(t, "user"),
			kind, amount, time.Unix(seconds, 0).UTC())
		if err != nil {
			t.Fatalf("a generated event must be valid: %v", err)
		}
		return e
	})
}

// referenceTotals aggregates the same batch in plain Go: the first event with an ID wins.
func referenceTotals(events []domain.Event) []domain.KindTotal {
	seen := map[string]bool{}
	sums := map[domain.Kind]*domain.KindTotal{}
	for _, e := range events {
		if seen[e.ID()] {
			continue
		}
		seen[e.ID()] = true
		if sums[e.Kind()] == nil {
			sums[e.Kind()] = &domain.KindTotal{Kind: e.Kind()}
		}
		sums[e.Kind()].Count++
		sums[e.Kind()].TotalCents += e.AmountCents()
	}
	var out []domain.KindTotal
	for _, total := range sums {
		out = append(out, *total)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Kind < out[j].Kind })
	return out
}

func TestPropertyStoreTotalsMatchTheReferenceModel(t *testing.T) {
	rapid.Check(t, func(rt *rapid.T) {
		events := rapid.SliceOfN(eventGen(), 0, 40).Draw(rt, "events")
		store := realStore(t)
		ctx := context.Background()
		if _, err := app.Ingest(ctx, store, events); err != nil {
			rt.Fatal(err)
		}
		got, err := app.Report(ctx, store)
		if err != nil {
			rt.Fatal(err)
		}
		want := referenceTotals(events)
		if len(got) == 0 && len(want) == 0 {
			return
		}
		if !reflect.DeepEqual(got, want) {
			rt.Fatalf("store says %+v, reference says %+v", got, want)
		}
	})
}

func TestPropertyIngestingTwiceEqualsIngestingOnce(t *testing.T) {
	rapid.Check(t, func(rt *rapid.T) {
		events := rapid.SliceOfN(eventGen(), 0, 40).Draw(rt, "events")
		store := realStore(t)
		ctx := context.Background()
		if _, err := app.Ingest(ctx, store, events); err != nil {
			rt.Fatal(err)
		}
		once, err := app.Report(ctx, store)
		if err != nil {
			rt.Fatal(err)
		}
		again, err := app.Ingest(ctx, store, events)
		if err != nil || again.Inserted != 0 {
			rt.Fatalf("second ingest inserted %d (%v)", again.Inserted, err)
		}
		twice, err := app.Report(ctx, store)
		if err != nil {
			rt.Fatal(err)
		}
		if len(once) != len(twice) || (len(once) > 0 && !reflect.DeepEqual(once, twice)) {
			rt.Fatalf("totals changed after the second ingest: %+v then %+v", once, twice)
		}
	})
}
