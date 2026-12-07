package domain

import "os"

// Region is read from the environment.
func Region() string { return os.Getenv("REGION") }
