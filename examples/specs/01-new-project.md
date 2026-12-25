# Expense totals

A command-line program in Python that adds up expenses from a CSV file.

`expenses total FILE.csv` prints one line for each category, `<category> <total>`, sorted by category, with two decimals. The file has the header `date,category,amount`.

Given this file:

    date,category,amount
    2026-01-03,food,12.50
    2026-01-04,travel,80.00
    2026-01-09,food,7.25

it prints:

    food 19.75
    travel 80.00

- `--month 2026-01` counts only that month.
- A file that does not exist, or a row whose amount is not a number, prints a message on standard error that names the file or the line number, prints nothing on standard output, and exits with 2.
- An empty file with only the header prints nothing and exits with 0.

Not wanted: a database, colours, other currencies.
