---
name: start-product
description: Use when the owner has an idea for a new product and wants the factory to build it. Interview briefly for what only the owner knows, say the cost cap, then run `factory new`.
---

# Start a product build

Run every command from the factory clone (the directory that holds `bin/factory`).
A real build spends money and takes a long time. Do nothing below that starts a build until the owner has said yes to the cost line in step 4.

## 1. Preconditions

- No other heavy build is running on this machine. Check with `./bin/factory stats` (it reads only) and `ps`; on a small machine run one build at a time. If one runs, stop and tell the owner.
- Decide whether the work is a new product (this skill) or a change to a repository that exists (use `change-repo`).

## 2. Interview: ask only what only the owner can know

The factory's own research and decide steps pick the user, interface, storage, error handling and scope when the brief is silent, and record every assumption in `docs/decisions.md`. Do not ask about those.

Ask, one question at a time, and stop when the brief has these:
1. What it does, in one or two sentences, and who uses it.
2. Hard requirements the owner already holds: a language or stack, a named input or output format, a platform, a service it must talk to, a must-not (for example "no network").
3. What "done" looks like: the two or three things the owner would try first.
4. Anything out of scope the owner already knows.

Stop asking when 1 and 3 are answered and the owner says the rest is open. Never ask more than five questions. Never invent a requirement the owner did not state: write unstated things as absent.

## 3. Write the brief

Write the answers as plain prose or short bullets to a file, for example `/tmp/idea.md`, in the owner's words, with the hard requirements marked as requirements. Show it to the owner and fix what they correct.

## 4. Choose stack and profile, and say the cost

- `./bin/factory stacks list` shows the stacks the factory can judge a build with. Use `--stack NAME` only if the owner named a language that has one, or agreed to it. Without it the decide step chooses.
- `--service NAME` only when the owner needs a real database and the stack offers one. Otherwise leave it out.
- Profiles: no `--profile` is the full configuration with a cap of $25 (`total_budget_usd` in `config.toml`). `--profile cheap` is the small models with a $4 cap, a plumbing check, not a quality build. `--profile medium-cheap` has a $10 cap.
- `--budget USD` overrides the cap for this run.
- `--pause-after plan_review` stops after the plan review so the owner can read `docs/PRD.md` before the money is spent on the rest. Offer it.

Say this to the owner before starting: "This builds on this machine with real model sessions, up to $<cap> (the cap), and nothing is pushed anywhere. Start?" Wait for a yes.

## 5. Start

```
./bin/factory new @/tmp/idea.md --slug my-app --budget 25 --pause-after plan_review
./bin/factory new @/tmp/idea.md --slug my-app --stack python --profile cheap
```

Use the slug the owner agrees to: letters, digits, `-`, `_`. The build is in `<builds_dir>/my-app` (`builds_dir` is in `config.toml`).

Exit codes: 0 complete, 2 partial (it shipped; read the reasons), 3 paused at a gate (go to `resume-and-gates`), 4 stopped by the owner, 1 failed or not finished (go to `resume-and-gates`). `factory status my-app` shows `cost: $X of $CAP` while it runs. Then use `read-run`.

## Never

- Never start a second build while one runs, and never start one without the cost yes.
- Never read, list or quote the hidden-check store (`holdout_dir` in `config.toml`) or the bench scenario files.
- Never push, publish or create a remote for the result; the factory does not, and neither do you unless the owner asks.
