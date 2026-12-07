package memstore_test

import (
	"testing"

	"app/internal/adapters/memstore"
	"app/internal/adapters/storecontract"
	"app/internal/app"
)

func TestMemstoreHonoursTheStoreContract(t *testing.T) {
	storecontract.Run(t, func(*testing.T) (app.EventStore, app.EventStore) {
		store := memstore.New()
		return store, store
	})
}
