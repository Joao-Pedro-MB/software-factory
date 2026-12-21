# py-notes

A small command-line note keeper. Every note lives in one JSON file chosen
with `--db` (default `notes.json` in the current directory). Python 3.9 or
newer, standard library only.

Run it from the repository root:

    python3 -m notes --db demo.json COMMAND [options]

Dates come from the system clock; set `NOTES_TODAY=YYYY-MM-DD` to pin them
(the examples below do).

## Commands

    $ export NOTES_TODAY=2024-03-05
    $ python3 -m notes --db demo.json add "Buy milk" --tag shop --tag home
    added #1
    $ python3 -m notes --db demo.json add "Call the roofer" --body "Ask about the leak" --priority 5 --tag home
    added #2
    $ python3 -m notes --db demo.json list --sort priority --reverse
    #2    p5  Call the roofer  [home]
    #1    p3  Buy milk  [shop,home]
    $ python3 -m notes --db demo.json show 2
    #2 Call the roofer
    priority: 5
    created: 2024-03-05
    tags: home
    ---
    Ask about the leak
    $ python3 -m notes --db demo.json tag 1 urgent
    tagged #1 with urgent
    $ python3 -m notes --db demo.json list --tag urgent
    #1    p3  Buy milk  [shop,home,urgent]
    $ python3 -m notes --db demo.json export
    id,title,body,tags,priority,created
    1,Buy milk,,shop;home;urgent,3,2024-03-05
    2,Call the roofer,Ask about the leak,home,5,2024-03-05

| command | what it does |
| --- | --- |
| `add TITLE [--body B] [--tag T]... [--priority 1-5]` | add a note, prints `added #ID` |
| `list [--tag T] [--contains S] [--min-priority N] [--sort id\|title\|priority\|created] [--reverse]` | one line per note, `(no notes)` when nothing matches |
| `show ID` | the full note |
| `edit ID [--title T] [--body B] [--priority N]` | change fields, prints `edited #ID` |
| `delete ID` | remove a note, prints `deleted #ID` |
| `tag ID TAG [--remove]` | add or remove a tag |
| `export [--out FILE]` | CSV to stdout, or to FILE |

Failures print `error: MESSAGE` to standard error and exit with status 1;
bad command lines exit with status 2.

## Tests

    make test
