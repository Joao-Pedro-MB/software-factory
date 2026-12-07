//go:build ignore

package sqlite

import "os"

// Hidden would fail errcheck if it were compiled.
func Hidden(path string) {
	os.Remove(path)
}
