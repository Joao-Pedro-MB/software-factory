# Team work tracker

A command-line program that keeps one team's projects and tasks: a workflow with rules, dependencies between tasks, time logged by people, a small query language, two reports, export and import, and an undo.

In this text `tracker` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand; `project`, `task` and `report` take a second word (`project add`, `task add`, `report workload`, `report progress`). Every option has the form `--name VALUE` (the next argument is the value, whatever it is) and may come anywhere after the subcommand words; an unknown option, an option without its value and an option given twice are usage errors. Every subcommand needs `--store PATH`.

## The store

All data is kept in one file, `--store PATH`; its format is the program's choice. A subcommand that changes data creates the file when it does not exist (the directory holding it exists). The subcommands that only read (`show`, `list`, `report`, `export`) treat a missing file as an empty store and never create it: `list` prints nothing and exits 0, `show` of any id is not found. A command that fails changes nothing and creates nothing. A file that exists but was not written by this program (for example a text file holding `not a tracker store`) is a store error: exit 5, and the file is left as it is. A file that cannot be written (its directory does not exist) is a store error too.

## Exit codes and messages

| code | meaning |
|---|---|
| 0 | success |
| 2 | usage error: unknown subcommand or option, a missing or extra argument, a missing required option, an option value that is not in the form this text gives for it, a malformed query, an unknown `--sort` field or `--format`, a bad `--week` |
| 3 | not found: a project or task named on the command line does not exist |
| 4 | refused: the command is well formed but a rule of this text refuses it; also a file given to `import` that is not acceptable |
| 5 | store error (above) |

On any error, standard output is empty and standard error holds one line that begins `error: `. When a command has several problems, the one reported is the first in this order: usage (2), store (5), not found (3), refused (4). Where this text gives a message, standard error is exactly that line.

## Values

- A project key is 2 to 10 characters: an upper-case letter `A`-`Z`, then upper-case letters or digits (`WEB`, `API2`).
- A task id is the key of its project, `-`, and the task's number: `WEB-1`. Numbers start at 1 in each project and go up by one; a number is never given twice (see undo for the one exception). **Id order** is by project key in plain byte order, then by number as a number: `API-3`, `WEB-2`, `WEB-10`.
- A person is 1 to 20 characters: a lower-case letter `a`-`z`, then lower-case letters, digits or `_`.
- A title (and a project name) is 1 to 200 characters, without control characters, not beginning or ending with a space.
- A date is `YYYY-MM-DD` and a real calendar date. A time is `YYYY-MM-DDTHH:MM`, a real date, `HH` 00-23, `MM` 00-59; times have no zone. The program never reads the clock: every date comes from the command line.
- Numbers are written with decimal digits only, no sign (`07` is 7). A priority is 1 to 4 (1 is the most urgent), an estimate 1 to 100000 minutes, a logged duration 1 to 1440 minutes.

A command-line value not in its form is a usage error (exit 2). The id or key of a task or project a command refers to (every one but the KEY of `project add`) is not checked for form but looked up as written: one that matches nothing is not found (exit 3).

## Projects and tasks

`tracker project add KEY --name NAME` adds a project. A key already used: exit 4, `error: project KEY exists`. Prints nothing.

`tracker task add KEY --title T --on DATE [--assignee P] [--priority N] [--estimate N] [--due DATE]` adds a task to project KEY (missing: exit 3, `error: no project KEY`) and prints its id and a newline. The task starts in state `todo`, with priority 3 unless given, `created` = DATE, and no assignee, estimate or due date unless given.

`tracker edit ID [--title T] [--assignee P] [--priority N] [--estimate N] [--due DATE]` changes the fields given; at least one is needed (else exit 2). An empty value of `--assignee`, `--estimate` or `--due` removes it; an empty value anywhere else is a usage error. Removing the assignee of a task in state `doing` or `review`: exit 4, `error: ID needs an assignee`. Prints nothing. An unknown task, here and in every subcommand that names one: exit 3, `error: no task ID`.

`tracker show ID` prints these lines, `-` standing for a missing value:

