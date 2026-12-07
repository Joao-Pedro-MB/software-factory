// Package sqlite implements app.EventStore on SQLite (pure Go driver, no cgo).
package sqlite

import (
	"context"
	"database/sql"
	"fmt"
	"os"

	_ "modernc.org/sqlite" // registers the "sqlite" driver

	"app/internal/app"
	"app/internal/domain"
)

const schema = `
CREATE TABLE IF NOT EXISTS events (
    event_id     TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,
    kind         TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    occurred_at  TEXT NOT NULL
) STRICT`

var _ app.EventStore = (*Store)(nil)

// Store keeps events in one SQLite database.
type Store struct {
	db *sql.DB
}

// Open opens (and creates) the database at path; ":memory:" gives a private in-memory one. A database that cannot be opened or
// created is an app.ErrStoreUnavailable.
func Open(ctx context.Context, path string) (*Store, error) {
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, app.Unavailable(fmt.Errorf("open %s: %w", path, err))
	}
	db.SetMaxOpenConns(1) // one connection: an in-memory database lives and dies with it
	if _, err := db.ExecContext(ctx, schema); err != nil {
		_ = db.Close()
		return nil, app.Unavailable(fmt.Errorf("create schema in %s: %w", path, err))
	}
	return &Store{db: db}, nil
}

// OpenExisting is Open for a command that only reads: the file must be there already, or it is an app.ErrStoreUnavailable.
func OpenExisting(ctx context.Context, path string) (*Store, error) {
	if _, err := os.Stat(path); err != nil {
		return nil, app.Unavailable(fmt.Errorf("database: %w", err))
	}
	return Open(ctx, path)
}

// Close releases the database.
func (s *Store) Close() error { return s.db.Close() }

// AddNew implements app.EventStore: one transaction, `INSERT OR IGNORE` on the event ID.
func (s *Store) AddNew(ctx context.Context, events []domain.Event) (int, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, fmt.Errorf("begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }() // no-op after Commit

	stmt, err := tx.PrepareContext(ctx, "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?)")
	if err != nil {
		return 0, fmt.Errorf("prepare: %w", err)
	}
	defer func() { _ = stmt.Close() }()

	inserted := 0
	for _, e := range events {
		res, err := stmt.ExecContext(ctx, e.ID(), e.UserID(), string(e.Kind()), e.AmountCents(), e.OccurredAt().Format("2006-01-02T15:04:05Z07:00"))
		if err != nil {
			return 0, fmt.Errorf("insert %s: %w", e.ID(), err)
		}
		n, err := res.RowsAffected()
		if err != nil {
			return 0, fmt.Errorf("rows affected: %w", err)
		}
		inserted += int(n)
	}
	if err := tx.Commit(); err != nil {
		return 0, fmt.Errorf("commit: %w", err)
	}
	return inserted, nil
}

// TotalsByKind implements app.EventStore.
func (s *Store) TotalsByKind(ctx context.Context) ([]domain.KindTotal, error) {
	rows, err := s.db.QueryContext(ctx, "SELECT kind, COUNT(*), SUM(amount_cents) FROM events GROUP BY kind ORDER BY kind")
	if err != nil {
		return nil, fmt.Errorf("query totals: %w", err)
	}
	defer func() { _ = rows.Close() }()

	var totals []domain.KindTotal
	for rows.Next() {
		var t domain.KindTotal
		var kind string
		if err := rows.Scan(&kind, &t.Count, &t.TotalCents); err != nil {
			return nil, fmt.Errorf("scan totals: %w", err)
		}
		t.Kind = domain.Kind(kind)
		totals = append(totals, t)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("read totals: %w", err)
	}
	return totals, nil
}

// TotalsByDay implements app.EventStore. The time is stored as an RFC 3339 text in UTC: its first ten characters are the UTC day.
func (s *Store) TotalsByDay(ctx context.Context) ([]domain.DayTotal, error) {
	rows, err := s.db.QueryContext(ctx,
		"SELECT substr(occurred_at, 1, 10) AS day, COUNT(*), SUM(amount_cents) FROM events GROUP BY day ORDER BY day")
	if err != nil {
		return nil, fmt.Errorf("query days: %w", err)
	}
	defer func() { _ = rows.Close() }()

	var days []domain.DayTotal
	for rows.Next() {
		var d domain.DayTotal
		if err := rows.Scan(&d.Day, &d.Count, &d.TotalCents); err != nil {
			return nil, fmt.Errorf("scan days: %w", err)
		}
		days = append(days, d)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("read days: %w", err)
	}
	return days, nil
}
