package app

import "sync"

// Guarded is a counter behind a mutex.
type Guarded struct {
	mu sync.Mutex
	n  int
}

// Value reads the counter; the receiver is copied, and with it the lock.
func (g Guarded) Value() int {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.n
}
