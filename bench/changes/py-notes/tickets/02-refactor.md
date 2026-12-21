Refactor only, no behaviour change: `notes/cli.py` holds both the argument parser and every command handler in one file. Move the command handlers (`cmd_add`, `cmd_list`, `cmd_show`, `cmd_edit`, `cmd_delete`, `cmd_tag`, `cmd_export`) into a new module `notes/commands.py`, and leave `notes/cli.py` with `build_parser`, `main` and the wiring between a subcommand and its handler.

- Every command behaves exactly as today: same output, same exit statuses, same data file format. `python3 -m notes` and `notes.cli.main` keep working as entry points.
- The existing tests pass without being edited.
- `notes/cli.py` no longer defines any `cmd_*` function; `notes/commands.py` defines all seven.
