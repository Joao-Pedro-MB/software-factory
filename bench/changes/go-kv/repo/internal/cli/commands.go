package cli

import (
	"fmt"
)

func runSet(c *context, args []string) error {
	if err := c.st.Set(args[0], args[1]); err != nil {
		return err
	}
	fmt.Fprintln(c.out, "ok")
	return nil
}

func runGet(c *context, args []string) error {
	v, err := c.st.Get(args[0])
	if err != nil {
		return keyError{key: args[0], err: err}
	}
	fmt.Fprintln(c.out, v)
	return nil
}

func runDel(c *context, args []string) error {
	if err := c.st.Delete(args[0]); err != nil {
		return keyError{key: args[0], err: err}
	}
	fmt.Fprintf(c.out, "deleted %s\n", args[0])
	return nil
}

func runList(c *context, args []string) error {
	prefix := ""
	if len(args) == 1 {
		prefix = args[0]
	}
	for _, k := range c.st.Keys(prefix) {
		v, _ := c.st.Get(k)
		fmt.Fprintf(c.out, "%s=%s\n", k, v)
	}
	return nil
}

func runStats(c *context, args []string) error {
	st := c.st.Stats()
	fmt.Fprintf(c.out, "keys: %d\n", st.Keys)
	fmt.Fprintf(c.out, "bytes: %d\n", st.Bytes)
	return nil
}
