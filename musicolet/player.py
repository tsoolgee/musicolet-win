"""Audio engine.

Two interchangeable backends:
  * Qt (QtMultimedia) - always available, no extra dependencies.
  * VLC (python-vlc + libVLC) - optional, adds the 10-band equalizer.

Both expose the same signals so the rest of the app never cares which is live.
"""
from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QObject, QTimer, QUrl, Signal

from .strings import T

EQ_FREQUENCIES = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]

EQ_PRESETS: dict[str, list[float]] = {
    "Flat":        [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Bass boost":  [7, 6, 4.5, 2.5, 0, 0, 0, 0, 0, 0],
    "Bass cut":    [-7, -6, -4, -2, 0, 0, 0, 0, 0, 0],
    "Treble boost": [0, 0, 0, 0, 0, 1.5, 3, 4.5, 6, 7],
    "Vocal":       [-2, -2, -1, 2, 4.5, 4.5, 3, 1, 0, -1],
    "Rock":        [5, 4, 2.5, -1, -1.5, 1, 3, 4.5, 5, 5],
    "Pop":         [-1, 1, 3, 4, 3.5, 1, -0.5, -1, -1, -1],
    "Jazz":        [3, 2, 1, 2, -1, -1, 0, 1, 2.5, 3.5],
    "Classical":   [4, 3.5, 3, 2, -1, -1, 0, 2, 3, 4],
    "Dance":       [6, 5, 2, 0, 0, -2, -3, -3, 0, 0],
    "Loudness":    [6, 4, 0, 0, -2, 0, -1, -5, 5, 1],
}


class BaseEngine(QObject):
    positionChanged = Signal(int)     # ms
    durationChanged = Signal(int)     # ms
    playingChanged = Signal(bool)
    ended = Signal()
    errorOccurred = Signal(str)

    supports_eq = False

    def __init__(self) -> None:
        super().__init__()
        self._path = ""
        self._volume = 80
        self._speed = 1.0

    @property
    def path(self) -> str:
        return self._path

    # These are overridden by concrete backends.
    def load(self, path: str, autoplay: bool = True, start_ms: int = 0) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def stop(self) -> None: ...
    def seek(self, ms: int) -> None: ...
    def position(self) -> int: return 0
    def duration(self) -> int: return 0
    def is_playing(self) -> bool: return False
    def set_volume(self, value: int) -> None: self._volume = value
    def set_speed(self, value: float) -> None: self._speed = value
    def release(self) -> None: ...

    # Equalizer - no-ops unless the backend supports it.
    def set_eq_enabled(self, on: bool) -> None: ...
    def set_eq(self, preamp: float, bands: list[float]) -> None: ...


class QtEngine(BaseEngine):
    def __init__(self) -> None:
        super().__init__()
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        self._QMediaPlayer = QMediaPlayer
        self._out = QAudioOutput()
        self._player = QMediaPlayer()
        self._player.setAudioOutput(self._out)
        self._pending_seek = 0

        # QMediaPlayer reports qint64; re-emit as int so our signal matches.
        self._player.positionChanged.connect(
            lambda ms: self.positionChanged.emit(int(ms))
        )
        self._player.durationChanged.connect(self._on_duration)
        self._player.playbackStateChanged.connect(self._on_state)
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(
            lambda err, msg="": self.errorOccurred.emit(str(msg) or T.cannot_play.format(name=""))
        )

    def _on_duration(self, ms: int) -> None:
        self.durationChanged.emit(ms)
        if self._pending_seek and ms > 0:
            self._player.setPosition(min(self._pending_seek, max(0, ms - 1000)))
            self._pending_seek = 0

    def _on_state(self, state: Any) -> None:
        self.playingChanged.emit(state == self._QMediaPlayer.PlaybackState.PlayingState)

    def _on_status(self, status: Any) -> None:
        S = self._QMediaPlayer.MediaStatus
        if status == S.EndOfMedia:
            self.ended.emit()
        elif status == S.InvalidMedia:
            self.errorOccurred.emit(
                T.cannot_play.format(name=os.path.basename(self._path)))

    def load(self, path: str, autoplay: bool = True, start_ms: int = 0) -> None:
        self._path = path
        self._pending_seek = start_ms
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.setPlaybackRate(self._speed)
        if autoplay:
            self._player.play()

    def play(self) -> None:
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def stop(self) -> None:
        self._player.stop()

    def seek(self, ms: int) -> None:
        self._player.setPosition(max(0, ms))

    def position(self) -> int:
        return int(self._player.position())

    def duration(self) -> int:
        return int(self._player.duration())

    def is_playing(self) -> bool:
        return self._player.playbackState() == self._QMediaPlayer.PlaybackState.PlayingState

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(100, value))
        # Qt takes a linear 0..1; convert so the slider feels natural.
        from PySide6.QtMultimedia import QAudio
        self._out.setVolume(QAudio.convertVolume(
            self._volume / 100.0,
            QAudio.VolumeScale.LogarithmicVolumeScale,
            QAudio.VolumeScale.LinearVolumeScale,
        ))

    def set_speed(self, value: float) -> None:
        self._speed = value
        self._player.setPlaybackRate(value)

    def release(self) -> None:
        self._player.stop()
        self._player.setSource(QUrl())


