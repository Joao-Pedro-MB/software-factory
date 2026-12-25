---
kind: feature
repo: ~/code/expenses
---
Add `--format json` to the `total` command.

`expenses total FILE.csv --format json` prints one JSON object on one line, category to total, with the totals as strings of two decimals and the keys sorted:
`{"food": "19.75", "travel": "80.00"}`. Without the option, or with `--format text`, the output stays exactly as it is. Another value is refused with exit code 2.
