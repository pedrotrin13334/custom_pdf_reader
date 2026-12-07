#!/usr/bin/env python3
"""Launch the PDF Narrator desktop application.

Examples:
    pdf_reader
    pdf_reader paper .
    pdf_reader path/to/paper.pdf path/to/paper.txt
    pdf_reader --create paper
    pdf_reader --guidelines
"""

from __future__ import annotations

import argparse
import asyncio
import shlex
import sys
from pathlib import Path

GUIDELINES_PATH = Path(__file__).resolve().parent / "guidelines.md"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf_reader",
        description=(
            "Open a PDF and its timestamped narration script.  The script is read "
            "aloud with a neural voice while the matching text or region on each "
            "PDF page is highlighted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  pdf_reader paper .\n"
            "      open paper.pdf and paper.txt in the current folder\n"
            "  pdf_reader path/to/paper.pdf path/to/paper.txt\n"
            "      open an explicit PDF and script pair\n"
            "  pdf_reader --create paper\n"
            "      ask Claude Code to read paper.pdf and write paper.txt\n"
            "  pdf_reader --guidelines\n"
            "      print the narration-writing guidelines and exit\n\n"
            "When the second argument is a folder, the first argument is the "
            "shared\nbase name.  With only a name, the current folder is used.  "
            "The PDF and\nscript must have the same base name: name.pdf and "
            "name.txt."
        ),
    )
    parser.add_argument(
        "pdf",
        nargs="?",
        help=(
            "PDF file, or the shared base name when a folder is given or the "
            "pair is in the current folder"
        ),
    )
    parser.add_argument(
        "script",
        nargs="?",
        help="timestamped .txt script, or the folder containing name.pdf and name.txt",
    )
    parser.add_argument(
        "--engine",
        choices=("auto", "edge", "system"),
        default="auto",
        help=(
            "voice engine: edge = online neural voice, system = offline fallback, "
            "auto = try edge and fall back to system (default: auto)"
        ),
    )
    parser.add_argument(
        "--voice",
        default="en-US-AvaNeural",
        help="Edge TTS voice name (default: en-US-AvaNeural)",
    )
    parser.add_argument(
        "--system-voice",
        default=None,
        help="substring of the offline pyttsx3 voice id/name (default: English voice)",
    )
    parser.add_argument(
        "--rate",
        type=int,
        default=0,
        help="speaking-rate adjustment in percent, e.g. -10 or 5 (default: 0)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="directory for generated audio (default: ~/.cache/pdf-narrator)",
    )
    parser.add_argument(
        "--no-timestamps",
        action="store_true",
        help="ignore timestamp gaps and play cues back-to-back",
    )
    parser.add_argument(
        "--create",
        metavar="NAME",
        default=None,
        help=(
            "use Claude Code and guidelines.md to create a concise guided-read "
            "NAME.txt from NAME.pdf; long documents are split into page "
            "batches and merged automatically; NAME may include a folder path"
        ),
    )
    parser.add_argument(
        "--detailed",
        action="store_true",
        help=(
            "with --create, write the denser full narration instead of the "
            "concise guided-read default"
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="with --create, replace an existing NAME.txt",
    )
    parser.add_argument(
        "--guidelines",
        action="store_true",
        help="print the narration-writing guidelines and exit",
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="list Edge TTS voices and exit",
    )
    parser.add_argument("--version", action="version", version="PDF Narrator 1.7.1")
    return parser


def print_guidelines() -> None:
    text = GUIDELINES_PATH.read_text(encoding="utf-8")
    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")


def _named_pair(
    name: str | Path, folder: str | Path | None = None
) -> tuple[Path, Path]:
    """Return folder/name.pdf and folder/name.txt."""
    raw = Path(name).expanduser()
    if folder is None:
        parent = raw.parent
        folder_path = parent if str(parent) not in ("", ".") else Path.cwd()
    else:
        folder_path = Path(folder).expanduser()
    folder_path = folder_path.resolve()
    if not folder_path.is_dir():
        raise ValueError(f"Folder not found: {folder_path}")

    stem = raw.name
    if stem.lower().endswith((".pdf", ".txt")):
        stem = stem[:-4]
    if not stem:
        raise ValueError("The shared base name cannot be empty.")
    return folder_path / f"{stem}.pdf", folder_path / f"{stem}.txt"


def _require_pair(pdf_path: Path, script_path: Path) -> tuple[Path, Path]:
    missing = [path for path in (pdf_path, script_path) if not path.is_file()]
    if missing:
        expected = "\n".join(f"  {path}" for path in (pdf_path, script_path))
        missing_text = "\n".join(f"  {path}" for path in missing)
        raise ValueError(
            "The PDF and narration script must share the same base name and "
            "live in the same folder.\n"
            f"Expected:\n{expected}\n"
            f"Missing:\n{missing_text}"
        )
    return pdf_path, script_path


def _direct_pair(pdf_arg: str, script_arg: str) -> tuple[Path, Path]:
    pdf_path = Path(pdf_arg).expanduser()
    script_path = Path(script_arg).expanduser()
    if not pdf_path.is_file():
        raise ValueError(f"PDF not found: {pdf_path}")
    if not script_path.is_file():
        raise ValueError(f"Script not found: {script_path}")
    if pdf_path.suffix.lower() != ".pdf":
        print(f"warning: PDF does not end in .pdf: {pdf_path}", file=sys.stderr)
    if script_path.suffix.lower() != ".txt":
        print(f"warning: script does not end in .txt: {script_path}", file=sys.stderr)
    return pdf_path, script_path


def resolve_inputs(
    pdf_arg: str | None, script_arg: str | None
) -> tuple[Path | None, Path | None]:
    """Resolve the CLI positionals to a PDF path and narration-script path.

    ``pdf_reader name .`` and ``pdf_reader name`` look for ``name.pdf`` and
    ``name.txt``.  Explicit file paths keep working as before.
    """
    if pdf_arg is None:
        return None, None

    pdf_path = Path(pdf_arg).expanduser()
    if script_arg is not None:
        script_path = Path(script_arg).expanduser()
        if script_path.is_dir():
            return _require_pair(*_named_pair(pdf_path, script_path))
        return _direct_pair(pdf_arg, script_arg)

    if pdf_path.is_dir():
        raise ValueError(
            "Give the shared base name and folder: pdf_reader NAME FOLDER"
        )
    if pdf_path.is_file():
        suffix = pdf_path.suffix.lower()
        if suffix == ".pdf":
            return _require_pair(pdf_path, pdf_path.with_suffix(".txt"))
        if suffix == ".txt":
            return _require_pair(pdf_path.with_suffix(".pdf"), pdf_path)
        raise ValueError(f"Expected a .pdf or .txt file: {pdf_path}")
    return _require_pair(*_named_pair(pdf_path))


def list_voices() -> None:
    try:
        import edge_tts
    except ImportError:
        raise SystemExit("edge-tts is not installed. Run ./setup.sh first.")

    async def run() -> None:
        voices = await edge_tts.list_voices()
        for voice in sorted(voices, key=lambda item: item["ShortName"]):
            print(
                f"{voice['ShortName']:<38} {voice.get('Gender', ''):<7} "
                f"{voice.get('Locale', '')}"
            )

    asyncio.run(run())


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.guidelines:
        try:
            print_guidelines()
        except OSError as exc:
            parser.error(f"Could not read guidelines: {exc}")
        return 0

    if args.list_voices:
        list_voices()
        return 0

    if args.create is not None:
        if args.pdf is not None or args.script is not None:
            parser.error(
                "--create takes one NAME; put the folder in NAME instead of "
                "passing positional arguments"
            )
        try:
            from narrator.creator import CreateError, find_pdf, generate_description
        except ModuleNotFoundError as exc:
            print(f"Missing Python dependency: {exc.name or exc}", file=sys.stderr)
            return 1

        try:
            pdf_path = find_pdf(args.create)
        except CreateError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        output_path = pdf_path.with_suffix(".txt")
        if output_path.exists() and not args.force:
            print(
                f"Error: Description already exists: {output_path}\n"
                "Use --force to replace it, or rename the existing file.",
                file=sys.stderr,
            )
            return 1

        print(
            f"Creating {output_path.name} from {pdf_path.name} with Claude Code. "
            "Progress follows.",
            flush=True,
        )

        def show_progress(message: str) -> None:
            print(f"  {message}", flush=True)

        try:
            script_path = generate_description(
                pdf_path,
                guidelines_path=GUIDELINES_PATH,
                force=args.force,
                progress=show_progress,
                simple=not args.detailed,
            )
        except CreateError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("\nCancelled.", file=sys.stderr)
            return 130

        print(f"Created: {script_path}")
        print("Open it with:")
        print(
            "  pdf_reader "
            f"{shlex.quote(script_path.stem)} "
            f"{shlex.quote(str(script_path.parent))}"
        )
        return 0

    if args.force:
        parser.error("--force can only be used with --create")
    if args.detailed:
        parser.error("--detailed can only be used with --create")

    if not -50 <= args.rate <= 100:
        parser.error("--rate must be between -50 and 100")
    try:
        pdf_path, script_path = resolve_inputs(args.pdf, args.script)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        from narrator.app import NarratorApp
    except ModuleNotFoundError as exc:
        missing = exc.name or "a dependency"
        print(
            f"Missing Python dependency: {missing}\n"
            "Install the app's dependencies with:\n"
            "    ./setup.sh\n"
            "or:\n"
            "    python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    try:
        app = NarratorApp(
            pdf_path=str(pdf_path) if pdf_path else None,
            script_path=str(script_path) if script_path else None,
            engine=args.engine,
            edge_voice=args.voice,
            system_voice=args.system_voice,
            rate=args.rate,
            cache_dir=str(args.cache_dir) if args.cache_dir else None,
            respect_timestamps=not args.no_timestamps,
        )
    except Exception as exc:
        print(f"Could not start PDF Narrator: {exc}", file=sys.stderr)
        return 1

    try:
        app.mainloop()
    except KeyboardInterrupt:
        app._on_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
