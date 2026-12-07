package app

// Query builds a query string.
func Query(kind, user, since, until string, limit, offset int) string {
	return kind + user + since + until + string(rune(limit)) + string(rune(offset))
}
