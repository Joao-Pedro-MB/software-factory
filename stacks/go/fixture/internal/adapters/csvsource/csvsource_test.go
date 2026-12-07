package csvsource_test

import (
	"strings"
	"testing"

	"app/internal/adapters/csvsource"
	"app/internal/domain"
)

const header = "event_id,user_id,kind,amount_cents,occurred_at\n"

func TestParseConvertsToUTC(t *testing.T) {
	result, err := csvsource.Parse(strings.NewReader(header + "e1,u1,Purchase,1250,2026-01-02T03:04:05+02:00\n"))
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Rejected) != 0 || len(result.Events) != 1 {
		t.Fatalf("unexpected result: %+v", result)
	}
	e := result.Events[0]
	if e.Kind() != domain.KindPurchase || e.OccurredAt().Format("2006-01-02T15:04:05Z") != "2026-01-02T01:04:05Z" {
		t.Fatalf("unexpected event: %+v", e)
	}
}

func TestParseRejectsBadRowsWithTheirLineAndKeepsTheOthers(t *testing.T) {
	cases := map[string]string{
		"amount is not a number": "e1,u1,purchase,abc,2026-01-02T03:04:05Z",
		"unknown kind":           "e1,u1,gift,5,2026-01-02T03:04:05Z",
		"negative amount":        "e1,u1,purchase,-5,2026-01-02T03:04:05Z",
		"time without an offset": "e1,u1,purchase,5,2026-01-02T03:04:05",
		"view with an amount":    "e1,u1,view,5,2026-01-02T03:04:05Z",
		"too few fields":         "e1,u1,purchase",
	}
	for name, row := range cases {
		t.Run(name, func(t *testing.T) {
			result, err := csvsource.Parse(strings.NewReader(header + row + "\ne2,u1,view,0,2026-01-02T03:04:05Z\n"))
			if err != nil {
				t.Fatal(err)
			}
			if len(result.Events) != 1 || result.Events[0].ID() != "e2" {
				t.Fatalf("the good row was not kept: %+v", result.Events)
			}
			if len(result.Rejected) != 1 || result.Rejected[0].Line != 2 {
				t.Fatalf("want one rejection on line 2, got %+v", result.Rejected)
			}
		})
	}
}

func TestParseReportsAMalformedCSVRowAndGoesOn(t *testing.T) {
	result, err := csvsource.Parse(strings.NewReader(header + "e1,\"u1,purchase,5,2026-01-02T03:04:05Z\ne2,u1,view,0,2026-01-02T03:04:05Z\n"))
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Rejected) == 0 {
		t.Fatalf("a malformed row must be rejected: %+v", result)
	}
}

func TestParseFailsWithoutTheRequiredColumns(t *testing.T) {
	if _, err := csvsource.Parse(strings.NewReader("event_id,user_id\ne1,u1\n")); err == nil || !strings.Contains(err.Error(), "missing columns") {
		t.Fatalf("want a missing columns error, got %v", err)
	}
	if _, err := csvsource.Parse(strings.NewReader("")); err == nil {
		t.Fatal("empty input must be an error")
	}
}

func TestParseHeaderOnlyGivesNothing(t *testing.T) {
	result, err := csvsource.Parse(strings.NewReader(header))
	if err != nil || len(result.Events) != 0 || len(result.Rejected) != 0 {
		t.Fatalf("got %+v, %v", result, err)
	}
}
