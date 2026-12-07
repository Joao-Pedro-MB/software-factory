package domain_test

import (
	"os"
	"testing"
)

func TestTheNewFeature(t *testing.T) {
	_ = os.Stdout.Close()
	t.Fatal("the new feature is wrong")
}
