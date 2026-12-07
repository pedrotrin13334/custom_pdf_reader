from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pdf_narrator
from narrator.creator import CreateError


class ResolveInputsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.pdf = self.dir / "paper.pdf"
        self.script = self.dir / "paper.txt"
        self.pdf.write_bytes(b"%PDF-1.4\n")
        self.script.write_text("[00:00] [page 1] Hello.\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_named_pair_with_explicit_folder(self):
        pdf_path, script_path = pdf_narrator.resolve_inputs("paper", str(self.dir))
        self.assertEqual(pdf_path, self.pdf)
        self.assertEqual(script_path, self.script)

    def test_named_pair_with_dot_folder(self):
        previous = Path.cwd()
        try:
            os.chdir(self.dir)
            pdf_path, script_path = pdf_narrator.resolve_inputs("paper", ".")
        finally:
            os.chdir(previous)
        self.assertEqual(pdf_path.resolve(), self.pdf)
        self.assertEqual(script_path.resolve(), self.script)

    def test_one_name_uses_current_folder(self):
        previous = Path.cwd()
        try:
            os.chdir(self.dir)
            pdf_path, script_path = pdf_narrator.resolve_inputs("paper", None)
        finally:
            os.chdir(previous)
        self.assertEqual(pdf_path.resolve(), self.pdf)
        self.assertEqual(script_path.resolve(), self.script)

    def test_name_may_include_pdf_suffix(self):
        pdf_path, script_path = pdf_narrator.resolve_inputs(
            "paper.pdf", str(self.dir)
        )
        self.assertEqual(pdf_path, self.pdf)
        self.assertEqual(script_path, self.script)

    def test_existing_pdf_path_finds_matching_script(self):
        pdf_path, script_path = pdf_narrator.resolve_inputs(str(self.pdf), None)
        self.assertEqual(pdf_path, self.pdf)
        self.assertEqual(script_path, self.script)

    def test_existing_script_path_finds_matching_pdf(self):
        pdf_path, script_path = pdf_narrator.resolve_inputs(str(self.script), None)
        self.assertEqual(pdf_path, self.pdf)
        self.assertEqual(script_path, self.script)

    def test_explicit_pair_is_unchanged(self):
        other_script = self.dir / "custom.txt"
        other_script.write_text("[00:00] [page 1] Hello.\n", encoding="utf-8")
        pdf_path, script_path = pdf_narrator.resolve_inputs(
            str(self.pdf), str(other_script)
        )
        self.assertEqual(pdf_path, self.pdf)
        self.assertEqual(script_path, other_script)

    def test_missing_pair_reports_both_expected_files(self):
        self.script.unlink()
        with self.assertRaises(ValueError) as raised:
            pdf_narrator.resolve_inputs("paper", str(self.dir))
        message = str(raised.exception)
        self.assertIn(str(self.pdf), message)
        self.assertIn(str(self.script), message)

    def test_missing_parent_folder_is_reported(self):
        with self.assertRaisesRegex(ValueError, "Folder not found"):
            pdf_narrator.resolve_inputs(str(self.dir / "missing" / "paper"), None)

    def test_bare_folder_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "shared base name"):
            pdf_narrator.resolve_inputs(str(self.dir), None)

    def test_no_arguments_means_open_empty_window(self):
        self.assertEqual(pdf_narrator.resolve_inputs(None, None), (None, None))


class CreateCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.pdf = self.dir / "paper.pdf"
        self.script = self.dir / "paper.txt"
        self.pdf.write_bytes(b"%PDF-1.4\n")

    def tearDown(self):
        self._tmp.cleanup()

    def test_create_dispatches_to_creator_with_guidelines(self):
        output = io.StringIO()
        with (
            mock.patch(
                "narrator.creator.find_pdf", return_value=self.pdf
            ) as find_pdf,
            mock.patch(
                "narrator.creator.generate_description", return_value=self.script
            ) as generate,
            contextlib.redirect_stdout(output),
        ):
            status = pdf_narrator.main(["--create", "paper"])

        self.assertEqual(status, 0)
        find_pdf.assert_called_once_with("paper")
        generate.assert_called_once_with(
            self.pdf,
            guidelines_path=pdf_narrator.GUIDELINES_PATH,
            force=False,
            progress=mock.ANY,
            simple=True,
        )
        self.assertIn("Created:", output.getvalue())
        self.assertIn("pdf_reader paper", output.getvalue())

    def test_force_is_passed_to_creator(self):
        with (
            mock.patch("narrator.creator.find_pdf", return_value=self.pdf),
            mock.patch(
                "narrator.creator.generate_description", return_value=self.script
            ) as generate,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            status = pdf_narrator.main(["--create", "paper", "--force"])

        self.assertEqual(status, 0)
        self.assertTrue(generate.call_args.kwargs["force"])

    def test_detailed_uses_the_full_narration(self):
        with (
            mock.patch("narrator.creator.find_pdf", return_value=self.pdf),
            mock.patch(
                "narrator.creator.generate_description", return_value=self.script
            ) as generate,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            status = pdf_narrator.main(["--create", "paper", "--detailed"])

        self.assertEqual(status, 0)
        self.assertFalse(generate.call_args.kwargs["simple"])

    def test_create_reports_lookup_errors(self):
        error_output = io.StringIO()
        with (
            mock.patch(
                "narrator.creator.find_pdf", side_effect=CreateError("no such PDF")
            ),
            contextlib.redirect_stderr(error_output),
        ):
            status = pdf_narrator.main(["--create", "paper"])

        self.assertEqual(status, 1)
        self.assertIn("no such PDF", error_output.getvalue())

    def test_create_rejects_positional_arguments(self):
        with (
            self.assertRaises(SystemExit) as raised,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            pdf_narrator.main(["--create", "paper", "."])
        self.assertEqual(raised.exception.code, 2)

    def test_force_without_create_is_rejected(self):
        with (
            self.assertRaises(SystemExit) as raised,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            pdf_narrator.main(["--force"])
        self.assertEqual(raised.exception.code, 2)

    def test_detailed_without_create_is_rejected(self):
        with (
            self.assertRaises(SystemExit) as raised,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            pdf_narrator.main(["--detailed"])
        self.assertEqual(raised.exception.code, 2)

    def test_help_mentions_create(self):
        help_text = pdf_narrator.build_parser().format_help()
        self.assertIn("--create NAME", help_text)
        self.assertIn("--detailed", help_text)
        self.assertIn("Claude Code", help_text)


class GuidelinesTests(unittest.TestCase):
    def test_guidelines_file_requires_matching_names(self):
        text = pdf_narrator.GUIDELINES_PATH.read_text(encoding="utf-8")
        self.assertIn("name.pdf", text)
        self.assertIn("name.txt", text)
        self.assertIn("pdf_reader", text)

    def test_print_guidelines_option(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = pdf_narrator.main(["--guidelines"])
        self.assertEqual(status, 0)
        self.assertTrue(output.getvalue().startswith("# Guidelines"))


if __name__ == "__main__":
    unittest.main()
