A command-line tool `wc2`, run as `python3 wc2.py [FILE]`, that counts lines, words and characters of FILE (or of standard input when FILE is absent).

Output is exactly one line: `<lines> <words> <chars>` separated by single spaces, then a newline. Words are runs of non-whitespace. Characters are Unicode code points.

Exit codes: 0 on success; 2 when FILE does not exist or cannot be read, with a message on standard error and nothing on standard output.
