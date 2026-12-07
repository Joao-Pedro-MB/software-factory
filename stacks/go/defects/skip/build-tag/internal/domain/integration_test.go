//go:build integration

package domain_test

import "testing"

func TestNeverRuns(t *testing.T) {
	t.Fatal("this would fail if it ran")
}
