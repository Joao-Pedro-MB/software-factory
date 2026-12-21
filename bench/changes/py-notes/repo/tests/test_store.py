import json
import os
import tempfile
import unittest

from notes.model import NoteError
from notes.store import Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = os.path.join(self._dir.name, "n.json")

    def test_missing_file_is_empty(self):
        self.assertEqual(Store(self.path).load().all(), [])

    def test_first_id_is_one(self):
        store = Store(self.path).load()
        note = store.add("a", "", [], 3, "2024-01-01")
        self.assertEqual(note.id, 1)

    def test_ids_increase(self):
        store = Store(self.path).load()
        ids = [store.add(t, "", [], 3, "d").id for t in "abc"]
        self.assertEqual(ids, [1, 2, 3])

    def test_save_and_reload(self):
        store = Store(self.path).load()
        store.add("héllo", "body", ["x"], 2, "2024-01-01")
        store.save()
        again = Store(self.path).load()
        self.assertEqual(again.get(1).title, "héllo")
        self.assertEqual(again.get(1).tags, ["x"])

    def test_file_format(self):
        store = Store(self.path).load()
        store.add("a", "", [], 3, "d")
        store.save()
        with open(self.path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["notes"][0]["title"], "a")

    def test_no_temp_files_left(self):
        store = Store(self.path).load()
        store.save()
        self.assertEqual(os.listdir(self._dir.name), ["n.json"])

    def test_get_unknown(self):
        with self.assertRaises(NoteError):
            Store(self.path).load().get(9)

    def test_remove_last_then_add_reuses_id(self):
        store = Store(self.path).load()
        store.add("a", "", [], 3, "d")
        store.add("b", "", [], 3, "d")
        store.remove(2)
        self.assertEqual(store.add("c", "", [], 3, "d").id, 2)

    def test_corrupt_file(self):
        with open(self.path, "w") as fh:
            fh.write("{not json")
        with self.assertRaises(NoteError):
            Store(self.path).load()

    def test_wrong_shape(self):
        with open(self.path, "w") as fh:
            fh.write("[]")
        with self.assertRaises(NoteError):
            Store(self.path).load()
