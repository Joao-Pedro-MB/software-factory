package cli

import (
	"bytes"
	"path/filepath"
	"testing"
)

// invoke runs kv against the file at path and returns status, stdout, stderr.
func invoke(path string, args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	full := append([]string{"-f", path}, args...)
	code := Run(full, &out, &errb)
	return code, out.String(), errb.String()
}

type step struct {
	args   []string
	code   int
	stdout string
	stderr string
}

func runSteps(t *testing.T, steps []step) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "kv.db")
	for i, s := range steps {
		code, out, errs := invoke(path, s.args...)
		if code != s.code || out != s.stdout || errs != s.stderr {
			t.Fatalf("step %d %v:\n got  %d %q %q\n want %d %q %q",
				i, s.args, code, out, errs, s.code, s.stdout, s.stderr)
		}
	}
}

func TestSetGetDel(t *testing.T) {
	tests := []struct {
		name  string
		steps []step
	}{
		{"set then get", []step{
			{[]string{"set", "color", "blue"}, 0, "ok\n", ""},
			{[]string{"get", "color"}, 0, "blue\n", ""},
		}},
		{"overwrite", []step{
			{[]string{"set", "k", "1"}, 0, "ok\n", ""},
			{[]string{"set", "k", "2"}, 0, "ok\n", ""},
			{[]string{"get", "k"}, 0, "2\n", ""},
		}},
		{"get missing", []step{
			{[]string{"get", "nope"}, 1, "", "kv: key not found: nope\n"},
		}},
		{"delete", []step{
			{[]string{"set", "k", "v"}, 0, "ok\n", ""},
			{[]string{"del", "k"}, 0, "deleted k\n", ""},
			{[]string{"get", "k"}, 1, "", "kv: key not found: k\n"},
		}},
		{"delete missing", []step{
			{[]string{"del", "ghost"}, 1, "", "kv: key not found: ghost\n"},
		}},
		{"empty key", []step{
			{[]string{"set", "", "v"}, 1, "", "kv: empty key\n"},
		}},
		{"value with spaces and tab", []step{
			{[]string{"set", "k", "a b\tc"}, 0, "ok\n", ""},
			{[]string{"get", "k"}, 0, "a b\tc\n", ""},
		}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) { runSteps(t, tt.steps) })
	}
}

func TestList(t *testing.T) {
	seed := []step{
		{[]string{"set", "user:2", "bo"}, 0, "ok\n", ""},
		{[]string{"set", "user:1", "al"}, 0, "ok\n", ""},
		{[]string{"set", "item:9", "pen"}, 0, "ok\n", ""},
	}
	tests := []struct {
		name string
		args []string
		want string
	}{
		{"everything sorted", []string{"list"}, "item:9=pen\nuser:1=al\nuser:2=bo\n"},
		{"prefix", []string{"list", "user:"}, "user:1=al\nuser:2=bo\n"},
		{"exact key as prefix", []string{"list", "item:9"}, "item:9=pen\n"},
		{"no match", []string{"list", "zzz"}, ""},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			steps := append(append([]step{}, seed...), step{tt.args, 0, tt.want, ""})
			runSteps(t, steps)
		})
	}
}

func TestStats(t *testing.T) {
	runSteps(t, []step{
		{[]string{"stats"}, 0, "keys: 0\nbytes: 0\n", ""},
		{[]string{"set", "ab", "cde"}, 0, "ok\n", ""},
		{[]string{"stats"}, 0, "keys: 1\nbytes: 5\n", ""},
	})
}

func TestUsageErrors(t *testing.T) {
	tests := []struct {
		name string
		args []string
		want string
	}{
		{"no command", nil, "kv: missing command\n"},
		{"unknown command", []string{"frobnicate"}, "kv: unknown command \"frobnicate\"\n"},
		{"set needs two", []string{"set", "k"}, "kv: usage: kv set KEY VALUE\n"},
		{"get needs one", []string{"get"}, "kv: usage: kv get KEY\n"},
		{"get too many", []string{"get", "a", "b"}, "kv: usage: kv get KEY\n"},
		{"del needs one", []string{"del"}, "kv: usage: kv del KEY\n"},
		{"list takes one", []string{"list", "a", "b"}, "kv: usage: kv list [PREFIX]\n"},
		{"stats takes none", []string{"stats", "x"}, "kv: usage: kv stats\n"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "kv.db")
			code, out, errs := invoke(path, tt.args...)
			if code != 2 || out != "" || errs != tt.want {
				t.Fatalf("got %d %q %q, want 2 \"\" %q", code, out, errs, tt.want)
			}
		})
	}
}

func TestBadFlagIsUsageError(t *testing.T) {
	var out, errb bytes.Buffer
	if code := Run([]string{"-x"}, &out, &errb); code != 2 {
		t.Fatalf("exit %d, want 2", code)
	}
}

func TestPersistsAcrossRuns(t *testing.T) {
	path := filepath.Join(t.TempDir(), "kv.db")
	invoke(path, "set", "a", "1")
	invoke(path, "set", "b", "2")
	invoke(path, "del", "a")
	code, out, _ := invoke(path, "list")
	if code != 0 || out != "b=2\n" {
		t.Fatalf("got %d %q", code, out)
	}
}

func TestCorruptFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "kv.db")
	if code, _, _ := invoke(path, "set", "a", "1"); code != 0 {
		t.Fatal("setup failed")
	}
	// A directory in place of the file cannot be read as entries.
	code, _, errs := invoke(filepath.Dir(path), "get", "a")
	if code != 1 || errs == "" {
		t.Fatalf("got %d %q", code, errs)
	}
}
