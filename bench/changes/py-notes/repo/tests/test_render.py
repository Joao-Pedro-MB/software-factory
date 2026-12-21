import unittest

from notes.model import Note
from notes.render import format_detail, format_line


class RenderTest(unittest.TestCase):
    def test_line_without_tags(self):
        self.assertEqual(format_line(Note(7, "Plain", priority=3)), "#7    p3  Plain")

    def test_line_with_tags(self):
        line = format_line(Note(1, "T", tags=["a", "b"], priority=1))
        self.assertEqual(line, "#1    p1  T  [a,b]")

    def test_detail_with_body(self):
        note = Note(2, "T", "line one", ["x"], 4, "2024-02-02")
        self.assertEqual(
            format_detail(note),
            "#2 T\npriority: 4\ncreated: 2024-02-02\ntags: x\n---\nline one",
        )

    def test_detail_without_body_or_tags(self):
        text = format_detail(Note(3, "T", created="2024-02-02"))
        self.assertTrue(text.endswith("tags: (none)"))
