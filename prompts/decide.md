# Step: decide (the self-grilling step)

Nobody will answer questions, so interrogate the idea yourself. Read
`docs/IDEA.md`$decide_reads. Walk the decision tree: for each open
question (who is the user, interface — CLI/web/library, data storage, inputs
and outputs, error handling, platform, what "done" looks like), state the
question and pick an answer with a one-line reason.

Write `docs/decisions.md` with:
1. **Decisions** — a numbered list of `Q: ... → A: ... (why)`.
2. **Stack** — language, framework, test runner (must run on the toolchain above,
   offline after install, with a single non-interactive command).$stack_choice$service_choice
3. **MVP scope** — what is IN (must fit in at most $max_issues small vertical
   slices) and an explicit **OUT of scope** list. Be ruthless: a small thing that
   fully works beats a big thing that half works.
4. **Assumptions** — things you assumed that a human might want to change later.

Return a 2–3 sentence summary.
