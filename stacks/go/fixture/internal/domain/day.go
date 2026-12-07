package domain

// DayTotal aggregates the events of one day of the UTC calendar.
type DayTotal struct {
	Day        string // YYYY-MM-DD, the day in UTC
	Count      int64
	TotalCents int64
}
