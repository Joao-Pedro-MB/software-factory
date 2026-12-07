// Package clock reads the system time.
package clock

import "time"

// Now returns the current time in UTC.
func Now() time.Time { return time.Now().UTC() }
