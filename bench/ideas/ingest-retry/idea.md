# Resumable page ingestor

A command-line program that pulls records from a flaky paged source into a local store. It retries what is worth retrying, never stores a record twice, and picks up where it stopped when it is run again.

In this text `ingestor` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand (`ingest`, `stats` or `records`). Every option has the form `--name VALUE` and may come anywhere after the subcommand name. The store is a local file or directory chosen with `--store PATH`, required by every subcommand; `ingest` creates it when it does not exist (the directory that holds it exists).

## Exit codes

| code | meaning |
|---|---|
| 0 | success |
| 2 | usage error: unknown subcommand or option, a missing required option, a `--max-attempts` that is not an integer of at least 1, a `--backoff-ms` that is not an integer of at least 0. A message on standard error and nothing on standard output |
| 3 | `ingest`: a page could not be fetched: a permanent failure, or a transient one that went on until the attempts ran out |
| 4 | `ingest`: a page held a line that is not a record |

Messages for the person go to standard error. Standard output holds only what is described below.

## The source

`--source-cmd CMD` is a command line for the shell. To fetch page number `p` the program runs `/bin/sh -c` with the text `CMD`, one space and `p` in decimal (so `CMD` is followed by the page as its last argument), with the environment and the working directory of the program, nothing on its standard input, and its standard output captured. Pages are numbered from 1. The result of one call depends on the exit status of the command:

- **0, with output that has at least one line that is not blank**: a page. The output is the page's records, one JSON object per line. A line with no characters or only white space is skipped. Every other line must be a JSON object with an `id` that is a non-empty string; the object may hold anything else.
- **0, with no output, or only blank lines**: the end of the data: there is no page `p`, nor any after it.
- **75**: a transient failure: the page may be fetched again.
- **any other status** (including a command that cannot be found, or that is killed by a signal): a permanent failure.

The output of a call that did not exit 0 is discarded.

**Lines.** A line of a page's output ends at a line feed (`\n`). A carriage return (`\r`) just before the line feed belongs to the line terminator, not to the line: a source that prints CRLF line endings gives the same records as one that prints LF. A last line with no terminator is a line too. A lone `\r` anywhere else is an ordinary character of the line. Line numbers count lines in this sense, from 1, blank ones included.

## `ingestor ingest --source-cmd CMD --store PATH [--max-attempts N] [--backoff-ms M]`

Fetches page 1, 2, 3, ... in turn, until the end of the data. Nothing is printed on standard output.

- **Transient failures.** `--max-attempts N` (default 3) is the greatest number of calls made for one page. After a transient failure that is not the last permitted attempt, the program waits and calls the same page again; it waits `M` milliseconds before the first new call of a page, `2 × M` before the second, `4 × M` before the third, and so on (`--backoff-ms M`, default 100; `0` means no waiting). When the last permitted attempt is transient too, the program gives up: exit status 3, a message on standard error that begins `page <p>:`.
- **Permanent failure.** The program stops at once, with exit status 3 and a message on standard error that begins `page <p>:` and gives the exit status. The failed page is not retried.
- **A line that is not a record.** A line that is not valid JSON, is not an object, or has no `id` that is a non-empty string, makes the whole page unusable: the program stops, exit status 4, with a message on standard error that begins `page <p> line <l>:` where `<p>` is the page number and `<l>` the 1-based number of the offending line of that page's output (blank lines count). The page is not retried.
- **Commit.** A page is committed, with all its records, in one step, as soon as it is fetched and found usable, and not at the end of the run. A page that fails (or is unusable) leaves nothing behind, and the pages committed before it stay. A page counts as committed whatever its records are (even if all of them are stored already). The page that ends the data is not committed.
- **Records.** A record is identified by its `id`. A record whose `id` is already stored (from an earlier page of this run, or from any earlier run, or earlier in the same page) is skipped: the record stored first stays as it is, whatever the content of the later one.
- **Resuming.** The store remembers the number of the last committed page. A new run starts at the page after it, never fetching a committed page again. A run that reaches the end of the data fetches the page after the last committed one, finds it empty, and finishes: running again after a complete ingest makes exactly one call, for the page after the last, which is the way new pages that have appeared are picked up.
- **Retries made** are counted, in the store, across all runs, including the runs that end in an error: a retry is each call made after a transient failure.

## `ingestor stats --store PATH`

Prints one line `pages=<n> records=<n> retries=<n>`: the number of committed pages, the number of distinct records stored and the number of retries made, all over the whole life of the store. For a store that does not exist yet it prints zeros. Exit status 0.

## `ingestor records --store PATH`

Prints the stored records, one per line, each exactly as its line was received (without its line terminator), in the order in which they were committed: by page, and in a page by line. Each record is followed by a single line feed (`\n`). Exit status 0; with no record, nothing is printed, and that includes a store that does not exist yet: `records` of it prints nothing and exits 0 (it is not an error).
