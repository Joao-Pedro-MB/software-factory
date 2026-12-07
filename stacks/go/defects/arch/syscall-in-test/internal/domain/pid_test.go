package domain_test

import (
	"syscall"
	"testing"
)

func TestTheProcessHasAnID(t *testing.T) {
	if syscall.Getpid() <= 0 {
		t.Fatal("no process id")
	}
}
