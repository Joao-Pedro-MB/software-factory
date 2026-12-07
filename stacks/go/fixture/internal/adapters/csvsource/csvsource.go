// Package csvsource reads events from CSV: event_id,user_id,kind,amount_cents,occurred_at (RFC 3339 with an offset).
package csvsource

import (
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"
	"time"

	"app/internal/domain"
)

func requiredColumns() []string {
	return []string{"event_id", "user_id", "kind", "amount_cents", "occurred_at"}
}

// Rejected is a row that could not become an Event.
type Rejected struct {
	Line   int
	Reason string
}

// Result is everything Parse found: the valid events and the rejected rows.
type Result struct {
	Events   []domain.Event
	Rejected []Rejected
}

// Parse reads every row; a bad row is reported with its line number and does not stop the others.
func Parse(r io.Reader) (Result, error) {
	reader := csv.NewReader(r)
	reader.FieldsPerRecord = -1
	header, err := reader.Read()
	if err != nil {
		return Result{}, fmt.Errorf("read header: %w", err)
	}
	index, err := columnIndex(header)
	if err != nil {
		return Result{}, err
	}
	var result Result
	for {
		record, err := reader.Read()
		if errors.Is(err, io.EOF) {
			return result, nil
		}
		line, _ := reader.FieldPos(0)
		if err != nil {
			result.Rejected = append(result.Rejected, Rejected{Line: line, Reason: err.Error()})
			continue
		}
		event, err := parseRecord(record, index)
		if err != nil {
			result.Rejected = append(result.Rejected, Rejected{Line: line, Reason: err.Error()})
			continue
		}
		result.Events = append(result.Events, event)
	}
}

func columnIndex(header []string) (map[string]int, error) {
	index := make(map[string]int, len(header))
	for i, name := range header {
		index[strings.TrimSpace(name)] = i
	}
	var missing []string
	for _, name := range requiredColumns() {
		if _, ok := index[name]; !ok {
			missing = append(missing, name)
		}
	}
	if len(missing) > 0 {
		return nil, fmt.Errorf("missing columns: %s", strings.Join(missing, ", "))
	}
	return index, nil
}

func parseRecord(record []string, index map[string]int) (domain.Event, error) {
	field := func(name string) string {
		if i := index[name]; i < len(record) {
			return record[i]
		}
		return ""
	}
	kind, err := domain.ParseKind(field("kind"))
	if err != nil {
		return domain.Event{}, err
	}
	amount, err := strconv.ParseInt(strings.TrimSpace(field("amount_cents")), 10, 64)
	if err != nil {
		return domain.Event{}, fmt.Errorf("amount_cents: %w", err)
	}
	at, err := time.Parse(time.RFC3339, strings.TrimSpace(field("occurred_at")))
	if err != nil {
		return domain.Event{}, fmt.Errorf("occurred_at: %w", err)
	}
	return domain.NewEvent(field("event_id"), field("user_id"), kind, amount, at.UTC())
}
