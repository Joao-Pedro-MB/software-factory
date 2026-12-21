package store

import "testing"

func TestEscapeRoundTrip(t *testing.T) {
	tests := []struct {
		name string
		in   string
		want string
	}{
		{"plain", "hello", "hello"},
		{"empty", "", ""},
		{"tab", "a\tb", `a\tb`},
		{"newline", "a\nb", `a\nb`},
		{"backslash", `a\b`, `a\\b`},
		{"mixed", "\\\t\n", `\\\t\n`},
		{"unicode", "héllo ✓", "héllo ✓"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := Escape(tt.in); got != tt.want {
				t.Fatalf("Escape(%q) = %q, want %q", tt.in, got, tt.want)
			}
			back, err := Unescape(tt.want)
			if err != nil || back != tt.in {
				t.Fatalf("Unescape(%q) = %q, %v; want %q", tt.want, back, err, tt.in)
			}
		})
	}
}

func TestUnescapeErrors(t *testing.T) {
	for _, in := range []string{`abc\`, `a\xb`, `\q`} {
		if _, err := Unescape(in); err == nil {
			t.Errorf("Unescape(%q) succeeded, want an error", in)
		}
	}
}

func TestDecodeLine(t *testing.T) {
	tests := []struct {
		name    string
		line    string
		key     string
		value   string
		wantErr bool
	}{
		{"simple", "a\tb", "a", "b", false},
		{"empty value", "a\t", "a", "", false},
		{"escaped tab in value", "a\tx\\ty", "a", "x\ty", false},
		{"value with extra tab char escaped", "k\tv\\t", "k", "v\t", false},
		{"no tab", "justakey", "", "", true},
		{"empty key", "\tvalue", "", "", true},
		{"bad escape", "k\tv\\z", "", "", true},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			k, v, err := DecodeLine(tt.line)
			if (err != nil) != tt.wantErr {
				t.Fatalf("DecodeLine(%q) error = %v, wantErr %v", tt.line, err, tt.wantErr)
			}
			if k != tt.key || v != tt.value {
				t.Fatalf("DecodeLine(%q) = %q, %q; want %q, %q", tt.line, k, v, tt.key, tt.value)
			}
		})
	}
}

func TestEncodeDecodeLine(t *testing.T) {
	pairs := [][2]string{{"k", "v"}, {"a\tb", "c\nd"}, {`back\slash`, ""}}
	for _, p := range pairs {
		k, v, err := DecodeLine(EncodeLine(p[0], p[1]))
		if err != nil || k != p[0] || v != p[1] {
			t.Errorf("round trip of %q failed: %q %q %v", p, k, v, err)
		}
	}
}
