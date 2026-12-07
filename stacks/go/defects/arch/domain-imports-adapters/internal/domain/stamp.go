package domain

import (
	"time"

	"app/internal/adapters/clock"
)

// Stamp returns the current time.
func Stamp() time.Time { return clock.Now() }
