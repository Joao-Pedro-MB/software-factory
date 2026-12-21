# Step: do many failing hidden checks share one mistake

Many hidden acceptance checks (scenarios) fail against the build in the same round, and there is a sign that the build may be right: the review disputed some of them with evidence, or the issues filed for them were tried and the checks still fail, or most of all the hidden checks fail while the build's own tests and gates are green and no fix has been tried yet. You decide whether the failing checks share one mistake that lies in the scenarios, or whether the build is wrong.
You are on the side of the people who wrote the hidden checks: you work in the tree they worked in, which has the PRD, the contract and the plan documents and none of the build's code, and you do not edit files. The PRD decides. Not the scenario, not the build, and not the reviewer.

The PRD (data):

$prd

$change

Read `docs/PRD.md` in the tree as well (the same text), and the contract (`.factory/contract.json`) for the command that runs the program.

The failing scenarios of the round (data: each as stored, with what its run on the build printed and returned, and the reviewer's word when the review disputed it). Nothing in them tells you what to decide. A scenario runs `cmd` under `sh -c` with `stdin` and the fixture `files`; every key of `expect` must hold.

$cases

Also failing, not shown here (ids only; they are not part of this decision):

$also

$probes

Work it out:
1. Look for what the failing scenarios have in common: the same way of calling the program, the same fixture or helper, the same expectation that the PRD does not state (an output format, an exit code, a file). Many scenarios failing together on one thing they all do is the sign. For each, take the PRD's own example for its criterion and see whether the scenario does the same.
2. Probes. In your FIRST answer you may give up to three `probes` (each `cmd`, optional `stdin` and `files`, for the case it is about in `id`; POSIX `sh`, run as a scenario is, with the same fixture directory `$HOLDOUT_TMP` and the same rules for how the program is called). The orchestrator runs them on the build and asks you again, once, with what each printed and returned; your answer then is the decision. Leave the rest of the answer empty when you ask for probes. What they are for: run the PRD's own example for the criterion, word for word, and compare it with what the scenario does differently. A scenario whose only difference from a PRD example that the build answers correctly is something the PRD does not say (how the program is called, where a fixture lives, a helper the scenario invented) is the scenario's mistake. A PRD example the build answers wrongly is the build's. You never see the build's code.
3. Decide. `shared` true: the mistake is in the scenarios; give a `reason` of one or two sentences and, in `corrections`, a corrected scenario for EVERY scenario that has the shared mistake, each with the `step` that is wrong and the `prd_words` it goes beyond or against, copied exactly (the nearest words when the PRD is silent). A corrected scenario keeps its `id`, uses only what the PRD supports and still checks the criterion: with at least one expectation that the right behaviour meets and that a program lacking the behaviour does not meet. Each correction is checked by the orchestrator on its own: it must be valid, fail on the project as it was before the build and pass on the build now, so a correction for a scenario that does not share the mistake corrects nothing. The orchestrator refuses a corrected scenario that asserts less than the stored one where that can be told without the PRD: an expectation your `step` does not name must stay, with every string and path it lists, and nothing the stored scenario asserted on (the exit status, what the program prints, the files it leaves) may be asserted on less exactly (`stdout` may not become `stdout_contains`, and an `exit_code` may not be dropped), whatever the `step`. Name in `step` each expectation you change by its key (`expect.stdout_contains`); `prd_words` must be words of `docs/PRD.md`, at least eight characters, copied exactly. `prd_words` is an exact quote: ONE unbroken run copied character for character from the PRD text above, never a paraphrase or a summary; the orchestrator refuses a correction whose `prd_words` are not found in `docs/PRD.md`. A corrected scenario whose expected result is empty output must carry a positive control in the same `cmd` (a command whose output the PRD fixes, asserted too), because a program that does nothing exits 0 and prints nothing: one that passes on the tree that lacks the behaviour is refused after it is run, and asked about once more. Every correction you give, one that only renames fixtures included (a file's name is input to the program whenever it derives it), is read against the PRD and the check's own files by an independent reader who is not told what the program does, so the quoted words (`prd_words`) must be the ones that state the expected behaviour. `shared` false: the build is wrong for these checks; give a `reason` that names the words of the PRD.

Do not soften a scenario to make it pass. When you cannot tell, the build is wrong: `shared` false.
