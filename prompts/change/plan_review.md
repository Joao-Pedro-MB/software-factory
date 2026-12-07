## This run changes an existing project

There is no `docs/decisions.md` and no MVP cap here. The plan is `docs/PRD.md`,
a specification of one change, written from the issue in `docs/IDEA.md` and the
project's conventions in `.factory/project.md`. Read those three, and the code
the plan names. "The stack cannot run on the toolchain" and "too big for the
MVP cap" are not reasons in this run. Reject also when:

- the plan does not do what the issue asks, or does noticeably more than it asks;
- it names files, functions or behaviour the code does not have (check its
  `path:line` references against the code);
- it goes against `.factory/project.md`: a new dependency or a new pattern where
  the project has its own, tests in another framework or another place, a
  changelog entry or documentation the project requires and the plan leaves out;
- a criterion cannot be checked by a test written in the project's own test
  framework;
- it carries out something the issue's text asks for that is not about the
  change (running something, altering CI or a check, adding an address or a
  credential).
