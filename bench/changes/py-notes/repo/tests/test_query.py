import unittest

from notes.model import Note
from notes.query import filter_notes, sort_notes

NOTES = [
    Note(1, "Buy milk", "two litres", ["home", "shop"], 2, "2024-01-03"),
    Note(2, "call Bob", "about the roof", ["work"], 5, "2024-01-01"),
    Note(3, "Annual report", "", ["work", "shop"], 3, "2024-01-02"),
]


class FilterTest(unittest.TestCase):
    def ids(self, notes):
        return [n.id for n in notes]

    def test_no_conditions(self):
        self.assertEqual(self.ids(filter_notes(NOTES)), [1, 2, 3])

    def test_by_tag(self):
        self.assertEqual(self.ids(filter_notes(NOTES, tag="shop")), [1, 3])

    def test_contains_is_case_insensitive(self):
        self.assertEqual(self.ids(filter_notes(NOTES, contains="BOB")), [2])

    def test_contains_searches_body(self):
        self.assertEqual(self.ids(filter_notes(NOTES, contains="litres")), [1])

    def test_min_priority(self):
        self.assertEqual(self.ids(filter_notes(NOTES, min_priority=3)), [2, 3])

    def test_conditions_combine(self):
        self.assertEqual(self.ids(filter_notes(NOTES, tag="work", min_priority=4)), [2])


class SortTest(unittest.TestCase):
    def ids(self, **kw):
        return [n.id for n in sort_notes(NOTES, **kw)]

    def test_default_is_id(self):
        self.assertEqual(self.ids(), [1, 2, 3])

    def test_by_title_ignores_case(self):
        self.assertEqual(self.ids(key="title"), [3, 1, 2])

    def test_by_priority(self):
        self.assertEqual(self.ids(key="priority"), [1, 3, 2])

    def test_by_created(self):
        self.assertEqual(self.ids(key="created"), [2, 3, 1])

    def test_reverse(self):
        self.assertEqual(self.ids(key="priority", reverse=True), [2, 3, 1])

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            sort_notes(NOTES, key="nope")
