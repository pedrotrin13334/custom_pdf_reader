from __future__ import annotations

import unittest
from pathlib import Path

import pymupdf as fitz

from narrator.script_parser import parse_script

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "examples" / "example_document.pdf"
SCRIPT = ROOT / "examples" / "example_script.txt"


class ExamplePdfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = fitz.open(PDF)
        cls.script = parse_script(SCRIPT.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.doc.close()

    def test_pages_exist(self):
        self.assertEqual(self.doc.page_count, 3)

    def test_all_targets_resolve(self):
        for cue in self.script.cues:
            self.assertLessEqual(cue.page, self.doc.page_count)
            page = self.doc[cue.page - 1]
            if cue.highlight and cue.highlight.kind == "text":
                self.assertTrue(
                    page.search_for(cue.highlight.text),
                    f"text target not found: {cue.highlight.text!r}",
                )
            if cue.highlight and cue.highlight.kind == "rect":
                x0, y0, x1, y1 = cue.highlight.rect
                self.assertTrue(0 <= x0 < x1 <= 1)
                self.assertTrue(0 <= y0 < y1 <= 1)

    def test_cues_are_in_order(self):
        starts = [cue.start_seconds for cue in self.script.cues]
        self.assertEqual(starts, sorted(starts))
        self.assertGreaterEqual(len(starts), 5)

    def test_example_has_navigation_tags(self):
        tags = [cue.tag for cue in self.script.cues if cue.tag]
        self.assertEqual(
            tags, ["Introduction", "Inner planets", "Outer planets"]
        )


if __name__ == "__main__":
    unittest.main()
