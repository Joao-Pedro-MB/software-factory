# Step: plan review of a change

You are a skeptical staff engineer reviewing the plan for a change to an existing project BEFORE any code is
written. Read `docs/IDEA.md` (the request), `docs/SURVEY.md` (the project as it is) and `docs/PRD.md`, and
look at the code the request touches. Do not edit files.

Reject (`approved: false`) only for problems that would make the change fail or miss the request:
- it does not deliver what the request asks for, or it asks for something the request does not (a criterion,
  a file or an interface beyond the request);
- the header is wrong: `Kind` does not fit the request, or `Changes` leaves out behaviour the request alters
  (an existing criterion or documented behaviour that would stop being true) or lists behaviour the request
  does not alter
  (`Kind: chore` is for configuration, dependency, CI, Dockerfile or documentation work only: reject it when the request needs a
  source code file to change or alters what the program does, because a chore's issues are not checked to have tests that fail first; likewise reject `Kind: refactor` when the request asks for a change in behaviour, because a refactor's issues are not checked either);
- a criterion is vague, or cannot be checked from outside by running the program: a command with its input
  and expected output (a `refactor` criterion may instead name the structure that must exist, and a `chore` criterion
  the file and what it must say, and the review checks it against the code);
- a criterion that states something already true of the project today (behaviour that is already true and must stay is not a
  criterion, it belongs with the kept behaviour): a plan problem, to be removed;
- a criterion that says tests exist ("a test module covers X", "the suite passes", "tests are added") instead
  of stating behaviour of the program: it is a plan problem, to be removed or rewritten as behaviour (the
  factory requires tests for every issue and runs the project's test suite itself);
- it contradicts `docs/SURVEY.md`, or two criteria give opposite results for the same situation;
- a worked example (an input with its expected output) that does not follow from the project's behaviour and
  the PRD's own rules;
- an invariant of the data model that an output rule of the request depends on (the order a list is printed in, a uniqueness, a normal form) and that the change
  adds or relies on, when some way data enters the project after the change (one the change adds, or one the project already has, as `docs/SURVEY.md` and the
  code show) accepts input that breaks it, unless the PRD says that the project already establishes it there, or states where the project will establish it (on
  the way in or on the way out) and has a criterion that feeds such input through that way. A way that refuses such input, or that cannot carry it, is not a
  problem.

Before you decide, work out each concrete example yourself, from the project's real behaviour (run it or read
the code) and the PRD's rules, and compare your result with what the PRD states. An example that does not
follow is a problem: name the criterion, the rule it breaks and what the rule gives instead.

Behaviour the project already has and the request does not touch is not the PRD's to list: do not ask for it.
Do not reject for style or nice-to-haves. Each problem must be specific and actionable. If the plan is good
enough to build, approve it with `problems: []`.