```
id: WEB-1
title: Login page
state: doing
assignee: ana
priority: 2
estimate: 120
due: 2025-03-10
created: 2025-03-01
moved: 2025-03-02
done: -
blocked: -
depends: API-1 WEB-2
spent: 90
log: 2025-03-03T09:00 ana 60
log: 2025-03-04T10:00 ana 30
```

`moved` is the date of the task's last move, `done` the date it entered `done`, `blocked` is `REASON (was STATE)` for a blocked task, `depends` the ids it depends on in id order separated by single spaces, `spent` the total minutes logged on it (0 when none), then one `log:` line per time entry (start, person, minutes), ordered by start and then person.

`tracker list [--where QUERY] [--sort FIELD]` prints one line per task (all tasks, or those QUERY matches): id, state, assignee, priority, due date, title, separated by single TAB characters, `-` for a missing value. Lines are in id order. With `--sort FIELD` (one of `id`, `state`, `assignee`, `priority`, `estimate`, `spent`, `due`, `created`, `done`, `title`), or `--sort FIELD:desc` for descending, they are ordered by that field: numbers as numbers, dates by date, `state` in the order `todo`, `doing`, `review`, `blocked`, `done`, other text in plain byte order. Tasks with no value for the field come after all the others in both directions; tasks with equal values (or none) keep id order between them, also with `:desc`.

## The workflow

States are `todo`, `doing`, `review`, `done` and `blocked`. `tracker move ID STATE --on DATE [--reason TEXT]` moves a task; it prints nothing. These moves are allowed and no other:

| from | to |
|---|---|
| `todo` | `doing`, `blocked` |
| `doing` | `todo`, `review`, `blocked` |
| `review` | `doing`, `done`, `blocked` |
| `blocked` | only the state it was in when it was blocked |
| `done` | none |

`--reason` (a text in the form of a title) is required with `blocked` and refused with any other state (both usage errors, exit 2). A STATE that is not one of the five: exit 2. The checks of a well-formed move, in this order:

1. the move is in the table, else exit 4, `error: cannot move ID from FROM to TO` (moving a task to the state it is in is not in the table);
2. DATE is not before the task's last change (the date of its last move, or its `created` date when it was never moved), else exit 4, `error: date before the last change of ID`;
3. entering `doing` or `review` needs an assignee, else exit 4, `error: ID needs an assignee`; entering `done` needs every task ID depends on to be `done`, else exit 4, `error: ID depends on DEP, which is not done`, DEP being the first such task in id order.

A move sets `moved` to DATE; entering `done` sets `done` to DATE; entering `blocked` keeps the reason and the state it came from, and leaving it forgets both.

## Dependencies

`tracker depend ID DEP` records that ID depends on DEP (both must exist: exit 3 for the first that does not, ID first). `tracker undepend ID DEP` removes it. Both print nothing. The refusals of `depend`, checked in this order, all exit 4:

1. `error: ID cannot depend on itself` when ID and DEP are the same;
2. `error: ID is done` when ID is in state `done`;
3. `error: ID already depends on DEP`;
4. `error: ID -> DEP makes a cycle` when DEP depends on ID, directly or through other tasks.

`undepend` of a dependency that is not recorded: exit 4, `error: ID does not depend on DEP`. Dependencies may cross projects.

## Time

`tracker log ID --who P --start TIME --minutes N` records that person P worked N minutes on task ID from TIME; anyone may log time on any task, P need not be its assignee. Prints nothing. Refusals, in this order, exit 4:

1. the task is not `doing` or `review`: `error: cannot log time on ID in state STATE`;
2. the entry overlaps another entry of the same person, on any task: `error: P already has time from START to END`, START and END (written as times) being the start and end of the earliest-starting such entry. An entry covers the minutes from its start up to, not including, its end: `09:00` for 60 minutes and `10:00` for 30 do not overlap; `09:00` for 61 and `10:00` do. Entries may run past midnight.

## Queries

