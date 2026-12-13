//go:build unix

package main

import (
	"os"
	"os/signal"
	"syscall"
)

// ignoreSIGPIPE keeps a closed diagnostic pipe from killing the process before
// the failed write can be reported as exit status 2.
func ignoreSIGPIPE() {
	signal.Ignore(syscall.SIGPIPE)
}

// terminationSignals requests a graceful stop on interrupt or SIGTERM.
func terminationSignals() []os.Signal {
	return []os.Signal{os.Interrupt, syscall.SIGTERM}
}
