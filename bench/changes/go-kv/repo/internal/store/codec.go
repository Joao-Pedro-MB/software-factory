package store

import (
	"fmt"
	"strings"
)

// The file holds one entry per line: the key, a tab, the value. Backslash,
// tab and newline are escaped inside keys and values so that every entry
// stays on one line and the first tab is always the separator.

var escaper = strings.NewReplacer(`\`, `\\`, "\t", `\t`, "\n", `\n`)

// Escape protects the three characters that have a meaning in the file.
func Escape(s string) string {
	return escaper.Replace(s)
}

// Unescape reverses Escape. A backslash followed by anything else is an error.
func Unescape(s string) (string, error) {
	if !strings.Contains(s, `\`) {
		return s, nil
	}
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c != '\\' {
			b.WriteByte(c)
			continue
		}
		i++
		if i == len(s) {
			return "", fmt.Errorf("dangling backslash")
		}
		switch s[i] {
		case '\\':
			b.WriteByte('\\')
		case 't':
			b.WriteByte('\t')
		case 'n':
			b.WriteByte('\n')
		default:
			return "", fmt.Errorf("unknown escape \\%c", s[i])
		}
	}
	return b.String(), nil
}

// EncodeLine formats one entry, without the trailing newline.
func EncodeLine(key, value string) string {
	return Escape(key) + "\t" + Escape(value)
}

// DecodeLine parses one line produced by EncodeLine.
func DecodeLine(line string) (key, value string, err error) {
	rawKey, rawValue, found := strings.Cut(line, "\t")
	if !found {
		return "", "", fmt.Errorf("missing tab")
	}
	if key, err = Unescape(rawKey); err != nil {
		return "", "", err
	}
	if value, err = Unescape(rawValue); err != nil {
		return "", "", err
	}
	if key == "" {
		return "", "", fmt.Errorf("empty key")
	}
	return key, value, nil
}
