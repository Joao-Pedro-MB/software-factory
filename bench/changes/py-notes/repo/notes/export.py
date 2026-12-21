"""CSV export."""
import csv

COLUMNS = ("id", "title", "body", "tags", "priority", "created")


def rows(notes):
    """Yield one list of strings per note; tags are joined with ';'."""
    for note in notes:
        yield [
            str(note.id),
            note.title,
            note.body,
            ";".join(note.tags),
            str(note.priority),
            note.created,
        ]


def write_csv(notes, fh):
    writer = csv.writer(fh, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(rows(notes))
