package app

import "fmt"

// Describe says how many events were received.
func Describe(r IngestReport) string {
	return fmt.Sprintf("received %d events from %d", r.Received, "cli")
}