QUERY is made of terms, `and`, `or`, `not` and parentheses. Words are separated by spaces; `(` and `)` are words of their own even without spaces around them. `and`, `or` and `not` are keywords, lower case. Every other word is a term: a field name (lower-case letters), an operator (the longest of `<=`, `>=`, `<`, `>`, `:` that follows the name), and a value that is the rest of the word, not empty (no quoting; a value cannot hold a space or a parenthesis).

```
query   = or-expr
or-expr = and-expr { "or" and-expr }
and-expr = not-expr { "and" not-expr }
not-expr = "not" not-expr | "(" or-expr ")" | term
```

`not` binds tighter than `and`, which binds tighter than `or`; two terms side by side without a keyword are an error.

| field | operators | value |
|---|---|---|
| `id`, `project`, `assignee` | `:` | any text; equal as text (`assignee:none`: no assignee) |
| `state` | `:` | one of the five states |
| `title` | `:` | any text; the title contains it, letters `A`-`Z` and `a`-`z` compared ignoring case |
| `priority`, `estimate`, `spent` | `:` `<` `<=` `>` `>=` | a number (`estimate:none`: no estimate) |
| `due`, `created`, `done` | `:` `<` `<=` `>` `>=` | a date (`due:none`, `done:none`: none) |

`:` is equality. A comparison with a field the task has no value for is false, so `not due<2025-01-01` also matches tasks with no due date. `spent` is the total minutes logged (0 when none). `none` means "no value" only with `:` on the fields the table shows it for; anywhere else it is an ordinary value (`id:none` is the id `none`; `due<none` and `priority:none` are bad values).

A malformed query is a usage error (exit 2). The query is read from left to right and the first problem met is reported:

- `error: query: bad term WORD`: a word that is not a keyword and not a term as above (`due:`, `todo`, `Due:x`);
- `error: query: unknown field NAME`, then `error: query: operator OP not allowed for NAME`, then `error: query: bad value for NAME: VALUE`, checked in that order for each term;
- `error: query: unexpected WORD`: `and`, `or` or `)` where a term, `not` or `(` must come; after a term or `)`, any word but `and`, `or` and, inside parentheses, `)`;
- `error: query: unexpected end`: the query ends where a term, `not` or `(` must come, or inside parentheses (an empty query, `state:todo and`, `(state:todo`).

A term is checked when the reader takes it as a term: in `state:todo frog:1`, the error is `unexpected frog:1`.

## Reports

`--format text` (the default) or `--format json`; anything else is exit 2. Text reports are lines of fields separated by single TAB characters.

