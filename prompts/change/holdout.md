## This run changes an existing project

The program is an existing project, and `docs/PRD.md` specifies one change to
it. Write scenarios only for criteria that can be checked by running the
program from a shell as its users do, with `run_cmd` from
`.factory/contract.json` and nothing but what the project installs. When
`run_cmd` is empty (a library, a service that has to be started), write no
scenario and list every criterion under `uncovered` with the reason. A criterion
about the project's tests, documentation or changelog is `uncovered` too.
