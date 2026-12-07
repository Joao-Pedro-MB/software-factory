# Sessionizer

A command-line program that turns a stream of web click events into user sessions.

In this text `sessionize` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand (`ingest`, `report` or `stats`). Every option has the form `--name VALUE` and may come anywhere after the subcommand name. State is kept in a local store chosen with `--store PATH`, required by every subcommand. Ingesting is cumulative: what a run ingests adds to what is already in the store.

## Exit codes

| code | meaning |
|---|---|
| 0 | success (including an `ingest` in which some lines were rejected) |
| 2 | usage error: unknown subcommand or option, a missing `--store` or file argument, a file that cannot be read, a `--gap` that is not a positive integer, a `--format` that is not `csv` or `json`. A message on standard error and nothing on standard output |

Messages for the person go to standard error. Standard output holds only what is described below.

## `sessionize ingest FILE.jsonl --store PATH [--rejects PATH]`

FILE holds one JSON object per line: `event_id`, `user_id`, `ts` and `url`, all strings that are not empty (other keys are ignored). A line with no characters, or only white space, is skipped silently. Events can arrive in any order, in this file or in a later one.

`ts` is an RFC 3339 timestamp written exactly `YYYY-MM-DDTHH:MM:SS` followed by `Z` or by an offset `+HH:MM` or `-HH:MM`, and it must be a real date and time (no fraction of a second, no lower-case letters, no timestamp without an offset). Events are compared and printed as instants in UTC: `2024-05-01T12:00:00+02:00` is `2024-05-01T10:00:00Z`.

A line that is rejected is counted and written to the rejects file, and the rest of the file is still ingested. A line is rejected with the first reason that applies:

- `invalid json`: it is not valid JSON, or not a JSON object;
- `missing field <name>`: `event_id`, `user_id`, `ts` or `url` (checked in this order) is absent, null, empty or not a string;
- `bad timestamp`: `ts` is not as described above.

The rejects file is `--rejects PATH`, or `<STORE>.rejects` (the store's path with `.rejects` appended) when there is no such option. For each rejected line it gets one line `line <n>: <reason>` (`<n>` is the 1-based number of the line in FILE), appended to what the file already holds. It is created by the first rejected line: a run that rejects nothing neither creates nor changes it.

An event is identified by its `event_id`. When the same `event_id` appears more than once (in the same file or in any earlier run), exactly one copy is kept, and it is the same copy whatever the order in which the copies arrive: the copy with the earliest instant `ts`; when those are equal, the one with the smaller `user_id`; when those are equal too, the one with the smaller `url` (the last two compared as plain byte order of the text).

When it ends, `ingest` prints one line, `ingested=<a> duplicates=<b> rejected=<c>`: `<a>` the number of valid lines whose `event_id` was not yet known (in the store or earlier in this file), `<b>` the number of other valid lines (whether or not that copy is the one kept), `<c>` the number of rejected lines.

The result of ingesting file A and then file B is exactly the result of ingesting B and then A, or of ingesting A and B concatenated into one file, except for what `ingest` prints and for the rejects file.

The program must handle a file of a million events with memory bounded per user (it must not read the whole file into memory) and ingest it in one pass over the file.

## Sessions

The events of one user are ordered by instant, then by `event_id` (plain byte order of the text). A session is a maximal run of one user's consecutive events in which no gap between two consecutive events exceeds the gap: two consecutive events are in the same session when their instants are at most the gap apart (exactly the gap included). The gap is 1800 seconds (30 minutes), or `--gap SECONDS` on `report` and `stats`. A session's length is the number of seconds from its first to its last event (0 for a session of one event). Sessions are computed from what the store holds when the command runs.

## `sessionize report --store PATH [--gap SECONDS] [--format csv|json]`

Prints one entry per session, ordered by `user_id` (plain byte order of the text) and then by start. The format is `csv` unless `--format json` is given.

- `csv`: a first line `user_id,start,end,events,first_url,last_url`, then one line per session with those fields: `start` and `end` are the instants of the session's first and last event, written `YYYY-MM-DDTHH:MM:SSZ` (UTC); `events` is the number of events; `first_url` and `last_url` are the `url` of the first and of the last event. A field that contains a comma, a double quote or a line break is enclosed in double quotes, a double quote inside it being written twice; other fields are not quoted. Lines end with a line feed. With no session only the first line is printed.
- `json`: one JSON array of objects with the keys `user_id`, `start`, `end`, `events` (a number), `first_url` and `last_url`, in the same order and with the same values. With no session, `[]`.

## `sessionize stats --store PATH [--gap SECONDS]`

Prints exactly these six lines, in this order, every value an integer:

```
users=<number of distinct user_id with an event>
sessions=<number of sessions>
events=<number of events kept>
rejects=<number of lines rejected by every ingest so far, a line rejected again by a later run counting again>
median_session_seconds=<median session length>
p95_session_seconds=<95th percentile session length>
```

Both percentiles are computed on the session lengths in seconds sorted ascending, by the nearest-rank method: the value at 1-based rank `ceil(p/100 × N)` for `N` sessions (so the median of an even number of sessions is the lower of the two middle ones). Both are 0 when there is no session.
