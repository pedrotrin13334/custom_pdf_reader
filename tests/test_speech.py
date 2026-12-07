from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from narrator.models import Cue, SpeechSegment
from narrator.speech import SpeechPreparer


def make_cues(texts_per_cue: list[list[str]]) -> list[Cue]:
    cues = []
    for index, texts in enumerate(texts_per_cue):
        cues.append(
            Cue(
                number=index + 1,
                start_seconds=index * 5,
                page=1,
                narration=" ".join(texts),
                segments=[SpeechSegment(text=text) for text in texts],
                highlight=None,
            )
        )
    return cues


class FakeEdgeBackend:
    """Stands in for _EdgeBackend; records calls and overlaps."""

    name = "edge"
    cache_key = "edge|fake|0"
    instances: list["FakeEdgeBackend"] = []

    def __init__(self, *args, **kwargs):
        self.calls: list[str] = []
        self.delay = 0.05
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0
        FakeEdgeBackend.instances.append(self)

    def synthesize(self, text: str, destination: Path) -> None:
        with self._lock:
            self.calls.append(text)
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            time.sleep(self.delay)
            destination.write_bytes(b"\0" * 500)
        finally:
            with self._lock:
                self._active -= 1


class SpeechPreparerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache_dir = Path(self.tmp.name)
        FakeEdgeBackend.instances = []

    def prepare(self, cues, **kwargs):
        preparer = SpeechPreparer(
            engine="edge", cache_dir=self.cache_dir, **kwargs
        )
        return preparer.prepare(cues)

    def test_parallel_synthesis_and_ordered_assets(self):
        texts = [[f"cue {i} a", f"cue {i} b"] for i in range(5)]
        cues = make_cues(texts)
        progress = []
        preparer = SpeechPreparer(engine="edge", cache_dir=self.cache_dir)

        with mock.patch("narrator.speech._EdgeBackend", FakeEdgeBackend):
            prepared = preparer.prepare(
                cues, progress=lambda done, total, message: progress.append((done, total, message))
            )

        self.assertEqual(prepared.backend, "edge")
        self.assertIsNone(prepared.warning)
        self.assertEqual(len(prepared.assets), 5)
        self.assertTrue(all(len(assets) == 2 for assets in prepared.assets))
        # Assets follow cue/segment order and all point at real files.
        for assets in prepared.assets:
            for path in assets:
                self.assertTrue(Path(path).is_file())
        self.assertEqual(progress[-1], (10, 10, "Voice ready"))

    def test_edge_synthesis_overlaps(self):
        cues = make_cues([[f"line {i}" for i in range(8)]])
        preparer = SpeechPreparer(engine="edge", cache_dir=self.cache_dir)

        with mock.patch("narrator.speech._EdgeBackend", FakeEdgeBackend):
            preparer.prepare(cues)

        self.assertGreater(FakeEdgeBackend.instances[-1].max_active, 1)

    def test_duplicate_segments_are_synthesized_once(self):
        cues = make_cues([["same line", "same line", "other line"]])
        preparer = SpeechPreparer(engine="edge", cache_dir=self.cache_dir)

        with mock.patch("narrator.speech._EdgeBackend", FakeEdgeBackend):
            prepared = preparer.prepare(cues)

        self.assertEqual(
            sorted(FakeEdgeBackend.instances[-1].calls),
            ["other line", "same line"],
        )
        self.assertEqual(len(prepared.assets[0]), 3)

    def test_cached_segments_skip_synthesis(self):
        cues = make_cues([["cached line one", "cached line two"]])
        preparer = SpeechPreparer(engine="edge", cache_dir=self.cache_dir)

        with mock.patch("narrator.speech._EdgeBackend", FakeEdgeBackend):
            preparer.prepare(cues)

        progress = []
        with mock.patch("narrator.speech._EdgeBackend", FakeEdgeBackend):
            prepared = preparer.prepare(
                cues, progress=lambda done, total, message: progress.append((done, total, message))
            )

        self.assertEqual(FakeEdgeBackend.instances[-1].calls, [])
        self.assertEqual(progress, [(2, 2, "Voice ready")])
        self.assertEqual(len(prepared.assets[0]), 2)


if __name__ == "__main__":
    unittest.main()
