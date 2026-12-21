# go-kv

A tiny key-value store for the command line. All entries live in one text
file, one `key<TAB>value` line each, sorted by key. Go 1.22 or newer, standard
library only.

    make build            # builds bin/kv
    make test

## Usage

    kv [-f FILE] COMMAND [ARGS]

`-f` names the data file (default `kv.db` in the current directory) and goes
before the command. A file that does not exist is an empty store; `set`
creates it.

    $ kv -f demo.db set color blue
    ok
    $ kv -f demo.db set user:1 alice
    ok
    $ kv -f demo.db set user:2 bob
    ok
    $ kv -f demo.db get color
    blue
    $ kv -f demo.db list user:
    user:1=alice
    user:2=bob
    $ kv -f demo.db stats
    keys: 3
    bytes: 29
    $ kv -f demo.db get nope
    kv: key not found: nope
    $ kv -f demo.db del color
    deleted color

| command | effect |
| --- | --- |
| `set KEY VALUE` | store a value, prints `ok` |
| `get KEY` | print the value |
| `del KEY` | remove a key, prints `deleted KEY` |
| `list [PREFIX]` | print `key=value` lines for the keys starting with PREFIX, in ascending byte order |
| `stats` | `keys: N` and `bytes: B` (the total length of all keys and values) |

Errors are printed to standard error as `kv: MESSAGE`. Exit status: 0 on
success, 1 when a command fails (missing key, unreadable file), 2 for a bad
command line.

Backslash, tab and newline inside keys and values are written as `\\`, `\t`
and `\n` in the file, so every entry stays on one line.
