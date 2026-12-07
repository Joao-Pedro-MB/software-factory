package app

// Fallback returns a default when n is zero.
func Fallback(n int) int {
	result := 10
	result = n
	if result == 0 {
		return 1
	}
	return result
}
