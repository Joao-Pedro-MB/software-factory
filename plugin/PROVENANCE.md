# Provenance of the factory plugin

Text in this plugin was adapted from the sources below. It was copied as text
and rewritten for unattended sessions; nothing was installed from them.

| Plugin file | Upstream source | Pinned at | Upstream licence | Changed for unattended use |
|---|---|---|---|---|
| `skills/tdd/SKILL.md` | Pocock skills, https://github.com/mattpocock/skills, `skills/engineering/tdd/` | d81f3a1 | MIT | Seam confirmation with the user removed; vertical slices, tautological and implementation-coupled test rules kept |
| `skills/tdd/SKILL.md` | Superpowers, https://github.com/obra/superpowers, `skills/test-driven-development/` (`SKILL.md`, `writing-good-tests.md`) | 7.0.2 | MIT | Its "exceptions (ask your human partner)" and "no exceptions without your human partner's permission" replaced by: files with no behaviour need no test, and a rule that cannot be kept means returning `done: false` with the rule and why; the delete-code-written-before-its-test rule applies to code the session writes; code from an earlier attempt is kept and gets a test before it is built on |
| `skills/diagnose/SKILL.md` | Pocock skills, `skills/engineering/diagnosing-bugs/` | d81f3a1 | MIT | Feedback-loop phase reduced to the failing test run; "show the ranked list to the user" and "ask the user" steps removed; after three failed fixes the session returns `done: false` |
| `skills/diagnose/SKILL.md` | Superpowers, `skills/systematic-debugging/` | 7.0.2 | MIT | The stop after repeated failed fixes kept; its "discuss with your human partner before attempting more fixes" replaced by returning `done: false` with the hypotheses and evidence |
| `skills/verify/SKILL.md` | Superpowers, `skills/verification-before-completion/` | 7.0.2 | MIT | Claims-to-evidence table and the "should / probably / seems to" rule adapted; no revert-and-rerun step, because review sessions never edit files |
| `agents/shortcut-hunter.md` | anthropics/claude-plugins-official, https://github.com/anthropics/claude-plugins-official, `plugins/pr-review-toolkit/agents/silent-failure-hunter.md` (error-handling rules) and `pr-test-analyzer.md` (tests coupled to implementation) | b5b01ac (value of `.gcs-sha` in the local copy, which is not a git clone) | Apache-2.0 | Project-specific logging helpers and error ids removed; tools cut to Read, Grep, Glob; output reduced to `file:line` lines; stubs, special-casing and duplicates added; no comparison with earlier versions of tests (the main review session reads file history) |
| `prompts/review.md` (security check, evidence rule for uncertain findings) | anthropics/claude-plugins-official, `plugins/code-review/commands/code-review.md` (the high-signal bar) | b5b01ac | Apache-2.0 | Only two rules taken: do not report style, naming or what a linter would catch, and a suspicion not backed by evidence is left out or reported as minor and unconfirmed; both apply to all findings |
| `prompts/review.md` (security check) | anthropics/claude-code-security-review, https://github.com/anthropics/claude-code-security-review (summary only, text not read) | not pinned | MIT | Categories, exclusion list and the 8-of-10 confidence rule written from a summary; the confidence rule is applied to injection, unsafe evaluation and authentication findings only, the exclusions to every security finding except secrets |
| `skills/untrusted-sources/SKILL.md`, `agents/spec-checker.md`, `agents/bug-hunter.md` | Written for this repository | n/a | n/a | n/a |

## Rules for future additions

- Copy text, never install. No scripts, hooks, MCP servers, shell-execution
  blocks or URLs to fetch.
- Record the upstream repository, path and commit or version in the table.
- Rewrite every human gate (asking, confirming, waiting for a person) into an
  action a session can take alone: state it in the summary, or return
  `done: false` with reasons.
- The orchestrator owns git and issue status: no skill tells a session to
  commit, branch or change issue status.

## Licence notices

### Matt Pocock skills (MIT)

Copyright (c) 2026 Matt Pocock

### Superpowers (MIT)

Copyright (c) 2025 Jesse Vincent

Both of the above are covered by this notice:

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

### Anthropic claude-plugins-official (Apache-2.0)

Portions of `agents/shortcut-hunter.md` and `prompts/review.md` are adapted
from agents and commands in https://github.com/anthropics/claude-plugins-official,
licensed under the Apache License, Version 2.0
(http://www.apache.org/licenses/LICENSE-2.0). The text was rewritten and
shortened; it is provided "AS IS", without warranties or conditions of any
kind. The full licence text is in `plugin/licenses/Apache-2.0.txt` (copied from that
repository's `LICENSE` file).