class VlcEngine(BaseEngine):
    """libVLC backend - unlocks the equalizer."""

    supports_eq = True

    def __init__(self) -> None:
        super().__init__()
        import vlc  # type: ignore

        self._vlc = vlc
        self._instance = vlc.Instance("--no-video", "--quiet")
        if self._instance is None:
            raise RuntimeError("libVLC instance failed")
        self._mp = self._instance.media_player_new()
        self._eq = None
        self._duration = 0
        self._playing = False
        self._pending_seek = 0

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    def _poll(self) -> None:
        state = self._mp.get_state()
        playing = state == self._vlc.State.Playing
        if playing != self._playing:
            self._playing = playing
            self.playingChanged.emit(playing)
        dur = int(self._mp.get_length())
        if dur > 0 and dur != self._duration:
            self._duration = dur
            self.durationChanged.emit(dur)
            if self._pending_seek:
                self._mp.set_time(min(self._pending_seek, max(0, dur - 1000)))
                self._pending_seek = 0
        pos = int(self._mp.get_time())
        if pos >= 0:
            self.positionChanged.emit(pos)
        if state == self._vlc.State.Ended:
            self._mp.stop()
            self.ended.emit()
        elif state == self._vlc.State.Error:
            self.errorOccurred.emit(
                T.cannot_play.format(name=os.path.basename(self._path)))

    def load(self, path: str, autoplay: bool = True, start_ms: int = 0) -> None:
        self._path = path
        self._duration = 0
        self._pending_seek = start_ms
        media = self._instance.media_new_path(path)
        self._mp.set_media(media)
        self._mp.audio_set_volume(self._volume)
        self._mp.set_rate(self._speed)
        if autoplay:
            self._mp.play()

    def play(self) -> None:
        self._mp.play()

    def pause(self) -> None:
        self._mp.set_pause(1)

    def stop(self) -> None:
        self._mp.stop()

    def seek(self, ms: int) -> None:
        self._mp.set_time(max(0, ms))

    def position(self) -> int:
        return max(0, int(self._mp.get_time()))

    def duration(self) -> int:
        return max(0, int(self._mp.get_length()))

    def is_playing(self) -> bool:
        return bool(self._mp.is_playing())

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(100, value))
        self._mp.audio_set_volume(self._volume)

    def set_speed(self, value: float) -> None:
        self._speed = value
        self._mp.set_rate(value)

    def set_eq_enabled(self, on: bool) -> None:
        if not on:
            self._mp.set_equalizer(None)
            self._eq = None
        elif self._eq is None:
            self._eq = self._vlc.libvlc_audio_equalizer_new()
            self._mp.set_equalizer(self._eq)

    def set_eq(self, preamp: float, bands: list[float]) -> None:
        if self._eq is None:
            self._eq = self._vlc.libvlc_audio_equalizer_new()
        self._vlc.libvlc_audio_equalizer_set_preamp(self._eq, float(preamp))
        for i, gain in enumerate(bands[:10]):
            self._vlc.libvlc_audio_equalizer_set_amp_at_index(self._eq, float(gain), i)
        self._mp.set_equalizer(self._eq)

    def release(self) -> None:
        self._timer.stop()
        self._mp.stop()


def vlc_available() -> bool:
    try:
        import vlc  # type: ignore  # noqa: F401
    except Exception:
        return False
    try:
        import vlc  # type: ignore
        inst = vlc.Instance("--no-video", "--quiet")
        return inst is not None
    except Exception:
        return False


def create_engine(preferred: str = "auto") -> BaseEngine:
    """Build the requested engine, always falling back to Qt.

    "auto" deliberately means Qt: it needs no external install and handles every
    format we care about. VLC is opt-in because its only advantage here is the
    equalizer, and it depends on libVLC being present.
    """
    if preferred == "vlc":
        try:
            return VlcEngine()
        except Exception:
            pass
    return QtEngine()
