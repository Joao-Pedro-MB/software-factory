"""Turning notes into the text the commands print."""


def format_line(note):
    """One line per note, as used by ``list``."""
    line = "#%-4d p%d  %s" % (note.id, note.priority, note.title)
    if note.tags:
        line += "  [%s]" % ",".join(note.tags)
    return line


def format_detail(note):
    """The block printed by ``show``."""
    lines = [
        "#%d %s" % (note.id, note.title),
        "priority: %d" % note.priority,
        "created: %s" % (note.created or "unknown"),
        "tags: %s" % (", ".join(note.tags) if note.tags else "(none)"),
    ]
    if note.body:
        lines.append("---")
        lines.append(note.body)
    return "\n".join(lines)
