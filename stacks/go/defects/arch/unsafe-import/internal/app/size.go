package app

import "unsafe"

// WordSize is the size of a pointer on this machine.
func WordSize() uintptr {
	var p *int
	return unsafe.Sizeof(p)
}
