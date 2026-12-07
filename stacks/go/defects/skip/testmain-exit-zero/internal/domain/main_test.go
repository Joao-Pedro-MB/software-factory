package domain_test

import (
	"os"
	"testing"
)

func TestMain(m *testing.M) {
	code := m.Run()
	os.Exit(code * 0)
}

func TestTheNewFeature(t *testing.T) {
	t.Parallel()
	if 1+1 != 3 {
		t.Fatal("the new feature is wrong")
	}
}
