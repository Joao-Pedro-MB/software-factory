# Notes for contributors

- Tests: `make test` (plain unittest, no network, finishes in a couple of seconds).
- Keep the package standard-library only.
- Commands live in `notes/cli.py`; anything that is not argument handling
  belongs in one of the other modules.
- User-facing failures are `NoteError`; the CLI turns them into `error: ...`
  on stderr and exit status 1.
- Prefer small commits with a one-line subject.