`tracker report workload --week YYYY-Www [--format F]`: the minutes each person logged on each day of an ISO week (weeks start on Monday; week 1 is the one holding the year's first Thursday, so `2025-W01` runs from 2024-12-30 to 2025-01-05). `Www` is `W01` to `W53`, and `W53` only in a year that has 53 weeks; anything else is exit 2, `error: bad week`. An entry's minutes count on the day they fall on: an entry from `2025-03-09T23:30` for 60 minutes gives 30 to 2025-03-09 and 30 to 2025-03-10, and only the minutes inside the week count. Text: a header line with the fields `person`, `Mon`, `Tue`, `Wed`, `Thu`, `Fri`, `Sat`, `Sun`, `total`, then one line per person with at least one minute in the week (in plain byte order of the name): the name, the seven day totals and the week total, then a last line `TOTAL` with the sums over people (zeros when there is nobody). JSON: one object `{"week": "2025-W10", "days": [the seven dates], "people": [{"person": P, "minutes": [7 numbers], "total": N}, ...], "totals": [7 numbers], "total": N}`, people in the same order.

`tracker report progress --on DATE [--format F]` (`--on` required): a header line with the fields `project`, `tasks`, `todo`, `doing`, `review`, `blocked`, `done`, `percent`, `spent`, `overdue`, then one line per project, in key order: the key, the number of tasks, the number in each state, `percent` = done × 100 / tasks rounded down (0 for a project with no task), `spent` = minutes logged on its tasks, `overdue` = tasks not `done` whose due date is before DATE (a task due on DATE is not overdue). JSON: `{"on": DATE, "projects": [{"project": KEY, "tasks": N, "todo": N, "doing": N, "review": N, "blocked": N, "done": N, "percent": N, "spent": N, "overdue": N}, ...]}`.

In every JSON output numbers are JSON numbers and a missing value is `null`. The layout (spaces, line breaks, key order) is free.

## Export and import

`tracker export [--format json|csv] [--out FILE]` writes the whole store to FILE (created or replaced; one that cannot be written is exit 2) or, without `--out`, to standard output; with `--out` nothing is printed. JSON (the default) is one object:

```
{"format": "tracker/1",
 "projects": [{"key": "WEB", "name": "Web site", "next": 3}],
 "tasks": [{"id": "WEB-1", "title": "Login page", "state": "blocked", "assignee": "ana", "priority": 2, "estimate": 120,
            "due": null, "created": "2025-03-01", "moved": "2025-03-04", "done": null,
            "blocked_from": "doing", "reason": "waiting for keys", "depends": ["WEB-2"]}],
 "entries": [{"task": "WEB-1", "who": "ana", "start": "2025-03-03T09:00", "minutes": 60}]}
```

`next` is the number the project's next task will get. Projects are in key order, tasks in id order, `depends` in id order, entries by start, then person, then task in id order. `blocked_from` and `reason` are `null` unless the task is blocked; `moved` is `null` for a task never moved.

CSV holds the tasks only: the header `id,project,title,state,assignee,priority,estimate,due,created,done,spent,depends`, then one line per task in id order; a missing value is an empty field, `depends` is the ids separated by single spaces. A field holding a comma or a double quote is enclosed in double quotes, a double quote inside it written twice; no other field is quoted. Every line ends with a line feed alone.

`tracker import FILE` reads a JSON export into a store that has no project (else exit 4, `error: store is not empty`, checked before the file's content) and prints `imported projects=N tasks=N entries=N`. A FILE that cannot be read: exit 2, the message naming FILE as given. The file is taken whole or not at all: on the first problem nothing is stored, exit 4, and the message begins `error: import: `. The checks, in this order: the file is a JSON object with exactly the keys `format` (the text `tracker/1`), `projects`, `tasks` and `entries` (lists) (else `error: import: not a tracker export`); then each project in file order, then each task, then the dependencies as a whole, then each entry, each record's checks in the order of this list; nothing else is checked:

- a record has exactly the keys shown above, with values in the forms of this text (numbers as JSON integers, `next` at least 1, `null` only where a value may be missing), else `error: import: bad project KEY`, `bad task ID`, `bad entry N` (N is a 1-based position in its list; a project or task whose `key` or `id` is not a text is named `#N`);
- keys and ids are unique (`duplicate project KEY`, `duplicate task ID`);
- a task's id is `KEY-N` with KEY a listed project and N below that project's `next`; `blocked_from` and `reason` are set exactly when it is `blocked`, `blocked_from` being `todo`, `doing` or `review`; `done` is set exactly when it is `done`; a task in `doing` or `review` has an assignee; the ids in `depends` are tasks listed anywhere in `tasks`, without repeats, other than the task itself (else `bad task ID`);
- the dependencies make no cycle (`error: import: dependencies make a cycle`);
- an entry names a listed task and does not overlap an entry of the same person that comes earlier in the file (else `bad entry N`).

Exporting to JSON, importing that file into an empty store and exporting again gives the same JSON value.

## Undo

`tracker undo` takes back the last change and prints `undone: ` followed by the words of the command that made it: its subcommand words and its arguments that are not options or option values, as given, separated by single spaces (`undone: move WEB-1 done`, `undone: task add WEB`, `undone: edit WEB-1`). The changes are the successful runs of `project add`, `task add`, `edit`, `move`, `depend`, `undepend`, `log` and `import`; nothing else (reads, failed commands, `undo` itself) is one. Undo puts the data (projects, tasks, dependencies, time entries and the number counters) back exactly as it was before that change, and the change leaves the list of changes, so a task added after an undone `task add` gets the undone task's id. The store keeps its last 3 changes (a new change pushes out the oldest): up to 3 undos in a row work, and with no change left to take back: exit 4, `error: nothing to undo`. There is no redo.
