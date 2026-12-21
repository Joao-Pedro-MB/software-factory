"""Argument parsing and the command implementations."""
import argparse
import sys

from . import __version__
from .clock import today
from .model import (
    PRIORITY_DEFAULT,
    NoteError,
    check_priority,
    check_title,
    normalise_tag,
)
from .query import SORT_KEYS, filter_notes, sort_notes
from .render import format_detail, format_line
from .store import Store
from .export import write_csv


def _say(text=""):
    sys.stdout.write(text + "\n")


def cmd_add(args, store):
    tags = []
    for raw in args.tag or []:
        tag = normalise_tag(raw)
        if tag not in tags:
            tags.append(tag)
    note = store.add(
        title=check_title(args.title),
        body=args.body or "",
        tags=tags,
        priority=check_priority(args.priority),
        created=today(),
    )
    store.save()
    _say("added #%d" % note.id)


def cmd_list(args, store):
    tag = normalise_tag(args.tag) if args.tag else None
    min_priority = check_priority(args.min_priority) if args.min_priority else None
    notes = filter_notes(
        store.all(), tag=tag, contains=args.contains, min_priority=min_priority
    )
    notes = sort_notes(notes, key=args.sort, reverse=args.reverse)
    if not notes:
        _say("(no notes)")
        return
    for note in notes:
        _say(format_line(note))


def cmd_show(args, store):
    _say(format_detail(store.get(args.id)))


def cmd_edit(args, store):
    note = store.get(args.id)
    if args.title is None and args.body is None and args.priority is None:
        raise NoteError("nothing to edit: give --title, --body or --priority")
    if args.title is not None:
        note.title = check_title(args.title)
    if args.body is not None:
        note.body = args.body
    if args.priority is not None:
        note.priority = check_priority(args.priority)
    store.save()
    _say("edited #%d" % note.id)


def cmd_delete(args, store):
    note = store.remove(args.id)
    store.save()
    _say("deleted #%d" % note.id)


def cmd_tag(args, store):
    note = store.get(args.id)
    if args.remove:
        if not note.remove_tag(args.tag):
            raise NoteError("note #%d does not have tag %s" % (note.id, normalise_tag(args.tag)))
        store.save()
        _say("untagged #%d from %s" % (note.id, normalise_tag(args.tag)))
        return
    if note.add_tag(args.tag):
        store.save()
        _say("tagged #%d with %s" % (note.id, normalise_tag(args.tag)))
    else:
        _say("#%d already has tag %s" % (note.id, normalise_tag(args.tag)))


def cmd_export(args, store):
    notes = sort_notes(store.all(), key="id")
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8", newline="") as fh:
                write_csv(notes, fh)
        except OSError as exc:
            raise NoteError("cannot write %s: %s" % (args.out, exc))
        _say("exported %d notes to %s" % (len(notes), args.out))
    else:
        write_csv(notes, sys.stdout)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="notes", description="Keep short notes in a JSON file."
    )
    parser.add_argument("--version", action="version", version="notes " + __version__)
    parser.add_argument(
        "--db", default="notes.json", help="database file (default: notes.json)"
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    p = sub.add_parser("add", help="add a note")
    p.add_argument("title")
    p.add_argument("--body")
    p.add_argument("--tag", action="append", help="may be repeated")
    p.add_argument("--priority", default=PRIORITY_DEFAULT)
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="list notes")
    p.add_argument("--tag")
    p.add_argument("--contains", help="case-insensitive text in title or body")
    p.add_argument("--min-priority")
    p.add_argument("--sort", choices=SORT_KEYS, default="id")
    p.add_argument("--reverse", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="show one note")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("edit", help="change a note")
    p.add_argument("id", type=int)
    p.add_argument("--title")
    p.add_argument("--body")
    p.add_argument("--priority")
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser("delete", help="delete a note")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("tag", help="add or remove a tag")
    p.add_argument("id", type=int)
    p.add_argument("tag")
    p.add_argument("--remove", action="store_true")
    p.set_defaults(func=cmd_tag)

    p = sub.add_parser("export", help="export all notes as CSV")
    p.add_argument("--out", help="write to this file instead of stdout")
    p.set_defaults(func=cmd_export)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        store = Store(args.db).load()
        args.func(args, store)
    except NoteError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1
    return 0
