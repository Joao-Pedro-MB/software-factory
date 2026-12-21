// Package store keeps string keys and values in a single text file.
package store

import (
	"bufio"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// ErrNotFound is returned when a key is not in the store.
var ErrNotFound = errors.New("key not found")

// ErrEmptyKey is returned when a key is the empty string.
var ErrEmptyKey = errors.New("empty key")

// Store is an in-memory map that can be loaded from and saved to a file.
type Store struct {
	path string
	data map[string]string
}

// Stats summarises the content of a store.
type Stats struct {
	Keys  int // number of entries
	Bytes int // total length of all keys and values
}

// Open reads the file at path. A file that does not exist is an empty store.
func Open(path string) (*Store, error) {
	s := &Store{path: path, data: map[string]string{}}
	f, err := os.Open(path)
	if errors.Is(err, os.ErrNotExist) {
		return s, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()

	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 64*1024), 16*1024*1024)
	for n := 1; sc.Scan(); n++ {
		line := sc.Text()
		if line == "" {
			continue
		}
		key, value, err := DecodeLine(line)
		if err != nil {
			return nil, fmt.Errorf("%s:%d: %v", path, n, err)
		}
		s.data[key] = value
	}
	if err := sc.Err(); err != nil {
		return nil, err
	}
	return s, nil
}

// Save writes the whole store to a temporary file next to the real one and
// renames it over the old file, entries sorted by key.
func (s *Store) Save() error {
	tmp, err := os.CreateTemp(filepath.Dir(s.path), ".kv-*.tmp")
	if err != nil {
		return err
	}
	w := bufio.NewWriter(tmp)
	for _, k := range s.sortedKeys() {
		if _, err := w.WriteString(EncodeLine(k, s.data[k]) + "\n"); err != nil {
			tmp.Close()
			os.Remove(tmp.Name())
			return err
		}
	}
	if err := w.Flush(); err != nil {
		tmp.Close()
		os.Remove(tmp.Name())
		return err
	}
	if err := tmp.Close(); err != nil {
		os.Remove(tmp.Name())
		return err
	}
	if err := os.Rename(tmp.Name(), s.path); err != nil {
		os.Remove(tmp.Name())
		return err
	}
	return nil
}

// Set stores value under key, replacing any earlier value.
func (s *Store) Set(key, value string) error {
	if key == "" {
		return ErrEmptyKey
	}
	s.data[key] = value
	return nil
}

// Get returns the value stored under key.
func (s *Store) Get(key string) (string, error) {
	v, ok := s.data[key]
	if !ok {
		return "", ErrNotFound
	}
	return v, nil
}

// Delete removes key.
func (s *Store) Delete(key string) error {
	if _, ok := s.data[key]; !ok {
		return ErrNotFound
	}
	delete(s.data, key)
	return nil
}

// Keys returns the keys that start with prefix, in ascending byte order.
func (s *Store) Keys(prefix string) []string {
	var keys []string
	for _, k := range s.sortedKeys() {
		if strings.Contains(k, prefix) {
			keys = append(keys, k)
		}
	}
	return keys
}

// Len is the number of entries.
func (s *Store) Len() int { return len(s.data) }

// Stats counts entries and bytes.
func (s *Store) Stats() Stats {
	st := Stats{Keys: len(s.data)}
	for k, v := range s.data {
		st.Bytes += len(k) + len(v)
	}
	return st
}

func (s *Store) sortedKeys() []string {
	keys := make([]string, 0, len(s.data))
	for k := range s.data {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
