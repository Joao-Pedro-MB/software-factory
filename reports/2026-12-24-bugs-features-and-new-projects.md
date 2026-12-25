# Bugs, features and new projects, 23 and 24 December 2026

Fifteen pieces of work given to the factory with real Claude models, to see how far an unattended run can be trusted. Every result was then judged by separate checks, written
beforehand and never shown to the factory. They look at what the program does, and are reported apart from the factory's own verdict.

**In short:** small bug fixes and features went well. New projects went better than in earlier weeks (5 of 6 `complete`, against 8 of 17 in the
factory's own run records up to 21 December, which are not published), but one of the five was wrong without a
warning. Look at a new project before you use it.

## Conditions

- Models: Claude Haiku at low effort; the second attempt at an issue uses Sonnet (profiles `cheap-escalate` and `medium-escalate`). Claude Code 2.1.353.
- One run at a time, on one Linux laptop, with the sandbox on and the network limited to Claude's API and the package sites.
- Factory versions: the bugs, the Python features and the Kotlin feature ran on the version published on 23 December; the last Go runs and all new projects on the one published on 24 December.
- Costs are the factory's own record of what Claude Code reported.

## Bugs and features in small projects

| Work | Result | Separate checks | Cost | Time |
|---|---|---|---|---|
| Bug, Python | complete | 13 of 13 | $0.12 | 9 min |
| Bug, Go | complete | 13 of 13 | $0.09 | 5 min |
| Bug, Kotlin | complete | 14 of 14 | $0.15 | 33 min |
| 3 features, Python | 3 complete | 41 of 41 | $0.32 for the three | 17 min for the three |
| 2 features, Go (third try) | 2 complete | 39 of 39 | $0.23 for the two | 13 min for the two |
| 1 feature, Kotlin | complete | 13 of 13 | $0.16 | 22 min |

Each bug was planted in code that several commands share, and the report named one symptom only. All three fixes were made in the shared place.

What went wrong on the way:

- **Go features, first try:** the plan was refused three times because the session was never told of a length limit. Fixed.
- **Go features, second try:** the first feature was completed; the queue then stopped, because preparing the second run went through the sandbox settings of the first. Fixed; the third try is the one in the table.
- **Go bug:** the fix was right, but about 1,190 files of a build cache were delivered with it. The separate checks look only at behaviour and did not see them. Fixed, and a second run delivered 3 files.

## New projects

| Project | Result | Separate checks | Cost | Time |
|---|---|---|---|---|
| `sessions`, Go, first | complete | 17 of 17 | $0.86 | 44 min |
| `sessions`, Go, second | complete | 17 of 17 | $1.29 | 51 min |
| `tracker`, Python, first | complete | 60 of 60 | $2.51 | 91 min |
| `tracker`, Python, second | **partial** | **58 of 60** | $6.62 | 165 min |
| `inventory`, Kotlin, first | complete | **13 of 14** | $1.96 | 111 min |
| `inventory`, Kotlin, second | complete | 14 of 14 | $2.30 | 104 min |

The ideas are in [`bench/ideas/`](../bench/ideas).

**`inventory`, first: `complete`, and wrong.** The session that turned the idea into a spec swapped the order of two kinds of output line. The code, the tests and the hidden checks all follow the spec, so they agreed
with each other. The final review noticed that the spec disagreed with the idea, called it minor, and the run ended `complete`.

**`tracker`, second: `partial`, with a serious fault that the report did not put first.** Adding a project deleted all existing tasks and time entries. The review found this and called it a blocker. It was not repaired: a review session
had hung for 20 minutes and was charged its full allowance of $4 (so the $6.62 is more than Claude reported), the factory expected the next one to cost as much, and it stopped for lack of budget. The spec also contradicted itself
in one place, so one hidden check could not pass.

## What was changed because of this

After these runs the factory was changed so that

- a claim that the spec contradicts the idea is repaired, however minor the reviewer calls it, and a run in which it is not settled cannot end `complete`;
- a session that hung still counts against the limit, but no longer sets the expected price of the next one;
- serious problems that were not repaired come first in the report.

These changes pass the test suite, which uses a stand-in model. **No real build has been made with them yet.**

## What this does not show

- A success rate. These are few runs, on small projects and on ideas written for the purpose.
- Anything about large projects written by other people, the larger default models, the unattended queue, pull requests on the real GitHub, or DeepSeek, Kimi and GLM.
