# Example specs

A spec is a plain Markdown file that says what you want. These three show the forms `factory watch` takes. Copy the ones you need to a folder of your own, edit them, and run:

```bash
bin/factory watch ~/my-specs --once --profile cheap --max-spend 20
```

`--once` ends when every file has been tried; without it the queue keeps waiting for new files. This starts real sessions and spends money, up to the limit you give; a file is
started only when all it may cost still fits. The second and third name the project `~/code/expenses`: change that line to a project of yours.

| file | what it is |
|---|---|
| [01-new-project.md](01-new-project.md) | A new project: only the idea, nothing at the top |
| [02-feature.md](02-feature.md) | A feature of a project you have |
| [03-bug.md](03-bug.md) | A bug of a project you have, with a limit of its own |

The same text works with the single commands: `bin/factory new --profile cheap @examples/specs/01-new-project.md`, or `bin/factory change @request.md ~/code/project` for the text without the lines between `---`.

## What makes a good spec

- **Say what goes in and what comes out**, with an example of each. Exact output beats a description of it.
- **Say what happens when something is wrong**: a missing file, a bad value, and the exit code.
- **Name what you do not want.** What you leave open, a model decides for you.
- **One thing per file.** Two features are two specs.
- For a bug: the command, what it printed, and what it should have printed.

Every key that may stand between the `---` lines is in [docs/usage.md](../../docs/usage.md#unattended-the-watch-queue).
