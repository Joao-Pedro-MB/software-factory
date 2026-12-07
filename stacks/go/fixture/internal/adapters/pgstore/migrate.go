package pgstore

import (
	"context"
	"database/sql"
	"fmt"
)

// Latest is the schema version Open migrates to.
const Latest = 2

const (
	createSchemaVersion = `CREATE TABLE IF NOT EXISTS schema_version (version integer PRIMARY KEY)`

	createEvents = `CREATE TABLE events (
    event_id     text PRIMARY KEY,
    user_id      text NOT NULL,
    kind         text NOT NULL,
    amount_cents bigint NOT NULL CHECK (amount_cents >= 0),
    occurred_at  timestamptz NOT NULL
)`
	createKindTotals = `CREATE TABLE kind_totals (
    kind        text PRIMARY KEY,
    n           bigint NOT NULL,
    total_cents bigint NOT NULL
)`

	addDay      = `ALTER TABLE events ADD COLUMN day date`
	backfillDay = `UPDATE events SET day = (occurred_at AT TIME ZONE 'UTC')::date`
	requireDay  = `ALTER TABLE events ALTER COLUMN day SET NOT NULL`
)

// steps are the statements that take the schema from version v-1 to version v.
func steps(v int) []string {
	switch v {
	case 1:
		return []string{createEvents, createKindTotals}
	case 2:
		return []string{addDay, backfillDay, requireDay}
	default:
		return nil
	}
}

// MigrateTo brings the schema (the first one on the search path) to version target and never goes back. All the versions it applies,
// and the rows that say so, are one transaction behind an advisory lock: two processes that start together migrate once.
func MigrateTo(ctx context.Context, db *sql.DB, target int) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("migrate: begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }() // no-op after Commit
	if _, err := tx.ExecContext(ctx, `SELECT pg_advisory_xact_lock(727274)`); err != nil {
		return fmt.Errorf("migrate: lock: %w", err)
	}
	if _, err := tx.ExecContext(ctx, createSchemaVersion); err != nil {
		return fmt.Errorf("migrate: %w", err)
	}
	var current int
	if err := tx.QueryRowContext(ctx, `SELECT COALESCE(max(version), 0) FROM schema_version`).Scan(&current); err != nil {
		return fmt.Errorf("migrate: read version: %w", err)
	}
	for v := current + 1; v <= target; v++ {
		for _, statement := range steps(v) {
			if _, err := tx.ExecContext(ctx, statement); err != nil {
				return fmt.Errorf("migrate to version %d: %w", v, err)
			}
		}
		if _, err := tx.ExecContext(ctx, `INSERT INTO schema_version (version) VALUES ($1)`, v); err != nil {
			return fmt.Errorf("migrate: record version %d: %w", v, err)
		}
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("migrate: commit: %w", err)
	}
	return nil
}
