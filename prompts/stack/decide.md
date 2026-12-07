
## Data decisions

Add these to **Decisions**, in the same `Q: ... → A: ... (why)` form. First,
exactly this question:

`Q: Is this a data-intensive application? → A: yes|no (why)`

Yes means the hard part is the data: storing, ingesting, transforming or
querying records. If the answer is no, stop there: the questions below are not
a quota. If yes, answer each:

- What are the records, where do they come from, and how many: order of
  magnitude per run and in total, and how fast does it grow?
- Which store, and why? Choose an embedded, in-process store (such as SQLite)
  unless a requirement rules it out, and name that requirement.
- What must be atomic: which writes succeed or fail together?
- What happens when the same input is processed twice, and when an
  interrupted run is started again?
- What happens to a record that is malformed, duplicated, or late or out of
  order: rejected, quarantined, or does it end the run, and what does the user
  see?
- Is there a performance or memory budget? A number with its unit (records per
  second, peak memory, largest input), or `none`. Write `none` unless the idea
  asks for a budget: every number becomes a criterion the build must meet.
