# Inventory reconciler

A command-line program that keeps warehouse stock levels from a log of stock movements and finds what does not add up.

In this text `inventory` stands for the program as it is started; what follows it are its arguments. The first argument is the subcommand (`load`, `levels`, `anomalies` or `export`). Every option has the form `--name VALUE` and may come anywhere after the subcommand name. The movements are kept in a local SQLite database chosen with `--db PATH` on every subcommand (default `inventory.db` in the current directory); `load` creates it when it does not exist.

## Exit codes

| code | meaning |
|---|---|
| 0 | success (for `anomalies`: nothing found) |
| 1 | `anomalies` only: at least one anomaly was found |
| 2 | usage error: unknown subcommand or option, a missing argument or required option, a file that cannot be read or written, an `--as-of` that is not an instant. A message on standard error and nothing on standard output |
| 4 | `load` only: at least one invalid row (below). Nothing from the file is stored |

Messages for the person go to standard error. Standard output holds only what is described below.

## Movements

A movement has a `movement_id`, a `sku`, a `warehouse`, a `kind`, a `quantity`, an instant `occurred_at` and, for a transfer, a `transfer_ref`. Its effect on the stock level of its sku in its warehouse is:

| kind | effect |
|---|---|
| `RECEIPT` | plus `quantity` |
| `SHIPMENT` | minus `quantity` |
| `TRANSFER_OUT` | minus `quantity` |
| `TRANSFER_IN` | plus `quantity` |
| `ADJUSTMENT` | plus `quantity`, which may be negative |

The stock level of a sku in a warehouse at a given instant is the sum of the effects of its movements that occurred at or before that instant. Movements of one sku and warehouse are applied in order of instant and, for the same instant, by `movement_id` (plain byte order of the text).

An instant is written `YYYY-MM-DDTHH:MM:SS` followed by `Z` or by an offset `+HH:MM` or `-HH:MM`; it must be a real date and time. Instants are compared as instants and printed in UTC as `YYYY-MM-DDTHH:MM:SSZ` (`2024-01-01T23:00:00-05:00` is `2024-01-02T04:00:00Z`). Quantities are integers, never floating point.

## `inventory load FILE.csv`

FILE is a CSV file (RFC 4180: a field containing a comma or a double quote is enclosed in double quotes, and a double quote inside it is written twice). Its first line is exactly the header `movement_id,sku,warehouse,kind,quantity,occurred_at,transfer_ref`. Line numbers count physical lines of the file, the header being line 1, so the first row is line 2. A line with no characters is ignored.

A row is valid when:

- `movement_id`, `sku`, `warehouse`, `kind`, `quantity` and `occurred_at` are not empty (an empty one, or a row too short to have it, is reported as `missing field`);
- `kind` is one of the five kinds above, upper case (otherwise `unknown kind`);
- `quantity` is written as digits only, one to nine of them, with a leading `-` allowed for `ADJUSTMENT` alone; it is at least 1 for every kind but `ADJUSTMENT`, and not 0 for `ADJUSTMENT` (otherwise `bad quantity`);
- `occurred_at` is an instant as above (otherwise `bad instant`);
- for `TRANSFER_OUT` and `TRANSFER_IN`, `transfer_ref` is not empty (otherwise `missing field`). For the other kinds it is ignored.

When a file has invalid rows the program reports each of them on standard error, one line per row in file order, in the form `line <n>: <reason>`, where `<reason>` begins with `missing field`, `unknown kind`, `bad quantity` or `bad instant` (anything may follow it, after a colon). A row with several problems is reported once, for its first problem in column order. A wrong header is reported as `line 1: bad header`. Exit status 4, nothing stored.

Loading is idempotent by `movement_id`: a row whose `movement_id` is already stored, or appears earlier in the same file, is a duplicate and is skipped whatever its other fields are (the movement first stored stays as it is). A file is loaded all or nothing: it is stored entirely (except its duplicates) or not at all.

On success the program prints one line, `loaded=<n> duplicates=<m>`, `<n>` being the number of new movements stored and `<m>` the number of duplicate rows skipped, and exits 0.

The program must stay correct on a file of 500,000 movements, and load it without holding them all in memory.

On a file of 50,000 movements each command (`load`, `levels`, `anomalies`) takes a few seconds at most, the start of the program included.

## `inventory levels [--as-of INSTANT]`

Prints the stock level of every sku and warehouse as of INSTANT (inclusive; by default, counting all movements), one line per pair: `<sku>`, `<warehouse>` and `<quantity>` separated by single TAB characters, the quantity an integer (negative if the stock is below zero). Every pair that has at least one movement at or before INSTANT is listed, including those at level 0. Lines are ordered by sku, then warehouse, in plain byte order of the text. INSTANT is written like `occurred_at`; anything else is a usage error. With no movement at all nothing is printed. Exit status 0.

## `inventory anomalies`

Prints one line per anomaly, fields separated by single TAB characters, the kind of the anomaly first. There are three kinds, printed in this order, and the lines of one kind are ordered by their fields from left to right (text in plain byte order, quantities as numbers, instants chronologically):

1. `NEGATIVE_STOCK <sku> <warehouse> <instant> <movement_id> <level>`: a movement after which the stock level of its sku in its warehouse is below zero while it was zero or more just before it (movements applied in the order given above). `<level>` is the level after the movement. A movement that leaves a level that is already negative lower is not reported again; a level that recovers to zero or more and falls again is reported again.
2. `UNMATCHED_TRANSFER_OUT <transfer_ref> <sku> <quantity> <movement_id>` and `UNMATCHED_TRANSFER_IN <transfer_ref> <sku> <quantity> <movement_id>` (two kinds, in this order): a transfer movement with no counterpart. Transfer movements are grouped by `transfer_ref`, `sku` and `quantity` (an out and an in with different skus or quantities do not match). In each group the `TRANSFER_OUT` movements and the `TRANSFER_IN` movements are each sorted by instant and then `movement_id`, and the first out is matched with the first in, the second with the second, and so on; the movements left over, which are the later ones, are the unmatched ones.
3. `SAME_WAREHOUSE_TRANSFER <transfer_ref> <sku> <quantity> <warehouse>`: a matched pair (as above) whose two movements are in the same warehouse. The pair is also matched, so it is not reported as unmatched.

Exit status 1 when at least one line is printed, 0 (and nothing printed) otherwise.

## `inventory export --out FILE.csv`

Writes the current stock levels (all movements) as a CSV file: the header `sku,warehouse,quantity`, then one line per sku and warehouse in the order and with the content of `levels`, a field that contains a comma or a double quote being enclosed in double quotes, a double quote inside it written twice. Lines end with a line feed. The file is created or replaced. Nothing is printed on standard output; exit status 0.
