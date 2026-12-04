"""Audio playback that keeps the PDF highlight in step with the narration."""

from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path

from .models import Cue


class AudioUnavailable(RuntimeError):
    pass


INTER_CUE_GAP = 0.22


class NarrationPlayer:
    """Play prepared cue audio while reporting the active cue.

    Callbacks run on a worker thread (except for state changes initiated by
    pause/stop, which run on the caller's thread).  The GUI queues all callbacks
    onto the Tk main loop.
    """

    def __init__(self, *, on_cue, on_state, on_error):
        self._on_cue = on_cue
        self._on_state = on_state
        self._on_error = on_error
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._pause_event = threading.Event()
        self._session = 0
        self._state = "idle"
        self._mixer = None
        self._init_mixer()

    @property
    def session(self) -> int:
        with self._lock:
            return self._session

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def _init_mixer(self) -> None:
        try:
            import pygame

            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
            pygame.mixer.set_num_channels(max(8, pygame.mixer.get_num_channels()))
            self._mixer = pygame.mixer
        except Exception as exc:
            raise AudioUnavailable(
                "Could not start audio output. Check that your sound device is "
                f"available. ({exc})"
            ) from exc

    def start(
        self,
        cues: list[Cue],
        assets: list[list[str]],
        start_index: int = 0,
        *,
        respect_timestamps: bool = True,
        inter_cue_gap: float = INTER_CUE_GAP,
        start_paused: bool = False,
    ) -> int:
        if not cues:
            raise ValueError("no cues to play")
        if len(assets) != len(cues):
            raise ValueError("audio assets do not match narration cues")
        start_index = max(0, min(start_index, len(cues) - 1))
        self._terminate_current()
        with self._lock:
            self._session += 1
            session = self._session
            stop_event = threading.Event()
            self._stop_event = stop_event
            if start_paused:
                self._pause_event.set()
            else:
                self._pause_event.clear()
            self._state = "paused" if start_paused else "playing"
            thread = threading.Thread(
                target=self._run,
                args=(
                    session,
                    stop_event,
                    cues,
                    assets,
                    start_index,
                    respect_timestamps,
                    inter_cue_gap,
                ),
                name=f"narrator-playback-{session}",
                daemon=True,
            )
            self._thread = thread
        self._on_state(session, "paused" if start_paused else "playing")
        thread.start()
        return session

    def pause(self) -> None:
        with self._lock:
            if self._state != "playing" or self._thread is None:
                return
            self._pause_event.set()
            self._state = "paused"
            session = self._session
        self._on_state(session, "paused")

    def resume(self) -> None:
        with self._lock:
            if self._state != "paused" or self._thread is None:
                return
            self._pause_event.clear()
            self._state = "playing"
            session = self._session
        self._on_state(session, "playing")

    def toggle_pause(self) -> str:
        if self.state == "playing":
            self.pause()
        elif self.state == "paused":
            self.resume()
        return self.state

    def stop(self) -> None:
        self._terminate_current(emit_stopped=True)

    def _terminate_current(self, *, emit_stopped: bool = False) -> None:
        with self._lock:
            thread = self._thread
            session = self._session
            stop_event = self._stop_event
            self._pause_event.clear()
            if stop_event is not None:
                stop_event.set()
            self._thread = None
            self._stop_event = None
            self._state = "idle"
        if self._mixer is not None:
            try:
                self._mixer.stop()
            except Exception:
                pass
        if emit_stopped and session:
            self._on_state(session, "stopped")
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=0.35)

    def _run(
        self,
        session: int,
        stop_event: threading.Event,
        cues: list[Cue],
        assets: list[list[str]],
        start_index: int,
        respect_timestamps: bool,
        inter_cue_gap: float,
    ) -> None:
        pygame = self._mixer
        if pygame is None:
            with self._lock:
                if session == self._session:
                    self._thread = None
                    self._state = "idle"
            self._on_error(session, "audio output is not available")
            return
        channel = None
        channel_paused = False
        had_error = False
        active_elapsed = 0.0
        last_tick = time.monotonic()
        base_time = cues[start_index].start_seconds

        def tick() -> None:
            nonlocal active_elapsed, last_tick
            now = time.monotonic()
            if not self._pause_event.is_set():
                active_elapsed += now - last_tick
            last_tick = now

        def sleep_active(seconds: float) -> bool:
            nonlocal last_tick, active_elapsed
            remaining = max(0.0, seconds)
            while remaining > 0:
                if stop_event.is_set():
                    return False
                tick()
                if self._pause_event.is_set():
                    time.sleep(0.03)
                    continue
                step = min(0.05, remaining)
                time.sleep(step)
                now = time.monotonic()
                active_elapsed += now - last_tick
                last_tick = now
                remaining -= step
            return True

        def wait_until(target: float) -> bool:
            while True:
                if stop_event.is_set():
                    return False
                tick()
                if not self._pause_event.is_set() and active_elapsed >= target:
                    return True
                if self._pause_event.is_set():
                    time.sleep(0.03)
                else:
                    time.sleep(min(0.05, max(0.005, target - active_elapsed)))

        try:
            channel = pygame.Channel(0)
            for index in range(start_index, len(cues)):
                cue = cues[index]
                if stop_event.is_set():
                    break
                if index > start_index:
                    if not sleep_active(inter_cue_gap):
                        break
                    if respect_timestamps:
                        target = cue.start_seconds - base_time
                        if target > 0 and not wait_until(target):
                            break

                if stop_event.is_set():
                    break
                self._on_cue(session, index)
                if channel is not None:
                    channel.stop()

                cue_assets = assets[index]
                for segment, path in zip(cue.segments, cue_assets):
                    if stop_event.is_set():
                        break
                    # Honour a pause pressed between cues/segments before we
                    # start loading the next audio file.
                    while self._pause_event.is_set() and not stop_event.is_set():
                        tick()
                        time.sleep(0.03)
                    if stop_event.is_set():
                        break
                    try:
                        sound = pygame.Sound(str(Path(path)))
                    except Exception as exc:
                        raise RuntimeError(
                            f"could not read generated audio '{Path(path).name}': {exc}"
                        ) from exc
                    channel.play(sound)
                    channel_paused = False
                    while True:
                        tick()
                        if stop_event.is_set():
                            channel.stop()
                            break
                        if self._pause_event.is_set():
                            if channel.get_busy() and not channel_paused:
                                channel.pause()
                                channel_paused = True
                            time.sleep(0.03)
                            continue
                        if channel_paused:
                            channel.unpause()
                            channel_paused = False
                        if not channel.get_busy():
                            break
                        time.sleep(0.025)
                    if stop_event.is_set():
                        break
                    if segment.pause_after > 0:
                        if not sleep_active(segment.pause_after):
                            break
                if stop_event.is_set():
                    break
                if cue.post_pause > 0:
                    if not sleep_active(cue.post_pause):
                        break
        except Exception as exc:  # pragma: no cover - hardware/runtime errors
            had_error = True
            traceback.print_exc()
            if not stop_event.is_set():
                self._on_error(session, str(exc) or exc.__class__.__name__)
        finally:
            if channel is not None:
                try:
                    channel.stop()
                except Exception:
                    pass
            with self._lock:
                if session == self._session:
                    self._thread = None
                    self._stop_event = None
                    finished_normally = self._state in ("playing", "paused")
                    self._state = "idle"
                else:
                    finished_normally = False
            if finished_normally and not stop_event.is_set() and not had_error:
                self._on_state(session, "finished")

    def shutdown(self) -> None:
        self._terminate_current()
        if self._mixer is not None:
            try:
                self._mixer.quit()
            except Exception:
                pass
            self._mixer = None
