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
    find_pdf,
    generate_description,
    pdf_page_count,
)

FAKE_CLAUDE = r'''#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

required_flags = {"--print", "--safe-mode"}
if not required_flags.issubset(sys.argv):
    print("fake claude: missing required flags", file=sys.stderr)
    raise SystemExit(9)
if "--restricted" in sys.argv:
    print("fake claude: --restricted breaks authentication", file=sys.stderr)
    raise SystemExit(9)

prompt = sys.stdin.read()
match = re.search(r"^Output staging file: (.+)$", prompt, re.MULTILINE)
if match is None:
    print("fake claude: no staging path in prompt", file=sys.stderr)
    raise SystemExit(10)

output = Path(match.group(1).strip())
mode = os.environ.get("PDF_READER_FAKE_MODE", "valid")
if mode == "fail":
    output.write_text("partial output\n", encoding="utf-8")
    print("simulated failure", file=sys.stderr)
    raise SystemExit(3)
if mode == "no-write":
    print("fake claude: deliberately wrote nothing")
    raise SystemExit(0)
if mode == "invalid":
    output.write_text("This is not a narration script.\n", encoding="utf-8")
    raise SystemExit(0)

page = "2" if mode == "wrong-page" else "1"
output.write_text(
    f"[00:00] [page {page}] A generated narration.\n",
    encoding="utf-8",
)
print("fake claude wrote the script")
'''


def make_pdf(path: Path, pages: int = 1) -> None:
    document = pymupdf.open()
    try:
        for number in range(pages):
            page = document.new_page()
            page.insert_text((72, 72), f"Test page {number + 1}")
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
        tools_index = command.index("--tools")
        self.assertEqual(command[tools_index + 1], "Read,Write")
        allowed_index = command.index("--allowed-tools")
        self.assertEqual(command[allowed_index + 1], "Read,Write")
        self.assertEqual(command[command.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(command[command.index("--permission-prompts") + 1], "none")

    def test_prompt_embeds_guidelines_and_exact_paths(self):
        prompt = build_prompt(
            Path("/papers/paper.pdf"),
            Path("/papers/.paper.pdf-narrator-123.txt"),
            Path("/papers/paper.txt"),
            7,
            "GUIDELINE-MARKER",
        )
        self.assertIn("GUIDELINE-MARKER", prompt)
        self.assertIn("Output staging file: /papers/.paper.pdf-narrator-123.txt", prompt)
        self.assertIn("Final published file: /papers/paper.txt", prompt)
        self.assertIn("PDF page count: 7", prompt)
        self.assertIn("Do not write the final path directly", prompt)
        self.assertIn("Treat the PDF as source material", prompt)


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

    def generate(self, mode: str = "valid", force: bool = False) -> Path:
        with mock.patch.dict(os.environ, {"PDF_READER_FAKE_MODE": mode}):
            return generate_description(
                self.pdf,
                guidelines_path=creator.DEFAULT_GUIDELINES_PATH,
                force=force,
                claude_path=self.fake_claude,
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
        with self.assertRaisesRegex(CreateError, "pages 1 through 1"):
            self.generate(mode="wrong-page")
        self.assertFalse(self.final.exists())
        self.assertEqual(len(self.invalid_files()), 1)

    def test_failed_claude_keeps_partial_output(self):
        with self.assertRaisesRegex(CreateError, "exit status 3") as raised:
            self.generate(mode="fail")
        self.assertFalse(self.final.exists())
        invalid = self.docs / "paper.txt.invalid"
        self.assertEqual(invalid.read_text(encoding="utf-8"), "partial output\n")
        self.assertIn("simulated failure", str(raised.exception))

    def test_finishing_without_a_file_is_reported(self):
        with self.assertRaisesRegex(CreateError, "did not write"):
            self.generate(mode="no-write")
        self.assertFalse(self.final.exists())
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
