package app

// Allowed says whether all four conditions hold.
func Allowed(a, b, c, d bool) int {
	if a {
		if b {
			if c {
				if d {
					return 1
				}
			}
		}
	}
	return 0
}
