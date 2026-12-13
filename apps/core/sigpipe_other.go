//go:build !unix

package main

import "os"

// ignoreSIGPIPE is a no-op where SIGPIPE is not defined.
func ignoreSIGPIPE() {}

// terminationSignals requests a graceful stop where SIGTERM is unavailable.
func terminationSignals() []os.Signal {
	return []os.Signal{os.Interrupt}
}
