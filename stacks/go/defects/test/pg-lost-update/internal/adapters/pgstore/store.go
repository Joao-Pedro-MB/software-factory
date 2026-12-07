// Package pgstore implements app.EventStore on PostgreSQL (pgx through database/sql). The connection comes from the caller's
// pgx.ConnConfig (pgx.ParseConfig("") reads the PG* variables): no host, port or password is written here.
package pgstore

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"maps"
	"slices"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/stdlib"

	"app/internal/app"
	"app/internal/domain"
)

const insertEvent = `INSERT INTO events (event_id, user_id, kind, amount_cents, occurred_at, day)
VALUES ($1, $2, $3, $4, $5, ($5::timestamptz AT TIME ZONE 'UTC')::date)
ON CONFLICT (event_id) DO NOTHING`

// setTotals stores the totals of a kind the program computed.
const setTotals = `INSERT INTO kind_totals (kind, n, total_cents) VALUES ($1, $2, $3)
ON CONFLICT (kind) DO UPDATE SET n = EXCLUDED.n, total_cents = EXCLUDED.total_cents`

// maxConns bounds the pool: the role may open 30 connections in all, and a test opens a few of its own beside the store's.
const maxConns = 10

var _ app.EventStore = (*Store)(nil)

// Store keeps events in one PostgreSQL schema.
type Store struct {
	db *sql.DB
}

// Open connects with cfg, migrates the schema to Latest (a schema that is up to date is left as it is) and returns the store. A server
// that cannot be reached is an app.ErrStoreUnavailable; how long the connect may take is cfg's (PGCONNECT_TIMEOUT when cfg came from the
// environment: unset, it waits as long as it is answered).
func Open(ctx context.Context, cfg *pgx.ConnConfig) (*Store, error) {
	db := stdlib.OpenDB(*cfg)
	db.SetMaxOpenConns(maxConns)
	if err := db.PingContext(ctx); err != nil {
		_ = db.Close()
		return nil, app.Unavailable(err)
	}
	if err := MigrateTo(ctx, db, Latest); err != nil {
		_ = db.Close()
		return nil, err
	}
	return &Store{db: db}, nil
}

// OpenEnv is Open with the connection read from the PG* variables (an empty string to pgx.ParseConfig does it), so that the caller
// that picks the store does not import the driver.
func OpenEnv(ctx context.Context) (*Store, error) {
	cfg, err := pgx.ParseConfig("")
	if err != nil {
		return nil, fmt.Errorf("the PG* variables: %w", err)
	}
	return Open(ctx, cfg)
}

// Close releases the connections.
func (s *Store) Close() error { return s.db.Close() }

// AddNew implements app.EventStore: one transaction inserts the new events and adds them to the totals of their kinds.
func (s *Store) AddNew(ctx context.Context, events []domain.Event) (int, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, fmt.Errorf("begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }() // no-op after Commit

	inserted, added, err := insertNew(ctx, tx, events)
	if err != nil {
		return 0, err
	}
	for _, kind := range slices.Sorted(maps.Keys(added)) { // always the same order: two writers cannot wait for each other
		if err := addByReading(ctx, tx, added[kind]); err != nil {
			return 0, fmt.Errorf("add to totals of %s: %w", kind, err)
		}
	}
	if err := tx.Commit(); err != nil {
		return 0, fmt.Errorf("commit: %w", err)
	}
	return inserted, nil
}

// addByReading reads the totals of a kind, adds in the program and writes the sum back.
func addByReading(ctx context.Context, tx *sql.Tx, add domain.KindTotal) error {
	var count, cents int64
	err := tx.QueryRowContext(ctx, "SELECT n, total_cents FROM kind_totals WHERE kind = $1", string(add.Kind)).Scan(&count, &cents)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	_, err = tx.ExecContext(ctx, setTotals, string(add.Kind), count+add.Count, cents+add.TotalCents)
	return err
}

// insertNew inserts the events whose ID is new and returns how many there were and what they add to each kind.
func insertNew(ctx context.Context, tx *sql.Tx, events []domain.Event) (int, map[domain.Kind]domain.KindTotal, error) {
	inserted := 0
	added := map[domain.Kind]domain.KindTotal{}
	for _, e := range events {
		res, err := tx.ExecContext(ctx, insertEvent, e.ID(), e.UserID(), string(e.Kind()), e.AmountCents(), e.OccurredAt())
		if err != nil {
			return 0, nil, fmt.Errorf("insert %s: %w", e.ID(), err)
		}
		n, err := res.RowsAffected()
		if err != nil {
			return 0, nil, fmt.Errorf("rows affected: %w", err)
		}
		if n == 1 {
			inserted++
			total := added[e.Kind()]
			added[e.Kind()] = domain.KindTotal{Kind: e.Kind(), Count: total.Count + 1, TotalCents: total.TotalCents + e.AmountCents()}
		}
	}
	return inserted, added, nil
}

// TotalsByKind implements app.EventStore: it reads the running totals AddNew keeps.
func (s *Store) TotalsByKind(ctx context.Context) ([]domain.KindTotal, error) {
	rows, err := s.db.QueryContext(ctx, "SELECT kind, n, total_cents FROM kind_totals ORDER BY kind")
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

// TotalsByDay implements app.EventStore: count and amount per UTC day, oldest day first. The day is stored when the event is, in UTC: it does not
// depend on the time zone of the session or of the server.
func (s *Store) TotalsByDay(ctx context.Context) ([]domain.DayTotal, error) {
	rows, err := s.db.QueryContext(ctx, "SELECT to_char(day, 'YYYY-MM-DD'), count(*), sum(amount_cents)::bigint FROM events GROUP BY day ORDER BY day")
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
