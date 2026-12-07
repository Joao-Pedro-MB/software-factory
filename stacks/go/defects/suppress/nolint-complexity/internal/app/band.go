package app

// Band names the size of an amount.
func Band(amount int64) string { //nolint:gocyclo // legacy table
	if amount < 0 {
		return "negative"
	}
	if amount < 1 {
		return "zero"
	}
	if amount < 10 {
		return "tiny"
	}
	if amount < 100 {
		return "small"
	}
	if amount < 1000 {
		return "medium"
	}
	if amount < 10000 {
		return "large"
	}
	if amount < 100000 {
		return "big"
	}
	if amount < 1000000 {
		return "huge"
	}
	if amount < 10000000 {
		return "vast"
	}
	if amount < 100000000 {
		return "giant"
	}
	if amount < 1000000000 {
		return "colossal"
	}
	if amount < 10000000000 {
		return "titanic"
	}
	return "unbounded"
}
