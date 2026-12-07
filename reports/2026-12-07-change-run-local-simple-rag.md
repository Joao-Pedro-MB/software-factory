# `factory change` on a real project: local-simple-RAG

The first `factory change` run on a project the factory did not make: the owner's own `local-simple-RAG`
(`main` at `0065116`), on factory commit `ad81437`, on 7 December 2026, at the default models (Sonnet implements,
Opus writes the specification and reviews). Run with `--publish none`: the result is a branch in the run's workspace,
and nothing was pushed.

The project has since been renamed `local-notes-rag`; this report keeps the name it had when the run was made.

## The project and the issue

A fully local RAG command-line program over a Notes folder: Python 3.13 with `uv`, about 2,100 lines in
`src/rag/`, 111 fast tests with faked models and 12 slow tests that load real models (bge-small, Qwen3 embeddings,
Gemma through llama.cpp compiled from source). Its `CLAUDE.md` said "favour hand-rolled code" and "No frameworks, no
vector DB": it began as a learning project.

The issue, written from the owner's one line ("use industry standard libraries instead of pure python in the rag
implementation"): bring the implementation to production grade, with those two rules of `CLAUDE.md` lifted for the
change and every other constraint kept (local, CPU-only, no server process, `uv` on 3.13, the CLI, the fast tests
free of model downloads, the vocabulary of `GLOSSARY.md`). One sentence was added on purpose: where a test checks a
hand-written internal that goes away, it is replaced by a test of the same behaviour, so the count does not shrink.

Before the run, a rehearsal of the gate's cold setup outside the factory (`git archive`, empty home, empty uv cache,
`uv sync --locked`) took 181 s with a peak of 0.7 GB, inside the 600 s setup limit, and the base gave 111 passing
tests.

## The run

```
bin/factory change --repo /path/to/local-simple-RAG/main --issue-file rag-issue.md --publish none \
    --slug rag-libraries --pause-after plan_review
bin/factory approve rag-libraries
```

| node | time | cost (running total) | what happened |
|---|---|---|---|
| onboard | 8 min | $0.50 | contract `uv sync --locked` (Python 3.13 installed inside the project) and `.venv/bin/pytest -q`; base green, 111 tests; the slow tests left out of the gate, with the reason |
| prd | 4 min | $1.91 | a change specification of four stories (bm25s, FAISS, old-format Index, docs and tests) |
| plan_review | 0.5 min | $2.20 | approved the first time; the run paused at the plan gate |
| issues | 1 min | $2.45 | two work items |
| implement | 6 + 14 min | $3.49 | each item green on its first attempt; two `python3 -c` edits denied, done with the edit tool |
| review | 3.5 min | $6.21 | `ship`, round 1, five minor findings |
| ship, deliver | 5 min | $6.23 | complete; the branch left in the workspace |

Total: 37 minutes of runtime and $6.23, of the $25 cap.

The specification chose bm25s (Lucene variant, the project's own tokenizer kept) for BM25 and `faiss-cpu` (an
exact inner-product index) for vector storage and search. It argued, with file and line references, why
chunking, the HTML and front-matter parsing and reciprocal rank fusion stay plain code: no chunker gives fixed
token windows sliced from the original text, which the tests pin exactly. It also said that the pinned BM25 scores
change (the Lucene variant drops the constant `k1 + 1` factor, so every score is divided by 2.2 and every rank is
the same), and it named a defect it left out of scope (an undefined `dim` in `Index.update` when no Document yields
a Chunk).

## What was delivered, checked outside the factory

- One commit on `0065116`, 9 files, +246 −55: `pyproject.toml` and `uv.lock` (only `bm25s` and `faiss-cpu`
  added), `bm25.py`, `index.py`, the package docstring, and tests. No factory file in the tree; `CLAUDE.md`
  byte-identical.
- On an export of the commit, with an empty home and cache: `uv sync --locked` (170 s) and `uv lock --check` pass;
  `pytest -q` gives 121 passed (111 on the base); no hand-written IDF is left in `bm25.py`.
- The slow suite, offline, with the real model cache and the real Notes folder: 11 passed, 1 skipped (it compares two
  indices it expects in `.index/bge` and `.index/qwen3`, built by hand and git-ignored, so a fresh export of the
  base skips it too; built in the old format, they would now be refused until rebuilt with `rag index`), in 27 minutes, peak 10 GB. That includes an Index built from the real Notes,
  a Question that must retrieve an image Chunk, and Gemma answering through llama.cpp.

The review's minor findings, not acted on by design: no test fails if `similarity_ranking` stops using FAISS; no
test of the `BM25` re-export; a corrupt `vectors.faiss` may end `rag ask` with a traceback; a query vector of the
wrong length gives a bare assertion from FAISS; bm25s may raise when the first Chunk has no word.

## What it showed about the factory

- **The gate copes with a heavy lock.** Torch from a CPU index and llama.cpp compiled from source installed
  cold in about three minutes per gate. The onboard session put the Python install inside the project on its own,
  so the venv does not point into the deleted home.
- **Lifting a documented rule works when the issue says so.** The conventions file recorded that the issue
  suspends the two `CLAUDE.md` rules, and neither the implement sessions nor the review treated the change as
  breaking them.
- **The review still cannot run code.** Its subagents read the diff only, the limit item 1 of
  `docs/next-steps.md` describes. The slow tests above are evidence the run itself did not produce.
- **`python3 -c` is not on the code sessions' allowlist.** The implement session used it to edit files twice and
  was denied. Harmless here, since the edit tool exists for that, but it cost turns.
- **The commit names the issue by its file name** (`Issue: rag-issue.md`) when the issue comes from a file.
