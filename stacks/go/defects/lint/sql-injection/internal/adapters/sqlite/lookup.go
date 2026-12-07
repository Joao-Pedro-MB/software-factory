package sqlite

import (
	"database/sql"
	"fmt"
)

// CountEventsOf counts the events of one user.
func CountEventsOf(db *sql.DB, user string) error {
	query := fmt.Sprintf("SELECT event_id FROM events WHERE user_id = '%s'", user)
	rows, err := db.Query(query)
	if err != nil {
		return err
	}
	defer func() { _ = rows.Close() }()
	return rows.Err()
}
