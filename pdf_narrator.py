#!/usr/bin/env python3
"""Launch the PDF Narrator desktop application.

Examples:
    python pdf_narrator.py
    python pdf_narrator.py examples/example_document.pdf examples/example_script.txt
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf_narrator.py",
        description=(
            "Open a PDF and a timestamped narration script.  The script is read "
            "aloud with a neural voice while the matching text or region on each "
            "PDF page is highlighted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Example script line:\n"
            '  [00:08] [page 2] [text: "Eight planets"] This chart shows each planet.\n\n'
            "Run without arguments to open the application and choose files from "
            "its menus.  Use the Help menu for the complete script format."
        ),
    )
    parser.add_argument("pdf", nargs="?", help="PDF file to open")
    parser.add_argument("script", nargs="?", help="timestamped .txt narration script")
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
        "--list-voices",
        action="store_true",
        help="list Edge TTS voices and exit",
    )
    parser.add_argument("--version", action="version", version="PDF Narrator 1.1.0")
    return parser


def _validate_path(value: str | None, label: str, suffix: str | None) -> str | None:
    if value is None:
        return None
    path = Path(value).expanduser()
    if not path.is_file():
        raise SystemExit(f"{label} not found: {path}")
    if suffix and path.suffix.lower() != suffix:
        print(f"warning: {label} does not end in {suffix}: {path}", file=sys.stderr)
    return str(path)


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

    if args.list_voices:
        list_voices()
        return 0

    if not -50 <= args.rate <= 100:
        parser.error("--rate must be between -50 and 100")
    pdf_path = _validate_path(args.pdf, "PDF", ".pdf")
    script_path = _validate_path(args.script, "script", ".txt")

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
            pdf_path=pdf_path,
            script_path=script_path,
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
