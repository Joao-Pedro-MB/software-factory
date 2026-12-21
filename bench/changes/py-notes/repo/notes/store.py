"""Reading and writing the JSON database file."""
import json
import os
import tempfile

from .model import Note, NoteError

FORMAT_VERSION = 1


class Store:
    def __init__(self, path):
        self.path = path
        self.notes = []
        self._loaded = False

    # -- persistence -------------------------------------------------

    def load(self):
        """Read the file. A missing file is an empty database."""
        self._loaded = True
        if not os.path.exists(self.path):
            self.notes = []
            return self
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise NoteError("cannot read %s: %s" % (self.path, exc))
        if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
            raise NoteError("cannot read %s: not a notes database" % self.path)
        self.notes = [Note.from_dict(item) for item in data["notes"]]
        return self

    def save(self):
        """Write the file atomically so a crash never leaves half a database."""
        payload = {"version": FORMAT_VERSION, "notes": [n.to_dict() for n in self.notes]}
        directory = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(prefix=".notes-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    # -- queries and changes -----------------------------------------

    def all(self):
        return list(self.notes)

    def get(self, note_id):
        for note in self.notes:
            if note.id == note_id:
                return note
        raise NoteError("no note with id %d" % note_id)

    def next_id(self):
        return len(self.notes) + 1

    def add(self, title, body, tags, priority, created):
        note = Note(
            id=self.next_id(),
            title=title,
            body=body,
            tags=list(tags),
            priority=priority,
            created=created,
        )
        self.notes.append(note)
        return note

    def remove(self, note_id):
        note = self.get(note_id)
        self.notes.remove(note)
        return note
