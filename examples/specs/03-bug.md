---
kind: bug
repo: ~/code/expenses
budget: 3
---
The total is a cent too low for some files.

With three rows of the category `food` with the amounts 0.10, 0.20 and 0.005, `expenses total FILE.csv` prints `food 0.30`. Amounts of half a cent should round up, so it should print
`food 0.31`.
