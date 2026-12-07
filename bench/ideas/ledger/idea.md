# Ledger loader

A command-line program that loads bank-transaction CSV files into a local SQLite database and reports balances.

In this text `ledger` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand (`load`, `balance` or `daily`). Every option has the form `--name VALUE` and may come anywhere after the subcommand name. The database file is chosen with `--db PATH` on every subcommand (default `ledger.db` in the current directory); `load` creates it when it does not exist.

## Exit codes

| code | meaning |
|---|---|
| 0 | success |
| 2 | usage error: unknown subcommand or option, a missing required option, a file that cannot be read, a bad `--as-of`, `--from` or `--to`, or `--from` after `--to`. A message on standard error and nothing on standard output; when the cause is a file that cannot be read, the message names that file, written as it was given on the command line |
| 3 | `load`: no invalid row, but at least one conflict (below). Nothing from the file is stored |
| 4 | `load`: at least one invalid row (below). Nothing from the file is stored |

Messages for the person go to standard error. Standard output holds only what is described below.

## `ledger load FILE.csv`

FILE is a CSV file (RFC 4180: a field containing a comma or a double quote is enclosed in double quotes, and a double quote inside it is written twice). Its first line is exactly the header `txn_id,account,booked_on,amount,currency,description`. Line numbers count physical lines of the file, the header being line 1, so the first row is line 2. A line with no characters is ignored.

A row is valid when:

- `txn_id`, `account`, `booked_on`, `amount` and `currency` are not empty (an empty one is reported as `missing field`);
- `booked_on` is a real calendar date written `YYYY-MM-DD` (`2024-02-29` yes; `2023-02-29` and `2024-13-01` no);
- `amount` is a decimal number: an optional `+` or `-`, one to 15 digits, and optionally a `.` followed by one or two digits. Nothing else (no exponent, no thousands separator, no `.5`, no `5.`, no spaces);
- `currency` is one of `EUR`, `USD`, `GBP`, `BRL`, `JPY` (upper case);
- `description` may be empty.

A row with fewer fields than the header is invalid (`missing field`, for the first column that is absent). Fields are taken as they are written, without trimming.

When a file has invalid rows the program reports each of them on standard error, one line per row in file order, in the form `line <n>: <reason>`, where `<reason>` begins with one of `missing field`, `bad date`, `bad amount` or `unknown currency` (anything may follow it, after a colon). A row with several problems is reported once, for its first problem in column order. A wrong header is reported as `line 1: bad header`. Exit status 4, nothing stored.

Loading is idempotent by `txn_id`. A row whose `txn_id` is already stored (or appears earlier in the same file), and whose other fields are all equal to that transaction's, is a duplicate: it is skipped. Fields are equal when they are equal as text, except the amount, which is compared as a number (`10.5` equals `10.50`). A row whose `txn_id` is already stored (or appears earlier in the same file) with any other field different is a conflict: it is reported on standard error as `line <n>: conflict <txn_id>`, every conflict of the file is reported, and nothing from the file is stored (exit status 3). A stored transaction is never overwritten.

A file is loaded all or nothing: it is stored entirely (except its duplicates) or not at all.

On success the program prints one line, `loaded=<n> duplicates=<m>`, where `<n>` is the number of new transactions stored and `<m>` the number of duplicate rows skipped, and exits 0. A file with a header and no rows gives `loaded=0 duplicates=0`.

Money is exact: no floating point anywhere, in what is stored, summed or printed. Balances may reach any size the amounts can add up to.

The program must stay correct on a file of 200,000 rows and load it in bounded memory (it must not read the whole file into memory).

## `ledger balance [--as-of DATE] [--account A]`

Prints one line per account and currency: the account, the currency and the balance, separated by single TAB characters. Only transactions booked on or before DATE (inclusive) count; by default all of them. With `--account`, only that account is listed (an account without any transaction prints nothing). An account and currency that have transactions are listed even when their balance is zero. Lines are ordered by account, then currency, in plain byte order of the text (so `A10` comes before `A2`). With no transaction at all nothing is printed. Exit status 0.

A balance is written with exactly two decimals, a `-` in front when it is negative, no `+`, and no thousands separators: `1250.00`, `-0.05`, `0.00`.

## `ledger daily --account A --from DATE --to DATE`

`--account`, `--from` and `--to` are all required; the range includes both ends. Prints one line per day of the range and per currency, ordered by day and then currency: the day, the currency, the net movement and the balance, separated by single TAB characters. The net movement is the sum of the amounts of that account's transactions in that currency booked on that day (`0.00` for a day without any: such days are listed too). The balance is the balance of that account in that currency at the end of that day, counting every transaction booked on or before that day, including those before `--from`. The currencies listed are those of the account's transactions booked on or before `--to`; an account with none prints nothing. Amounts are written as for `balance`. Exit status 0.
