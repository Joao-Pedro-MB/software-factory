import unittest

from notes.model import Note, NoteError, check_priority, check_title, normalise_tag


class NormaliseTagTest(unittest.TestCase):
    def test_lowercases_and_strips(self):
        self.assertEqual(normalise_tag("  Home "), "home")

    def test_rejects_empty(self):
        with self.assertRaises(NoteError):
            normalise_tag("   ")

    def test_rejects_inner_space(self):
        with self.assertRaises(NoteError):
            normalise_tag("two words")

    def test_rejects_comma(self):
        with self.assertRaises(NoteError):
            normalise_tag("a,b")


class PriorityTest(unittest.TestCase):
    def test_accepts_range(self):
        self.assertEqual([check_priority(n) for n in (1, "3", 5)], [1, 3, 5])

    def test_rejects_out_of_range(self):
        for bad in (0, 6, -1):
            with self.assertRaises(NoteError):
                check_priority(bad)

    def test_rejects_text(self):
        with self.assertRaises(NoteError):
            check_priority("high")


class TitleTest(unittest.TestCase):
    def test_strips(self):
        self.assertEqual(check_title("  hi  "), "hi")

    def test_rejects_blank(self):
        with self.assertRaises(NoteError):
            check_title("  ")


class NoteTest(unittest.TestCase):
    def test_round_trip(self):
        note = Note(id=4, title="t", body="b", tags=["x"], priority=2, created="2024-01-01")
        self.assertEqual(Note.from_dict(note.to_dict()), note)

    def test_from_dict_defaults(self):
        note = Note.from_dict({"id": 1, "title": "t"})
        self.assertEqual((note.body, note.tags, note.priority), ("", [], 3))

    def test_from_dict_missing_title(self):
        with self.assertRaises(NoteError):
            Note.from_dict({"id": 1})

    def test_add_and_remove_tag(self):
        note = Note(id=1, title="t")
        self.assertTrue(note.add_tag("A"))
        self.assertFalse(note.add_tag("a"))
        self.assertTrue(note.remove_tag("a"))
        self.assertFalse(note.remove_tag("a"))
