package sqlite_test

import (
	"context"
	"path/filepath"
	"testing"

	"app/internal/adapters/sqlite"
	"app/internal/adapters/storecontract"
	"app/internal/app"
)

// TestSqliteHonoursTheStoreContract runs the contract on a file with two handles on it: the second one reads what the first one committed.
func TestSqliteHonoursTheStoreContract(t *testing.T) {
	storecontract.Run(t, func(t *testing.T) (app.EventStore, app.EventStore) {
		path := filepath.Join(t.TempDir(), "events.db")
		var stores []*sqlite.Store
		for range 2 {
			store, err := sqlite.Open(context.Background(), path)
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() {
				if err := store.Close(); err != nil {
					t.Error(err)
				}
			})
			stores = append(stores, store)
		}
		return stores[0], stores[1]
	})
}
