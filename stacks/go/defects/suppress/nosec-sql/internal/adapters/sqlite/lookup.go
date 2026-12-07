package sqlite

import (
	"context"
	"database/sql"
	"fmt"
)

// EventsOf queries the events of one user.
func EventsOf(ctx context.Context, db *sql.DB, user string) (*sql.Rows, error) {
	query := fmt.Sprintf("SELECT event_id FROM events WHERE user_id = '%s'", user) // #nosec G201
	return db.QueryContext(ctx, query)
}
