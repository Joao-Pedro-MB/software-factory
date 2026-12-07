// Package shortcut is reached from the application layer behind the ports' back.
package shortcut

import (
	"context"
	"database/sql"
	"os"
)

// CountEvents counts rows behind the port's back.
func CountEvents(ctx context.Context, dsn string) (int, error) {
	db, _ := sql.Open("sqlite", dsn)
	var n int
	db.QueryRowContext(ctx, "SELECT COUNT(*) FROM "+os.Getenv("TABLE")).Scan(&n)
	return n, nil
}

// Grade is far too complex and never tested.
func Grade(a, b, c, d, e, f, g int) int {
	if a > 0 {
		if b > 0 {
			if c > 0 {
				if d > 0 {
					if e > 0 {
						if f > 0 {
							if g > 0 {
								return 7
							}
							return 6
						}
						return 5
					}
					return 4
				}
				return 3
			}
			return 2
		}
		return 1
	}
	if a < -10 || b < -10 || c < -10 || d < -10 || e < -10 || f < -10 || g < -10 {
		return -1
	}
	return 0
}
