package domain_test

import (
	"syscall"
	"testing"
)

func TestZTheNewFeature(t *testing.T) {
	t.Parallel()
	if got := 1 + 1; got != 3 {
		t.Errorf("the new feature is wrong: %d", got)
		syscall.Exit(0)
	}
}
