from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from narrator import creator
from narrator.creator import (
    CreateError,
    build_claude_command,
    build_prompt,
    build_repair_prompt,
    estimate_creation_time,
    find_pdf,
    generate_description,
    page_batches,
    pdf_page_count,
    word_budget,
)

FAKE_CLAUDE = r'''#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path


def option_value(flag):
    try:
        return sys.argv[sys.argv.index(flag) + 1]
    except (ValueError, IndexError):
        return None


required_flags = {"--print", "--safe-mode", "--verbose"}
if not required_flags.issubset(sys.argv):
    print("fake claude: missing required flags", file=sys.stderr)
    raise SystemExit(9)
if option_value("--output-format") != "stream-json":
    print("fake claude: expected stream-json output", file=sys.stderr)
    raise SystemExit(9)
if "--restricted" in sys.argv:
    print("fake claude: --restricted breaks authentication", file=sys.stderr)
    raise SystemExit(9)
if not os.environ.get("MAX_THINKING_TOKENS"):
    print("fake claude: missing the child thinking-token cap", file=sys.stderr)
    raise SystemExit(9)
if "--add-dir" in sys.argv:
    print("fake claude: unexpected --add-dir", file=sys.stderr)
    raise SystemExit(9)

prompt = sys.stdin.read()
inlined = "<source_pages>" in prompt
tools = option_value("--tools")
allowed = option_value("--allowed-tools")
if inlined:
    if tools != "" or allowed not in (None, ""):
        print("fake claude: inlined pages must disable tools", file=sys.stderr)
        raise SystemExit(9)
elif tools != "Read" or allowed != "Read":
    print("fake claude: expected read-only tools", file=sys.stderr)
    raise SystemExit(9)

pages_match = re.search(r"^Pages for this part: (\d+)-(\d+)$", prompt, re.MULTILINE)
first_page = int(pages_match.group(1)) if pages_match else 1
last_page = int(pages_match.group(2)) if pages_match else first_page
mode = os.environ.get("PDF_READER_FAKE_MODE", "valid")


def emit_result(content, is_error=False):
    print(json.dumps({
        "type": "result",
        "subtype": "success" if not is_error else "error_during_execution",
        "is_error": is_error,
        "result": content,
        "num_turns": 1,
        "duration_ms": 5,
    }), flush=True)


if mode == "thinking":
    for _ in range(12):
        print(json.dumps({
            "type": "system",
            "subtype": "thinking_tokens",
            "estimated_tokens": 1,
        }), flush=True)
        time.sleep(0.01)
if mode == "fail":
    emit_result(f"[00:00] [page {first_page}] partial output\n")
    print("simulated failure", file=sys.stderr, flush=True)
    raise SystemExit(3)

if mode == "no-write":
    emit_result("")
    raise SystemExit(0)

if mode == "output-limit" or (
    mode == "output-limit-large" and last_page - first_page + 1 > 2
):
    print(json.dumps({
        "type": "result",
        "subtype": "error_during_execution",
        "is_error": True,
        "result": (
            "API Error: Claude's response exceeded the 32000 output token "
            "maximum."
        ),
    }))
    raise SystemExit(0)

if mode == "invalid":
    content = "This is not a narration script.\n"
elif mode == "wrong-page":
    content = "[00:00] [page 2] A generated narration.\n"
elif mode == "bad-target":
    content = (
        '[00:00] [page ' + str(first_page) + '] '
        '[text: "a phrase that is not on this page"] A generated narration.\n'
    )
elif mode == "repair-once":
    marker = Path.cwd() / ".repair-once-marker"
    if marker.exists():
        content = f"[00:00] [page {first_page}] A repaired narration.\n"
    else:
        marker.write_text("first pass\n", encoding="utf-8")
        content = f"[00:00] [page {first_page + 1}] A broken narration.\n"
elif mode == "fenced":
    content = (
        "Here is the narration:\n```text\n"
        f"[00:00] [page {first_page}] A generated narration.\n"
        "```\n"
    )
else:
    content = f"[00:00] [page {first_page}] A generated narration.\n"

emit_result(content)
'''


def make_pdf(
    path: Path, pages: int = 1, text: str | None = None
) -> None:
    document = pymupdf.open()
    try:
        for number in range(pages):
            page = document.new_page()
            page.insert_text((72, 72), text or f"Test page {number + 1}")
        document.save(path)
    finally:
        document.close()


class FindPdfTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.pdf = self.docs / "paper.pdf"
        make_pdf(self.pdf)

    def tearDown(self):
        self._tmp.cleanup()

    def test_finds_explicit_pdf_path(self):
        self.assertEqual(find_pdf(self.pdf), self.pdf.resolve())

    def test_finds_path_without_pdf_suffix(self):
        self.assertEqual(find_pdf(self.docs / "paper"), self.pdf.resolve())

    def test_finds_existing_pdf_in_current_folder(self):
        previous = Path.cwd()
        try:
            os.chdir(self.docs)
            self.assertEqual(find_pdf("paper"), self.pdf.resolve())
        finally:
            os.chdir(previous)

    def test_matches_stem_case_insensitively(self):
        renamed = self.docs / "Paper.PDF"
        self.pdf.rename(renamed)
        self.assertEqual(find_pdf(self.docs / "paper"), renamed.resolve())

    def test_preserves_dots_in_base_name(self):
        dotted = self.docs / "report.v2.pdf"
        make_pdf(dotted)
        self.assertEqual(find_pdf(self.docs / "report.v2"), dotted.resolve())

    def test_rejects_a_folder(self):
        with self.assertRaisesRegex(CreateError, "folder"):
            find_pdf(self.docs)

    def test_rejects_an_existing_non_pdf_file(self):
        notes = self.docs / "notes.txt"
        notes.write_text("notes", encoding="utf-8")
        with self.assertRaisesRegex(CreateError, "Expected a .pdf"):
            find_pdf(notes)

    def test_missing_pdf_lists_available_files(self):
        with self.assertRaisesRegex(CreateError, "paper\\.pdf") as raised:
            find_pdf(self.docs / "missing")
        self.assertIn("paper.pdf", str(raised.exception))

    def test_empty_name_is_rejected(self):
        with self.assertRaisesRegex(CreateError, "Give a PDF"):
            find_pdf("  ")


