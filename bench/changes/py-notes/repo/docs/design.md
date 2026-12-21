# Design notes

## Why one JSON file

A note keeper for one person does not need a database server. The whole file
is read on every run and rewritten on every change; the write goes to a
temporary file in the same directory and is moved over the old one, so an
interrupted run never leaves a half-written database.

## Layout

- `model.py` is the record and the validation rules (tags, priority, title).
- `store.py` owns the file. It hands out `Note` objects and knows nothing
  about the command line.
- `query.py` filters and sorts; `render.py` formats; `export.py` writes CSV.
- `cli.py` parses arguments and glues the above together.

## File format

    {"version": 1, "notes": [{"id": 1, "title": "...", "body": "", "tags": [],
                              "priority": 3, "created": "2024-03-05"}]}

Unknown top-level keys are ignored on read and dropped on write.

## Output rules

Every command prints one confirmation line (`added #3`, `deleted #3`) so that
scripts can parse it. Anything that is not a result goes to standard error.
