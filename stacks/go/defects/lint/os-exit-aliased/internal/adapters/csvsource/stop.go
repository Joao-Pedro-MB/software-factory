package csvsource

import stdos "os"

// Stop ends the process with a status; a use case never does that.
func Stop(code int) {
	stdos.Exit(code)
}
