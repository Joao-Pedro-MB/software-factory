# Orders importer on Postgres

A command-line program that keeps orders in a PostgreSQL database. It migrates the schema from one version to the next without losing the data, imports CSV files of orders that may repeat or correct earlier ones (also when two imports run at the same time), and reports the orders per day.

In this text `orders` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand (`migrate`, `import` or `report`). Every option has the form `--name VALUE`.

## The database

The program takes its connection from the environment, never from its arguments: `DATABASE_URL` (a `postgresql://` URL), the standard libpq variables (`PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGSSLMODE`, ...) and, for a program on the JVM, `JDBC_DATABASE_URL` (a `jdbc:postgresql://` URL). All of them name the same database: use the ones the database driver of the program reads. The database may be empty or hold what an earlier run left in it. The program may create tables in it, and nothing else is available to it.

The server's time zone, and the time zone of the session, are not UTC and are not under the program's control: the program must give the same results whatever they are.

The schema has versions. Version 0 is a database without the program's tables.

| version | what it holds |
|---|---|
| 1 | a table `orders` with `order_id` (text, the primary key), `version` (integer), `amount_cents` (bigint) and `placed_at` (timestamp with time zone) |
| 2 | version 1, and in `orders` a `currency` (text, never null) column, whose value is `EUR` for every order that exists when the migration runs, and for every order stored later without a currency |

The current version is recorded in the database.

## Exit codes

| code | meaning |
|---|---|
| 0 | success |
| 2 | usage error: unknown subcommand or option, a missing argument, a file that cannot be read, a `--to` that is not 1 or 2. A message on standard error and nothing on standard output |
| 4 | `import`: the file has at least one invalid line (below). Nothing from the file is stored |
| 5 | the schema is not at a version the command can work with (below). Nothing is changed |
| 6 | the database cannot be reached. A message on standard error and nothing on standard output |

Messages for the person go to standard error. Standard output holds only what is described below.

## `orders migrate [--to N]`

Brings the schema to version N (1 or 2; default 2) by applying, in order, the migrations that the database has not had: version 0 to 1, then 1 to 2. Each migration is applied as a whole or not at all; the orders already stored survive migration 1 to 2 with their values and get the currency `EUR`. A database already at version N or beyond is left as it is: the program never goes back to an earlier version. Running `migrate` again is harmless. When it ends the program prints `schema version <v>`, `<v>` being the version the database is at, and exits 0.

## `orders import FILE`

FILE is a CSV file (RFC 4180: a field containing a comma or a double quote is enclosed in double quotes, a double quote inside it written twice). Its first line is the header `order_id,version,amount_cents,placed_at`, or that header followed by `,currency`. Line numbers count physical lines, the header being line 1; a line with no characters is ignored.

A row is valid when:

- none of its fields is empty (otherwise `missing field`);
- `version` is written as digits only, one to nine of them, and is at least 1 (otherwise `bad version`);
- `amount_cents` is an integer: digits only, one to 15 of them, with a leading `-` allowed (otherwise `bad amount`);
- `placed_at` is written `YYYY-MM-DDTHH:MM:SS` followed by `Z` or by an offset `+HH:MM` or `-HH:MM`, and is a real date and time (otherwise `bad timestamp`);
- `currency`, when the file has that column, is three upper-case letters `A` to `Z` (otherwise `bad currency`).

A row with several problems is reported once, for its first problem in column order. If the file has invalid rows the program prints one line `line <n>: <reason>` for each on standard error, in file order, `<reason>` beginning with the words above (anything may follow, after a colon), and exits 4. A wrong header is `line 1: bad header`. Nothing from such a file is stored.

An order is identified by its `order_id`. Importing is an upsert on the version: for each order of the file the row with the greatest `version` counts (the first of them in the file when several have that version). If the order is not stored, it is stored. If it is stored with a version lower than that row's, the stored order is replaced as a whole (version, amount, time and currency). Otherwise (an equal or a lower version: a replay or a late correction) the file's row is ignored and the stored order stays as it is. A row of a file with no `currency` column has the currency `EUR` when it is stored. The whole file is applied as one unit: a failure leaves nothing of it behind.

When it ends the program prints `imported=<a> ignored=<b>`: `<a>` the number of distinct orders of the file that were stored or replaced, `<b>` the number of other rows of the file; and exits 0.

Two `import` runs may be going at the same time on the same database, on files that overlap. Both must succeed (exit status 0), and when no two rows with the same `order_id` and the same `version` differ between the two files, the result is the one that running the two imports one after the other gives, in either order: for every order the greatest version, whichever import brought it. (What the two runs print is not specified in that case.)

The program needs schema version 1 to import a file with the four-column header and version 2 for one with a `currency` column; with a database below that, nothing is stored and the exit status is 5 (the message tells to run `migrate`).

## `orders report`

Prints one line per UTC calendar day and currency of the stored orders: `YYYY-MM-DD <orders> <sum> <currency>`, fields separated by single spaces: the day of `placed_at` converted to UTC, the number of orders of that day and currency, the sum of their `amount_cents` (an integer, negative when it is) and the currency. Lines are ordered by day and then by currency (plain byte order of the text). With no order nothing is printed. Exit status 0. It needs schema version 2; below that the exit status is 5.

The program must stay correct and finish in a few seconds with 10,000 orders in a file.