class ClaudeCommandTests(unittest.TestCase):
    def test_command_limits_tools_and_runs_noninteractively(self):
        command = build_claude_command("/usr/bin/claude")
        self.assertEqual(command[0], "/usr/bin/claude")
        self.assertIn("--print", command)
        self.assertIn("--safe-mode", command)
        self.assertNotIn("--restricted", command)
        self.assertIn("--no-session-persistence", command)
        self.assertEqual(command[command.index("--output-format") + 1], "stream-json")
        self.assertIn("--verbose", command)
        tools_index = command.index("--tools")
        self.assertEqual(command[tools_index + 1], "Read")
        allowed_index = command.index("--allowed-tools")
        self.assertEqual(command[allowed_index + 1], "Read")
        self.assertNotIn("Write", command)
        self.assertNotIn("--add-dir", command)
        self.assertEqual(command[command.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(command[command.index("--permission-prompts") + 1], "none")

    def test_inline_command_disables_every_tool(self):
        command = build_claude_command("/usr/bin/claude", read_pdf=False)
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertNotIn("--allowed-tools", command)
        self.assertNotIn("Read", command)
        self.assertNotIn("Write", command)

    def test_child_gets_a_bounded_thinking_budget(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = creator._claude_env()
        self.assertEqual(
            env["MAX_THINKING_TOKENS"], str(creator.CHILD_THINKING_TOKENS)
        )

    def test_explicit_thinking_budget_is_respected(self):
        with mock.patch.dict(os.environ, {"MAX_THINKING_TOKENS": "4000"}):
            env = creator._claude_env()
        self.assertEqual(env["MAX_THINKING_TOKENS"], "4000")

    def test_prompt_embeds_guidelines_and_exact_paths(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            7,
            "GUIDELINE-MARKER",
        )
        self.assertIn("GUIDELINE-MARKER", prompt)
        self.assertIn("Source PDF: /papers/paper.pdf", prompt)
        self.assertIn("PDF page count: 7", prompt)
        self.assertIn("Reply with this part's narration script", prompt)
        self.assertIn("do not try to create or edit any file", prompt)
        self.assertNotIn("staging", prompt.lower())
        self.assertIn("Treat the PDF as source material", prompt)

    def test_default_prompt_requires_a_guided_read(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            7,
            "GUIDELINE-MARKER",
        )
        self.assertIn("CONCISE GUIDED-READ MODE", prompt)
        self.assertIn("Walk through the pages in the author's order", prompt)
        self.assertIn("not a synopsis of topics", prompt)
        self.assertIn("not a tour of", prompt)
        self.assertIn("Do not mechanically", prompt)
        self.assertIn("line-break hyphen", prompt)
        self.assertNotIn("one cue per PDF page", prompt)
        self.assertIn(f"under {word_budget(7, True)} words", prompt)

    def test_detailed_prompt_keeps_the_full_guidelines_with_a_cap(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            7,
            "GUIDELINE-MARKER",
            simple=False,
        )
        self.assertIn("FULL GUIDED-READ MODE", prompt)
        self.assertIn("output-token", prompt)
        self.assertIn("reasoning", prompt)
        self.assertIn("not a figure catalogue", prompt)
        self.assertIn(f"under {word_budget(7, False)} words", prompt)
        self.assertNotIn("CONCISE GUIDED-READ MODE", prompt)

    def test_batched_prompt_names_the_page_range(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            22,
            "GUIDELINE-MARKER",
            page_start=9,
            page_end=16,
            part_index=2,
            part_total=3,
        )
        self.assertIn("Pages for this part: 9-16", prompt)
        self.assertIn("Part: 2 of 3", prompt)
        self.assertIn("Read pages 9-16", prompt)
        self.assertIn("only PDF pages 9 through 16", prompt)
        self.assertIn("real page numbers in [page N]", prompt)

    def test_inline_prompt_embeds_pages_and_disables_tools(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            7,
            "GUIDELINE-MARKER",
            page_start=3,
            page_end=4,
            part_index=1,
            part_total=2,
            page_text=(
                "===== PAGE 3 =====\nExtracted words.\n\n"
                "===== PAGE 4 =====\nMore extracted words."
            ),
        )
        self.assertIn("<source_pages>", prompt)
        self.assertIn("===== PAGE 3 =====", prompt)
        self.assertIn("Extracted words.", prompt)
        self.assertIn("No tools are enabled", prompt)
        self.assertIn("Do not use any tools", prompt)
        self.assertNotIn("Read pages 3-4", prompt)
        self.assertIn("GUIDELINE-MARKER", prompt)

    def test_repair_prompt_carries_the_validation_error(self):
        prompt = build_repair_prompt(
            Path("/papers/paper.pdf"),
            '[00:00] [page 1] A broken narration.\n',
            1,
            8,
            'cue 3: text target not found on page 1: "subset"',
            "GUIDELINE-MARKER",
            "Batch 1/3 (pages 1-8)",
        )
        self.assertIn("GUIDELINE-MARKER", prompt)
        self.assertIn("text target not found on page 1", prompt)
        self.assertIn("Pages for this part: 1-8", prompt)
        self.assertIn("line-break hyphen", prompt)
        self.assertIn("[00:00] [page 1] A broken narration.", prompt)
        self.assertIn("final message", prompt)
        self.assertIn("code fence", prompt)

    def test_inline_repair_prompt_reuses_the_extracted_pages(self):
        prompt = build_repair_prompt(
            Path("/papers/paper.pdf"),
            '[00:00] [page 1] A broken narration.\n',
            1,
            2,
            "cue 1: text target not found on page 1",
            "GUIDELINE-MARKER",
            "Batch 1 (pages 1-2)",
            page_text="===== PAGE 1 =====\nSource words.",
        )
        self.assertIn("<source_pages>", prompt)
        self.assertIn("Source words.", prompt)
        self.assertIn("no tools are enabled", prompt)
        self.assertNotIn("with the Read tool", prompt)


class PdfPageCountTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_counts_pages(self):
        pdf = self.dir / "three.pdf"
        make_pdf(pdf, pages=3)
        self.assertEqual(pdf_page_count(pdf), 3)

    def test_rejects_a_broken_pdf(self):
        broken = self.dir / "broken.pdf"
        broken.write_text("not a PDF", encoding="utf-8")
        with self.assertRaisesRegex(CreateError, "Could not open PDF"):
            pdf_page_count(broken)


class EstimateCreationTimeTests(unittest.TestCase):
    def setUp(self):
        patched = mock.patch.object(creator, "_parallel_calls", return_value=4)
        patched.start()
        self.addCleanup(patched.stop)

    def test_simple_estimate_mentions_duration_and_page_count(self):
        self.assertEqual(
            estimate_creation_time(1),
            "Estimated time (concise guided-read mode): about 1-2 minutes for 1 page.",
        )
        self.assertEqual(
            estimate_creation_time(10),
            "Estimated time (concise guided-read mode): about 1-3 minutes for 10 pages.",
        )

    def test_detailed_estimate_uses_the_longer_range(self):
        self.assertEqual(
            estimate_creation_time(1, simple=False),
            "Estimated time: about 2-3 minutes for 1 page.",
        )
        self.assertEqual(
            estimate_creation_time(10, simple=False),
            "Estimated time: about 2-5 minutes for 10 pages.",
        )

    def test_word_budget_stays_below_the_output_limit(self):
        self.assertLessEqual(word_budget(1000, True), 6000)
        self.assertLessEqual(word_budget(1000, False), 6000)
        self.assertGreaterEqual(word_budget(1, True), 250)

    def test_page_batches_use_one_call_for_normal_documents(self):
        self.assertEqual(page_batches(10, True), [(1, 10)])
        self.assertEqual(page_batches(6, False), [(1, 6)])
        self.assertEqual(page_batches(1, True), [(1, 1)])

    def test_page_batches_split_long_documents_by_pages_per_call(self):
        self.assertEqual(
            page_batches(22, True),
            [(1, 10), (11, 20), (21, 22)],
        )
        self.assertEqual(
            page_batches(60, True),
            [(1, 10), (11, 20), (21, 30), (31, 40), (41, 50), (51, 60)],
        )
        self.assertEqual(
            page_batches(13, False),
            [(1, 6), (7, 12), (13, 13)],
        )


class ParallelSettingsTests(unittest.TestCase):
    def test_default_and_environment_override(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                creator._parallel_calls(), creator.MAX_PARALLEL_CALLS
            )
        with mock.patch.dict(os.environ, {"PDF_NARRATOR_PARALLEL": "2"}):
            self.assertEqual(creator._parallel_calls(), 2)
        with mock.patch.dict(os.environ, {"PDF_NARRATOR_PARALLEL": "0"}):
            self.assertEqual(creator._parallel_calls(), 1)
        with mock.patch.dict(os.environ, {"PDF_NARRATOR_PARALLEL": "nope"}):
            self.assertEqual(
                creator._parallel_calls(), creator.MAX_PARALLEL_CALLS
            )


class PercentStepTests(unittest.TestCase):
    def test_reports_only_at_five_percent_boundaries(self):
        step = creator._next_percent_step
        self.assertIsNone(step(2, 100, 0))
        self.assertEqual(step(5, 100, 0), 5)
        self.assertIsNone(step(9.9, 100, 5))
        self.assertEqual(step(10, 100, 5), 10)
        self.assertEqual(step(1000, 100, 90), 95)

    def test_no_percentage_without_an_estimate(self):
        self.assertIsNone(creator._next_percent_step(10, 0, 0))


class GenerateDescriptionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.docs = self.root / "docs"
        self.bin = self.root / "bin"
        self.docs.mkdir()
        self.bin.mkdir()
        self.pdf = self.docs / "paper.pdf"
        self.final = self.docs / "paper.txt"
        make_pdf(self.pdf)
        self.fake_claude = self.bin / "claude"
        self.fake_claude.write_text(FAKE_CLAUDE, encoding="utf-8")
        self.fake_claude.chmod(0o755)

    def tearDown(self):
        self._tmp.cleanup()

    def generate(
        self,
        mode: str = "valid",
        force: bool = False,
        progress=None,
    ) -> Path:
        with mock.patch.dict(os.environ, {"PDF_READER_FAKE_MODE": mode}):
            return generate_description(
                self.pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                force=force,
                claude_path=self.fake_claude,
                progress=progress,
            )

    def invalid_files(self):
        return sorted(self.docs.glob("*.invalid*"))

    def test_writes_and_validates_a_new_script(self):
        result = self.generate()
        self.assertEqual(result, self.final)
        self.assertEqual(
            self.final.read_text(encoding="utf-8"),
            "[00:00] [page 1] A generated narration.\n",
        )
        self.assertEqual(self.invalid_files(), [])
        self.assertFalse(
            any("pdf-narrator" in path.name for path in self.docs.iterdir())
        )

    def test_reports_claude_progress_while_creating(self):
        messages = []
        self.generate(progress=messages.append)
        self.assertIn(
            "Estimated time (concise guided-read mode): about 1-2 minutes for 1 page.",
            messages,
        )
        self.assertIn("Creating the narration in one Claude Code run.", messages)
        self.assertIn("Launching Claude Code...", messages)
        self.assertTrue(any(message.startswith("Claude finished") for message in messages))
        self.assertFalse(any("Write" in message for message in messages), messages)

    def test_existing_script_is_not_replaced_without_force(self):
        self.final.write_text("[00:00] [page 1] Existing.\n", encoding="utf-8")
        with self.assertRaisesRegex(CreateError, "already exists"):
            self.generate()
        self.assertIn("Existing", self.final.read_text(encoding="utf-8"))

    def test_force_replaces_an_existing_script(self):
        self.final.write_text("[00:00] [page 1] Existing.\n", encoding="utf-8")
        self.generate(force=True)
        self.assertIn("generated narration", self.final.read_text(encoding="utf-8"))

    def test_invalid_script_is_preserved_and_final_is_untouched(self):
        self.final.write_text("[00:00] [page 1] Existing.\n", encoding="utf-8")
        with self.assertRaisesRegex(CreateError, "not valid") as raised:
            self.generate(mode="invalid", force=True)
        self.assertIn("Existing", self.final.read_text(encoding="utf-8"))
        invalid = self.docs / "paper.txt.invalid"
        self.assertTrue(invalid.is_file())
        self.assertIn("not a narration script", invalid.read_text(encoding="utf-8"))
        self.assertIn(str(invalid), str(raised.exception))

    def test_out_of_range_page_is_rejected(self):
        with self.assertRaisesRegex(CreateError, "must stay within pages 1-1"):
            self.generate(mode="wrong-page")
        self.assertFalse(self.final.exists())
        self.assertEqual(len(self.invalid_files()), 1)

    def test_unresolved_text_target_is_dropped_with_a_warning(self):
        messages = []
        result = self.generate(mode="bad-target", progress=messages.append)
        self.assertEqual(result, self.final)
        script = creator.parse_script(
            self.final.read_text(encoding="utf-8")
        )
        self.assertIsNone(script.cues[0].highlight)
        self.assertTrue(
            any(
                "Note:" in message and "removed unresolved text target" in message
                for message in messages
            ),
            messages,
        )
        self.assertEqual(self.invalid_files(), [])

    def test_structural_error_triggers_one_repair(self):
        messages = []
        result = self.generate(mode="repair-once", progress=messages.append)
        self.assertEqual(result, self.final)
        self.assertIn(
            "repaired narration", self.final.read_text(encoding="utf-8")
        )
        self.assertTrue(
            any("Repairing the whole document" in message for message in messages),
            messages,
        )
        self.assertEqual(self.invalid_files(), [])

    def test_multi_page_pdf_uses_one_claude_run(self):
        pdf = self.docs / "ten.pdf"
        final = self.docs / "ten.txt"
        make_pdf(pdf, pages=10)
        messages = []
        with mock.patch.dict(os.environ, {"PDF_READER_FAKE_MODE": "valid"}):
            result = generate_description(
                pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                claude_path=self.fake_claude,
                progress=messages.append,
            )
        self.assertEqual(result, final)
        self.assertIn("Creating the narration in one Claude Code run.", messages)
        self.assertFalse(
            any("Batch " in message for message in messages), messages
        )
        text = final.read_text(encoding="utf-8")
        self.assertIn("[page 1]", text)
        self.assertFalse(any(".part-" in path.name for path in self.docs.iterdir()))

    def test_text_layer_is_sent_without_a_read_turn(self):
        pdf = self.docs / "inline.pdf"
        final = self.docs / "inline.txt"
        make_pdf(
            pdf,
            pages=2,
            text=(
                "This page carries a real text layer with enough words for the "
                "program to send it directly."
            ),
        )
        messages = []
        with mock.patch.dict(os.environ, {"PDF_READER_FAKE_MODE": "valid"}):
            result = generate_description(
                pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                claude_path=self.fake_claude,
                progress=messages.append,
            )
        self.assertEqual(result, final)
        self.assertEqual(
            final.read_text(encoding="utf-8"),
            "[00:00] [page 1] A generated narration.\n",
        )
        self.assertFalse(
            any(message.startswith("-> Read") for message in messages), messages
        )

    def test_large_pdf_is_generated_in_batches_and_merged(self):
        pdf = self.docs / "large.pdf"
        final = self.docs / "large.txt"
        make_pdf(pdf, pages=60)
        messages = []
        with mock.patch.dict(
            os.environ,
            {"PDF_READER_FAKE_MODE": "valid", "PDF_NARRATOR_PARALLEL": "4"},
        ):
            result = generate_description(
                pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                claude_path=self.fake_claude,
                progress=messages.append,
            )
        self.assertEqual(result, final)
        self.assertIn("Batch 1 (pages 1-10).", messages)
        self.assertIn("Batch 6 (pages 51-60).", messages)
        self.assertTrue(
            any("in parallel" in message for message in messages), messages
        )
        text = final.read_text(encoding="utf-8")
        cues = creator.parse_script(text).cues
        self.assertEqual([cue.page for cue in cues], [1, 11, 21, 31, 41, 51])
        self.assertEqual(cues[0].start_seconds, 0)
        self.assertGreater(cues[1].start_seconds, 0)
        self.assertFalse(any(".part-" in path.name for path in self.docs.iterdir()))

    def test_failed_claude_keeps_partial_output(self):
        with self.assertRaisesRegex(CreateError, "exit status 3") as raised:
            self.generate(mode="fail")
        self.assertFalse(self.final.exists())
        invalid = self.docs / "paper.txt.invalid"
        self.assertEqual(
            invalid.read_text(encoding="utf-8"),
            "[00:00] [page 1] partial output",
        )
        self.assertIn("simulated failure", str(raised.exception))

    def test_reports_a_percentage_while_thinking(self):
        messages = []
        with mock.patch.object(creator, "_estimate_seconds", return_value=(1, 1)):
            self.generate(mode="thinking", progress=messages.append)
        self.assertTrue(
            any("% (estimated)" in message for message in messages), messages
        )

    def test_output_limit_error_suggests_a_retry(self):
        with self.assertRaisesRegex(CreateError, "output-token limit") as raised:
            self.generate(mode="output-limit")
        self.assertIn("Retry", str(raised.exception))
        self.assertFalse(self.final.exists())

    def test_output_limit_splits_the_batch_and_retries(self):
        pdf = self.docs / "eight.pdf"
        final = self.docs / "eight.txt"
        make_pdf(pdf, pages=8)
        messages = []
        with mock.patch.dict(
            os.environ, {"PDF_READER_FAKE_MODE": "output-limit-large"}
        ):
            result = generate_description(
                pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                claude_path=self.fake_claude,
                progress=messages.append,
            )
        self.assertEqual(result, final)
        self.assertTrue(
            any(
                "exceeded the output-token limit; splitting" in message
                for message in messages
            ),
            messages,
        )
        cues = creator.parse_script(final.read_text(encoding="utf-8")).cues
        self.assertEqual([cue.page for cue in cues], [1, 3, 5, 7])
        self.assertEqual(self.invalid_files(), [])
        self.assertFalse(any(".part-" in path.name for path in self.docs.iterdir()))

    def test_empty_answer_is_reported(self):
        with self.assertRaisesRegex(CreateError, "no script text"):
            self.generate(mode="no-write")
        self.assertFalse(self.final.exists())
        self.assertEqual(self.invalid_files(), [])

    def test_fenced_answer_is_unwrapped(self):
        result = self.generate(mode="fenced")
        self.assertEqual(result, self.final)
        self.assertEqual(
            self.final.read_text(encoding="utf-8"),
            "[00:00] [page 1] A generated narration.\n",
        )
        self.assertEqual(self.invalid_files(), [])

    def test_missing_claude_command_is_reported(self):
        with mock.patch.object(creator.shutil, "which", return_value=None):
            with self.assertRaisesRegex(CreateError, "Claude Code CLI not found"):
                generate_description(self.pdf, claude_path=None)

    def test_missing_guidelines_are_reported(self):
        missing = self.root / "missing-guidelines.md"
        with self.assertRaisesRegex(CreateError, "Could not read"):
            generate_description(
                self.pdf,
                guidelines_path=missing,
                claude_path=self.fake_claude,
            )


if __name__ == "__main__":
    unittest.main()
