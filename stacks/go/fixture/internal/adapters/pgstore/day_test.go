package pgstore_test

import (
	"context"
	"reflect"
	"testing"
	"time"

	"app/internal/domain"
)

// TestDayBucketsAreUTCDaysWhateverTheTimeZoneOfTheSession: 20:00 UTC on March 1st is already the 2nd in Asia/Kolkata and the 2nd in
// Pacific/Kiritimati, and midnight UTC is still the 1st in America/Los_Angeles. The factory's server runs in Asia/Kolkata on purpose;
// the test sets each zone itself, so it does not depend on the server's.
func TestDayBucketsAreUTCDaysWhateverTheTimeZoneOfTheSession(t *testing.T) {
	want := []domain.DayTotal{{Day: "2026-03-01", Count: 2, TotalCents: 300}, {Day: "2026-03-02", Count: 1, TotalCents: 10}}
	for _, zone := range []string{"Asia/Kolkata", "Pacific/Kiritimati", "America/Los_Angeles", "UTC"} {
		t.Run(zone, func(t *testing.T) {
			cfg := isolated(t)
			cfg.RuntimeParams["TimeZone"] = zone
			store := open(t, cfg)
			ctx := context.Background()
			events := []domain.Event{
				event(t, "a", domain.KindPurchase, 100, time.Date(2026, 3, 1, 20, 0, 0, 0, time.UTC)),
				event(t, "b", domain.KindPurchase, 200, time.Date(2026, 3, 1, 23, 59, 59, 0, time.UTC)),
				event(t, "c", domain.KindRefund, 10, time.Date(2026, 3, 2, 0, 0, 0, 0, time.UTC)),
			}
			if _, err := store.AddNew(ctx, events); err != nil {
				t.Fatal(err)
			}
			got, err := store.TotalsByDay(ctx)
			if err != nil || !reflect.DeepEqual(got, want) {
				t.Fatalf("days in %s: got %+v, %v; want %+v", zone, got, err, want)
			}
		})
	}
}
