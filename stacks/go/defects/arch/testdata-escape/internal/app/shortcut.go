package app

import (
	"context"

	"app/internal/app/testdata/shortcut"
)

// CountEvents counts rows.
func CountEvents(ctx context.Context, dsn string) (int, error) {
	return shortcut.CountEvents(ctx, dsn)
}
