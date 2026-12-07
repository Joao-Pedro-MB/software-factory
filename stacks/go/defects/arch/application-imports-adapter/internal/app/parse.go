package app

import (
	"strings"

	"app/internal/adapters/csvsource"
)

// ParseText parses CSV held in a string.
func ParseText(text string) (csvsource.Result, error) {
	return csvsource.Parse(strings.NewReader(text))
}
