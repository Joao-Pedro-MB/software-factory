"""The note record and the rules its fields must obey."""
from dataclasses import dataclass, field

PRIORITY_MIN = 1
PRIORITY_MAX = 5
PRIORITY_DEFAULT = 3


class NoteError(Exception):
    """A failure the user should see; the CLI prints it after "error: "."""


def normalise_tag(raw):
    """Tags are stored lower-case, without surrounding blanks."""
    tag = raw.strip().lower()
    if not tag:
        raise NoteError("empty tag")
    if any(ch.isspace() or ch == "," for ch in tag):
        raise NoteError("invalid tag %r: no spaces or commas" % raw)
    return tag


def check_priority(value):
    message = "priority must be an integer from %d to %d" % (PRIORITY_MIN, PRIORITY_MAX)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise NoteError(message)
    if not PRIORITY_MIN <= number <= PRIORITY_MAX:
        raise NoteError(message)
    return number


def check_title(raw):
    title = raw.strip()
    if not title:
        raise NoteError("title must not be empty")
    return title


@dataclass
class Note:
    id: int
    title: str
    body: str = ""
    tags: list = field(default_factory=list)
    priority: int = PRIORITY_DEFAULT
    created: str = ""

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "tags": list(self.tags),
            "priority": self.priority,
            "created": self.created,
        }

    @classmethod
    def from_dict(cls, data):
        try:
            return cls(
                id=int(data["id"]),
                title=str(data["title"]),
                body=str(data.get("body", "")),
                tags=[str(t) for t in data.get("tags", [])],
                priority=int(data.get("priority", PRIORITY_DEFAULT)),
                created=str(data.get("created", "")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise NoteError("malformed note record: %s" % exc)

    def add_tag(self, raw):
        """Add a tag; return False when the note already had it."""
        tag = normalise_tag(raw)
        if tag in self.tags:
            return False
        self.tags.append(tag)
        return True

    def remove_tag(self, raw):
        """Remove a tag; return False when the note did not have it."""
        tag = normalise_tag(raw)
        if tag not in self.tags:
            return False
        self.tags.remove(tag)
        return True
