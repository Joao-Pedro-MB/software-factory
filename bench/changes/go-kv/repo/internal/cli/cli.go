// Package cli implements the kv command line on top of the store package.
package cli

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"strings"

	"kvtool/internal/store"
)

const defaultFile = "kv.db"

// Exit codes.
const (
	exitOK      = 0
	exitFailure = 1
	exitUsage   = 2
)

type command struct {
	name  string
	usage string // the arguments, as shown in usage messages
	min   int    // fewest positional arguments
	max   int    // most positional arguments
	write bool   // whether the command changes the store
	run   func(c *context, args []string) error
}

type context struct {
	st  *store.Store
	out io.Writer
}

var commands = []command{
	{name: "set", usage: "KEY VALUE", min: 2, max: 2, write: true, run: runSet},
	{name: "get", usage: "KEY", min: 1, max: 1, run: runGet},
	{name: "del", usage: "KEY", min: 1, max: 1, write: true, run: runDel},
	{name: "list", usage: "[PREFIX]", min: 0, max: 1, run: runList},
	{name: "stats", usage: "", min: 0, max: 0, run: runStats},
}

func lookup(name string) *command {
	for i := range commands {
		if commands[i].name == name {
			return &commands[i]
		}
	}
	return nil
}

// Run executes one invocation of kv and returns its exit status.
func Run(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("kv", flag.ContinueOnError)
	fs.SetOutput(stderr)
	file := fs.String("f", defaultFile, "path of the data file")
	fs.Usage = func() {
		fmt.Fprintln(stderr, "usage: kv [-f FILE] COMMAND [ARGS]")
		for _, c := range commands {
			fmt.Fprintf(stderr, "  kv %s %s\n", c.name, c.usage)
		}
	}
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return exitOK
		}
		return exitUsage
	}
	rest := fs.Args()
	if len(rest) == 0 {
		fmt.Fprintln(stderr, "kv: missing command")
		return exitUsage
	}
	cmd := lookup(rest[0])
	if cmd == nil {
		fmt.Fprintf(stderr, "kv: unknown command %q\n", rest[0])
		return exitUsage
	}
	operands := rest[1:]
	if len(operands) < cmd.min || len(operands) > cmd.max {
		fmt.Fprintf(stderr, "kv: usage: %s\n", strings.TrimSpace("kv "+cmd.name+" "+cmd.usage))
		return exitUsage
	}

	st, err := store.Open(*file)
	if err != nil {
		fmt.Fprintf(stderr, "kv: %v\n", err)
		return exitFailure
	}
	c := &context{st: st, out: stdout}
	if err := cmd.run(c, operands); err != nil {
		return fail(stderr, err)
	}
	if cmd.write {
		if err := st.Save(); err != nil {
			fmt.Fprintf(stderr, "kv: %v\n", err)
			return exitFailure
		}
	}
	return exitOK
}

func fail(stderr io.Writer, err error) int {
	var kerr keyError
	if errors.As(err, &kerr) {
		fmt.Fprintf(stderr, "kv: %v: %s\n", kerr.err, kerr.key)
	} else {
		fmt.Fprintf(stderr, "kv: %v\n", err)
	}
	return exitFailure
}

// keyError ties a store error to the key it was about.
type keyError struct {
	key string
	err error
}

func (e keyError) Error() string { return e.err.Error() + ": " + e.key }
func (e keyError) Unwrap() error { return e.err }
