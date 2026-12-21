"""Filtering and ordering of notes for the list command."""

SORT_KEYS = ("id", "title", "priority", "created")


def filter_notes(notes, tag=None, contains=None, min_priority=None):
    """Keep the notes matching every given condition.

    ``contains`` is a case-insensitive substring looked for in the title and
    the body; ``tag`` must equal one of the note's tags (already lower-case).
    """
    result = []
    needle = contains.lower() if contains else None
    for note in notes:
        if tag is not None and tag not in note.tags:
            continue
        if needle is not None and needle not in (note.title + "\n" + note.body).lower():
            continue
        if min_priority is not None and note.priority < min_priority:
            continue
        result.append(note)
    return result


def _key(name):
    if name == "title":
        return lambda n: (n.title.lower(), n.id)
    if name == "priority":
        return lambda n: (n.priority, n.id)
    if name == "created":
        return lambda n: (n.created, n.id)
    return lambda n: n.id


def sort_notes(notes, key="id", reverse=False):
    if key not in SORT_KEYS:
        raise ValueError("unknown sort key %r" % key)
    return sorted(notes, key=_key(key), reverse=reverse)
