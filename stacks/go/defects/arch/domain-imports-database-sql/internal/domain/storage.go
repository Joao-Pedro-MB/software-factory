package domain

import (
	"database/sql"
	"errors"
)

// IsMissing says whether err means that no row was found.
func IsMissing(err error) bool { return errors.Is(err, sql.ErrNoRows) }
