package app

import "fmt"

// Trace reports n.
func Trace(n int) int {
	fmt.Println("debug:", n)
	return n
}
