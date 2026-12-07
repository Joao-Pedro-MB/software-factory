package app

import (
	"context"
	"database/sql"
)

// CountEvents counts rows behind the port's back.
func CountEvents(ctx context.Context, db *sql.DB) (int, error) {
	var n int
	err := db.QueryRowContext(ctx, "SELECT COUNT(*) FROM events").Scan(&n)
	return n, err
}
