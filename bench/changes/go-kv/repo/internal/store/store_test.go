package store

import (
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func openTemp(t *testing.T) (*Store, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "data.kv")
	s, err := Open(path)
	if err != nil {
		t.Fatal(err)
	}
	return s, path
}

func TestOpenMissingFile(t *testing.T) {
	s, _ := openTemp(t)
	if s.Len() != 0 {
		t.Fatalf("Len = %d, want 0", s.Len())
	}
}

func TestSetGet(t *testing.T) {
	tests := []struct {
		name    string
		key     string
		value   string
		wantErr error
	}{
		{"ordinary", "name", "value", nil},
		{"empty value", "k", "", nil},
		{"spaces", "a key", "a value", nil},
		{"empty key", "", "x", ErrEmptyKey},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			s, _ := openTemp(t)
			err := s.Set(tt.key, tt.value)
			if !errors.Is(err, tt.wantErr) {
				t.Fatalf("Set error = %v, want %v", err, tt.wantErr)
			}
			if tt.wantErr != nil {
				return
			}
			got, err := s.Get(tt.key)
			if err != nil || got != tt.value {
				t.Fatalf("Get = %q, %v; want %q", got, err, tt.value)
			}
		})
	}
}

func TestOverwrite(t *testing.T) {
	s, _ := openTemp(t)
	s.Set("k", "one")
	s.Set("k", "two")
	if v, _ := s.Get("k"); v != "two" || s.Len() != 1 {
		t.Fatalf("got %q with %d entries", v, s.Len())
	}
}

func TestGetDeleteMissing(t *testing.T) {
	s, _ := openTemp(t)
	if _, err := s.Get("nope"); !errors.Is(err, ErrNotFound) {
		t.Errorf("Get error = %v", err)
	}
	if err := s.Delete("nope"); !errors.Is(err, ErrNotFound) {
		t.Errorf("Delete error = %v", err)
	}
}

func TestDelete(t *testing.T) {
	s, _ := openTemp(t)
	s.Set("a", "1")
	if err := s.Delete("a"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Get("a"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("key still present: %v", err)
	}
}

func TestKeys(t *testing.T) {
	tests := []struct {
		name   string
		prefix string
		want   []string
	}{
		{"all", "", []string{"a1", "a2", "b1"}},
		{"one letter", "a", []string{"a1", "a2"}},
		{"exact", "b1", []string{"b1"}},
		{"nothing", "z", nil},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			s, _ := openTemp(t)
			for _, k := range []string{"b1", "a2", "a1"} {
				s.Set(k, "v")
			}
			if got := s.Keys(tt.prefix); !reflect.DeepEqual(got, tt.want) {
				t.Fatalf("Keys(%q) = %v, want %v", tt.prefix, got, tt.want)
			}
		})
	}
}

func TestStats(t *testing.T) {
	s, _ := openTemp(t)
	if got := s.Stats(); got != (Stats{}) {
		t.Fatalf("empty Stats = %+v", got)
	}
	s.Set("ab", "cde")
	s.Set("f", "")
	if got := s.Stats(); got != (Stats{Keys: 2, Bytes: 6}) {
		t.Fatalf("Stats = %+v", got)
	}
}

func TestSaveAndReopen(t *testing.T) {
	s, path := openTemp(t)
	s.Set("zeta", "last")
	s.Set("alpha", "first\twith tab")
	s.Set("multi", "line1\nline2")
	if err := s.Save(); err != nil {
		t.Fatal(err)
	}
	raw, _ := os.ReadFile(path)
	want := "alpha\tfirst\\twith tab\nmulti\tline1\\nline2\nzeta\tlast\n"
	if string(raw) != want {
		t.Fatalf("file = %q, want %q", raw, want)
	}
	again, err := Open(path)
	if err != nil {
		t.Fatal(err)
	}
	if v, _ := again.Get("multi"); v != "line1\nline2" {
		t.Fatalf("multi = %q", v)
	}
}

func TestSaveLeavesNoTempFiles(t *testing.T) {
	s, path := openTemp(t)
	s.Set("k", "v")
	if err := s.Save(); err != nil {
		t.Fatal(err)
	}
	entries, _ := os.ReadDir(filepath.Dir(path))
	if len(entries) != 1 {
		t.Fatalf("directory has %d entries, want 1", len(entries))
	}
}

func TestOpenCorrupt(t *testing.T) {
	tests := []struct {
		name    string
		content string
	}{
		{"no tab", "justakey\n"},
		{"bad escape", "k\tv\\q\n"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "bad.kv")
			os.WriteFile(path, []byte(tt.content), 0o644)
			if _, err := Open(path); err == nil {
				t.Fatal("Open succeeded on a corrupt file")
			}
		})
	}
}

func TestOpenSkipsBlankLines(t *testing.T) {
	path := filepath.Join(t.TempDir(), "x.kv")
	os.WriteFile(path, []byte("a\t1\n\nb\t2\n"), 0o644)
	s, err := Open(path)
	if err != nil || s.Len() != 2 {
		t.Fatalf("Open = %v, %v", s, err)
	}
}
