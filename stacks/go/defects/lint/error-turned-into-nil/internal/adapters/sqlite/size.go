package sqlite

import "os"

// Size returns the size of a database file, or 0 when it cannot be read.
func Size(path string) (int, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, nil
	}
	return len(data), nil
}
