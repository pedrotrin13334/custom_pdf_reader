from __future__ import annotations

import unittest

from narrator.models import Highlight
from narrator.script_parser import ScriptError, parse_script


class ParserTests(unittest.TestCase):
    def test_basic_cue_and_highlight(self):
        script = parse_script(
            '[00:00] [page 1] [text: "Our Solar System"] Welcome to the tour.'
        )
        self.assertEqual(len(script.cues), 1)
        cue = script.cues[0]
        self.assertEqual(cue.page, 1)
        self.assertEqual(cue.start_seconds, 0)
        self.assertEqual(cue.highlight, Highlight(kind="text", text="Our Solar System"))
        self.assertEqual(cue.segments[0].text, "Welcome to the tour.")

    def test_page_inheritance_and_bare_timestamp(self):
        script = parse_script(
            "[00:03] [page 2] First line.\n"
            "00:09 A second cue inherits the page.\n"
            "A continuation of the second cue."
        )
        self.assertEqual([cue.page for cue in script.cues], [2, 2])
        self.assertEqual(
            script.cues[1].segments[0].text,
            "A second cue inherits the page. A continuation of the second cue.",
        )

    def test_rect_image_box_and_whole_page(self):
        script = parse_script(
            "[0:00] [page 1] [rect: 0.1 0.2 0.8 0.9] One.\n"
            "[0:01] [image: 0.2, 0.3, 0.9, 0.7] Two.\n"
            "[0:02] [box: 20 30 200 300] Three.\n"
            "[0:03] [rect: 10 20 80 60] Four.\n"
            "[0:04] [whole page] Five.\n"
            "[0:05] [none] Six."
        )
        self.assertEqual(script.cues[0].highlight.kind, "rect")
        self.assertEqual(script.cues[0].highlight.rect, (0.1, 0.2, 0.8, 0.9))
        self.assertTrue(script.cues[0].highlight.normalized)
        self.assertEqual(script.cues[1].highlight.kind, "rect")
        self.assertEqual(script.cues[2].highlight.rect, (20.0, 30.0, 200.0, 300.0))
        self.assertFalse(script.cues[2].highlight.normalized)
        self.assertEqual(script.cues[3].highlight.rect, (0.1, 0.2, 0.8, 0.6))
        self.assertTrue(script.cues[3].highlight.normalized)
        self.assertEqual(script.cues[4].highlight.kind, "page")
        self.assertIsNone(script.cues[5].highlight)

    def test_inline_pauses_and_paragraph_pause(self):
        script = parse_script(
            "[00:00] [page 1] First sentence. {pause: 0.6} Second sentence.\n\n"
            "A new paragraph."
        )
        segments = script.cues[0].segments
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[0].pause_after, 0.6)
        self.assertGreater(segments[1].pause_after, 0.4)
        self.assertEqual(segments[2].text, "A new paragraph.")

    def test_millisecond_pause(self):
        script = parse_script(
            "[00:00] [page 1] Wait {pause: 500ms} and continue."
        )
        segments = script.cues[0].segments
        self.assertEqual(segments[0].pause_after, 0.5)

    def test_post_cue_pause(self):
        script = parse_script("[00:00] [page 1] [pause: 1.25] Hello.")
        self.assertEqual(script.cues[0].post_pause, 1.25)
        self.assertEqual(script.cues[0].segments[0].text, "Hello.")

    def test_comments_are_ignored(self):
        script = parse_script(
            "# heading comment\n"
            "[00:00] [page 1] Hello.\n"
            "  # a comment inside a cue\n"
            "[00:02] World."
        )
        self.assertEqual(len(script.cues), 2)
        self.assertEqual(script.cues[0].segments[0].text, "Hello.")

    def test_srt_style_range_is_accepted_for_its_start(self):
        script = parse_script(
            "[00:00:01,500 --> 00:00:04,000] [page 1] A timed cue."
        )
        self.assertEqual(script.cues[0].start_seconds, 1.5)

    def test_requires_page_on_first_cue(self):
        with self.assertRaises(ScriptError) as context:
            parse_script("[00:00] Hello.")
        self.assertIn("page", str(context.exception))

    def test_rejects_bad_rect(self):
        with self.assertRaises(ScriptError):
            parse_script("[00:00] [page 1] [rect: 0.8 0.2 0.1 0.9] Hello.")
        with self.assertRaises(ScriptError):
            parse_script("[00:00] [page 1] [rect: 0.1 0.2 200 0.9] Hello.")

    def test_rejects_backwards_timestamps(self):
        with self.assertRaises(ScriptError) as context:
            parse_script(
                "[00:10] [page 1] First.\n"
                "[00:05] Second."
            )
        self.assertIn("backwards", str(context.exception))

    def test_rejects_two_highlights(self):
        with self.assertRaises(ScriptError):
            parse_script(
                '[00:00] [page 1] [text: "foo"] [rect: .1 .1 .2 .2] Hello.'
            )

    def test_rejects_missing_narration(self):
        with self.assertRaises(ScriptError):
            parse_script("[00:00] [page 1] [text: \"foo\"]")

    def test_quoted_highlight_can_contain_bracket(self):
        script = parse_script(
            '[00:00] [page 1] [text: "Revenue [2025]"] Numbers grew.'
        )
        self.assertEqual(script.cues[0].highlight.text, "Revenue [2025]")

    def test_p_page_directive(self):
        script = parse_script("[00:00] [p3] Hello.")
        self.assertEqual(script.cues[0].page, 3)

    def test_tag_directive(self):
        script = parse_script(
            '[00:00] [page 1] [tag: "Chapter one"] Hello.\n'
            "[00:04] [page 1] [tag: Inner planets] A second section.\n"
            "[00:08] [page 1] No tag here."
        )
        self.assertEqual(script.cues[0].tag, "Chapter one")
        self.assertEqual(script.cues[1].tag, "Inner planets")
        self.assertIsNone(script.cues[2].tag)

    def test_rejects_two_tags(self):
        with self.assertRaises(ScriptError) as context:
            parse_script(
                "[00:00] [page 1] [tag: One] [tag: Two] Hello."
            )
        self.assertIn("one tag", str(context.exception))

    def test_rejects_empty_tag(self):
        with self.assertRaises(ScriptError):
            parse_script("[00:00] [page 1] [tag] Hello.")


if __name__ == "__main__":
    unittest.main()
