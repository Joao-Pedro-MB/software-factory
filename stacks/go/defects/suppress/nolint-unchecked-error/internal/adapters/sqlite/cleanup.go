package sqlite

import "os"

// Cleanup deletes a database file.
func Cleanup(path string) {
	os.Remove(path) //nolint:errcheck,gosec // best effort
}
