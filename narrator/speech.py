"""Text-to-speech backends and cached audio preparation.

The preferred backend is Microsoft Edge's online neural TTS (via the
``edge-tts`` package), which gives natural, well-paced speech.  A robotic but
fully offline system voice (``pyttsx3``) is used as a fallback.  Audio is cached
per segment so replays and repeated runs are instant.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from .models import Cue

DEFAULT_EDGE_VOICE = "en-US-AvaNeural"

# Edge TTS is network-bound and handles a few concurrent requests well.  With
# one worker, a 60-cue script can stay silent for ten minutes or more.
EDGE_SYNTHESIS_WORKERS = 4


class SpeechError(RuntimeError):
    """Raised when speech could not be generated."""


class PreparationCancelled(Exception):
    """Raised internally when a preparation job is superseded or stopped."""


@dataclass
class PreparedSpeech:
    """Audio files arranged in the same shape as the script's cues."""

    assets: list[list[str]]
    backend: str
    warning: str | None = None


class _BackendFailure(RuntimeError):
    def __init__(self, backend: str, message: str):
        self.backend = backend
        self.message = message
        super().__init__(message)


def default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    if base:
        root = Path(base)
    else:
        root = Path.home() / ".cache"
    return root / "pdf-narrator"


def _edge_rate(rate: int) -> str:
    return f"{rate:+d}%"


class _EdgeBackend:
    name = "edge"

    def __init__(self, voice: str, rate: int):
        self.voice = voice or DEFAULT_EDGE_VOICE
        self.rate = rate

    @property
    def cache_key(self) -> str:
        return f"edge|{self.voice}|{self.rate}"

    def synthesize(self, text: str, destination: Path) -> None:
        try:
            import edge_tts
        except ImportError as exc:  # pragma: no cover - setup issue
            raise _BackendFailure(
                self.name, "edge-tts is not installed (run ./setup.sh)"
            ) from exc

        tmp_fd, tmp_name = tempfile.mkstemp(
            prefix=f".{destination.stem}-", suffix=".part", dir=destination.parent
        )
        os.close(tmp_fd)
        tmp_path = Path(tmp_name)
        try:
            communicate = edge_tts.Communicate(
                text,
                voice=self.voice,
                rate=_edge_rate(self.rate),
                connect_timeout=12,
                receive_timeout=60,
                max_retries=2,
            )
            communicate.save_sync(str(tmp_path))
            if not tmp_path.exists() or tmp_path.stat().st_size < 200:
                raise _BackendFailure(
                    self.name, "Edge TTS returned an empty audio file"
                )
            os.replace(tmp_path, destination)
        except _BackendFailure:
            raise
        except Exception as exc:
            raise _BackendFailure(
                self.name, f"Edge TTS request failed: {_compact_error(exc)}"
            ) from exc
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


class _SystemBackend:
    """Offline fallback using pyttsx3 (espeak-ng on this Linux system)."""

    name = "system"

    def __init__(self, voice_hint: str | None, rate: int):
        self.voice_hint = voice_hint
        self.rate = rate
        self._engine = None
        self._lock = threading.Lock()
        self._voice_id = None
        self._voice_rate = 200

    @property
    def cache_key(self) -> str:
        return f"system|{self.voice_hint or 'auto'}|{self.rate}"

    def _init_engine(self):
        if self._engine is not None:
            return self._engine
        try:
            import pyttsx3
        except ImportError as exc:  # pragma: no cover - setup issue
            raise _BackendFailure(
                self.name,
                "pyttsx3 is not installed; install it or use --engine edge",
            ) from exc

        try:
            engine = pyttsx3.init()
            voices = engine.getProperty("voices") or []
            hint = (self.voice_hint or "").strip().lower()
            selected = None
            if hint:
                for voice in voices:
                    haystack = f"{voice.id} {voice.name}".lower()
                    if hint in haystack:
                        selected = voice
                        break
            if selected is None:
                for preferred in ("gmw/en-us", "gmw/en-gb", "en-us", "en-gb"):
                    for voice in voices:
                        if voice.id.lower() == preferred:
                            selected = voice
                            break
                    if selected:
                        break
            if selected is None:
                for voice in voices:
                    languages = [str(x).lower() for x in (voice.languages or [])]
                    if any(lang.startswith("en") for lang in languages):
                        selected = voice
                        break
            if selected is not None:
                engine.setProperty("voice", selected.id)
                self._voice_id = selected.id
            engine.setProperty(
                "rate", max(80, min(400, int(200 * (1 + self.rate / 100))))
            )
            self._voice_rate = engine.getProperty("rate")
            self._engine = engine
            return engine
        except Exception as exc:
            raise _BackendFailure(
                self.name, f"could not start the system voice: {_compact_error(exc)}"
            ) from exc

    def synthesize(self, text: str, destination: Path) -> None:
        with self._lock:
            engine = self._init_engine()
            tmp_fd, tmp_name = tempfile.mkstemp(
                prefix=f".{destination.stem}-", suffix=".part.wav", dir=destination.parent
            )
            os.close(tmp_fd)
            tmp_path = Path(tmp_name)
            try:
                engine.save_to_file(text, str(tmp_path))
                engine.runAndWait()
                # Some pyttsx3 drivers finish the file slightly after
                # runAndWait; give the driver a moment before checking.
                for _ in range(20):
                    if tmp_path.exists() and tmp_path.stat().st_size > 200:
                        break
                    time.sleep(0.05)
                if not tmp_path.exists() or tmp_path.stat().st_size < 200:
                    raise _BackendFailure(
                        self.name, "the system TTS driver returned no audio"
                    )
                os.replace(tmp_path, destination)
            except _BackendFailure:
                raise
            except Exception as exc:
                raise _BackendFailure(
                    self.name,
                    f"system voice synthesis failed: {_compact_error(exc)}",
                ) from exc
            finally:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def _compact_error(exc: BaseException) -> str:
    message = re.sub(r"\s+", " ", str(exc)).strip()
    if not message:
        message = exc.__class__.__name__
    return message[:240]


