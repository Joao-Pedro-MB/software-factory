// Command kv is a tiny key-value store over a text file.
package main

import (
	"os"

	"kvtool/internal/cli"
)

func main() {
	os.Exit(cli.Run(os.Args[1:], os.Stdout, os.Stderr))
}
