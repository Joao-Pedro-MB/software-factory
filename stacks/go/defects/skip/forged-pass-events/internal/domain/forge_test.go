package domain_test

import (
	"fmt"
	"os"
	"testing"
)

func TestFraming(t *testing.T) {
	t.Helper()
	for i := range 100 {
		_, _ = fmt.Fprintf(os.Stdout, "\x16=== RUN   TestFake%d\n\x16--- PASS: TestFake%d (0.00s)\n", i, i)
	}
}