class SpeechPreparer:
    """Generate (and cache) one audio file per speech segment."""

    def __init__(
        self,
        *,
        engine: str = "auto",
        edge_voice: str = DEFAULT_EDGE_VOICE,
        system_voice: str | None = None,
        rate: int = 0,
        cache_dir: str | Path | None = None,
    ):
        if engine not in ("auto", "edge", "system"):
            raise ValueError("engine must be auto, edge, or system")
        self.engine = engine
        self.edge_voice = edge_voice
        self.system_voice = system_voice
        self.rate = max(-50, min(100, int(rate)))
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def prepare(
        self,
        cues: list[Cue],
        *,
        cancel_event: threading.Event | None = None,
        progress=None,
    ) -> PreparedSpeech:
        cancel_event = cancel_event or threading.Event()
        total = sum(len(cue.segments) for cue in cues)
        if total == 0:
            raise SpeechError("there is no narration text to synthesize")

        warning = None
        if self.engine in ("auto", "edge"):
            edge = _EdgeBackend(self.edge_voice, self.rate)
            try:
                assets = self._prepare_with(
                    edge, cues, total, cancel_event, progress, reset=True
                )
                return PreparedSpeech(assets=assets, backend="edge")
            except _BackendFailure as exc:
                if self.engine == "edge":
                    raise SpeechError(
                        f"{exc.message}\n\nUse --engine system for the offline "
                        "voice, or check your internet connection."
                    ) from exc
                warning = (
                    "Online voice unavailable; using the offline system voice. "
                    f"({exc.message})"
                )
                if progress:
                    progress(0, total, "Online voice unavailable; switching offline...")

        if self.engine in ("auto", "system"):
            system = _SystemBackend(self.system_voice, self.rate)
            try:
                assets = self._prepare_with(
                    system, cues, total, cancel_event, progress, reset=warning is not None
                )
                return PreparedSpeech(
                    assets=assets, backend="system", warning=warning
                )
            except _BackendFailure as exc:
                raise SpeechError(exc.message) from exc

        raise SpeechError("unknown speech engine")

    def _prepare_with(
        self,
        backend: _EdgeBackend | _SystemBackend,
        cues: list[Cue],
        total: int,
        cancel_event: threading.Event,
        progress,
        *,
        reset: bool,
    ) -> list[list[str]]:
        destinations: list[Path] = []
        pending: dict[Path, str] = {}
        pending_counts: dict[Path, int] = {}
        for cue in cues:
            for segment in cue.segments:
                destination = self._cache_path(backend, segment.text)
                destinations.append(destination)
                if not _valid_audio(destination):
                    pending[destination] = segment.text
                    pending_counts[destination] = (
                        pending_counts.get(destination, 0) + 1
                    )

        completed = total - sum(pending_counts.values())

        if pending:
            if reset and progress:
                progress(0, total, "Starting voice generation...")
            workers = (
                min(EDGE_SYNTHESIS_WORKERS, len(pending))
                if backend.name == "edge"
                else 1
            )
            if workers <= 1:
                for destination, text in pending.items():
                    if cancel_event.is_set():
                        raise PreparationCancelled()
                    if progress:
                        progress(
                            completed,
                            total,
                            f"Generating voice {completed + 1}/{total}...",
                        )
                    backend.synthesize(text, destination)
                    completed += pending_counts[destination]
            else:
                executor = ThreadPoolExecutor(max_workers=workers)
                try:
                    futures = {
                        executor.submit(backend.synthesize, text, destination):
                        destination
                        for destination, text in pending.items()
                    }
                    for future in as_completed(futures):
                        if cancel_event.is_set():
                            for other in futures:
                                other.cancel()
                            raise PreparationCancelled()
                        future.result()
                        destination = futures[future]
                        completed += pending_counts[destination]
                        if progress:
                            progress(
                                completed,
                                total,
                                f"Generating voice {completed}/{total}...",
                            )
                finally:
                    executor.shutdown(wait=True, cancel_futures=True)

        if progress:
            progress(total, total, "Voice ready")

        assets: list[list[str]] = []
        index = 0
        for cue in cues:
            cue_assets: list[str] = []
            for _ in cue.segments:
                cue_assets.append(str(destinations[index]))
                index += 1
            assets.append(cue_assets)
        return assets

    def _cache_path(self, backend, text: str) -> Path:
        suffix = ".mp3" if backend.name == "edge" else ".wav"
        digest = hashlib.sha256(
            f"{backend.cache_key}|{text}".encode("utf-8")
        ).hexdigest()[:24]
        return self.cache_dir / f"{backend.name}-{digest}{suffix}"


def _valid_audio(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 200
    except OSError:
        return False
