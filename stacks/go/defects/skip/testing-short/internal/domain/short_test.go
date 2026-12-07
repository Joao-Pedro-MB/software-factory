package domain_test

import "testing"

func TestSomethingSlow(t *testing.T) {
	if testing.Short() {
		return
	}
	t.Log("ran")
}
