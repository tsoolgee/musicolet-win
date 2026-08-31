"""Multi-queue playback controller.

Musicolet's defining feature is several independent play queues that each keep
their own list, current track and playback position. This module models that and
drives the audio engine.
"""
from __future__ import annotations

import os
import random
import sqlite3
import time
from typing import Any, Sequence

from PySide6.QtCore import QObject, QTimer, Signal

from .config import settings
from .db import db
from .player import BaseEngine, create_engine
from .strings import T

REPEAT_OFF, REPEAT_ALL, REPEAT_ONE = "off", "all", "one"


class Queue:
    """One play queue: an ordered list of song ids plus a cursor."""

    def __init__(self, index: int, name: str = "") -> None:
        self.index = index
        self.name = name
        self.ids: list[int] = []
        self.current = -1
        self.position = 0          # ms into the current track
        self.shuffle_order: list[int] = []

    # -- basics -------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.ids)

    @property
    def display_name(self) -> str:
        return self.name or T.queue_n.format(n=self.index + 1)

    @property
    def current_id(self) -> int | None:
        if 0 <= self.current < len(self.ids):
            return self.ids[self.current]
        return None

    def clamp(self) -> None:
        if not self.ids:
            self.current = -1
        elif self.current >= len(self.ids):
            self.current = len(self.ids) - 1
        elif self.current < -1:
            self.current = -1

    # -- mutation -----------------------------------------------------------
    def replace(self, ids: Sequence[int], start: int = 0) -> None:
        self.ids = list(ids)
        self.current = start if 0 <= start < len(self.ids) else (0 if self.ids else -1)
        self.position = 0
        self.shuffle_order = []

    def append(self, ids: Sequence[int]) -> None:
        self.ids.extend(ids)
        if self.current < 0 and self.ids:
            self.current = 0
        self.shuffle_order = []

    def insert_next(self, ids: Sequence[int]) -> None:
        at = self.current + 1 if self.current >= 0 else 0
        self.ids[at:at] = list(ids)
        if self.current < 0 and self.ids:
            self.current = 0
        self.shuffle_order = []

    def remove_at(self, positions: Sequence[int]) -> bool:
        """Remove rows; returns True when the playing track was removed."""
        drop = sorted({p for p in positions if 0 <= p < len(self.ids)}, reverse=True)
        if not drop:
            return False
        hit_current = self.current in drop
        for p in drop:
            del self.ids[p]
            if not hit_current and p < self.current:
                self.current -= 1
        if hit_current:
            self.current = min(drop[-1], len(self.ids) - 1)
        self.clamp()
        self.shuffle_order = []
        return hit_current

    def move(self, src: int, dst: int) -> None:
        if not (0 <= src < len(self.ids)) or not (0 <= dst < len(self.ids)):
            return
        song = self.ids.pop(src)
        self.ids.insert(dst, song)
        if self.current == src:
            self.current = dst
        elif src < self.current <= dst:
            self.current -= 1
        elif dst <= self.current < src:
            self.current += 1
        self.shuffle_order = []

    def clear(self) -> None:
        self.ids.clear()
        self.current = -1
        self.position = 0
        self.shuffle_order = []

    # -- shuffle ------------------------------------------------------------
    def build_shuffle(self) -> None:
        order = list(range(len(self.ids)))
        random.shuffle(order)
        if self.current >= 0 and self.current in order:
            order.remove(self.current)
            order.insert(0, self.current)
        self.shuffle_order = order

    def shuffled_neighbour(self, step: int) -> int:
        if not self.shuffle_order or len(self.shuffle_order) != len(self.ids):
            self.build_shuffle()
        try:
            at = self.shuffle_order.index(self.current)
        except ValueError:
            at = 0
        return at + step

    # -- persistence --------------------------------------------------------
    def save(self) -> None:
        db.save_queue(self.index, self.ids, self.current, self.position, self.name)

    def load(self) -> None:
        self.ids, self.current, self.position, self.name = db.load_queue(self.index)
        self.clamp()


class PlaybackController(QObject):
    """Glues queues, the audio engine and the rest of the UI together."""

    currentChanged = Signal(object)      # sqlite3.Row | None
    playingChanged = Signal(bool)
    positionChanged = Signal(int, int)   # position ms, duration ms
    queueChanged = Signal(int)           # queue index
    activeQueueChanged = Signal(int)
    modeChanged = Signal()               # shuffle / repeat
    sleepTimerChanged = Signal(int)      # seconds remaining, 0 = off
    message = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        count = max(1, min(9, int(settings["queue_count"])))
        self.queues = [Queue(i) for i in range(count)]
        for q in self.queues:
            q.load()
        self.active = max(0, min(count - 1, int(settings["active_queue"])))
        self.repeat: str = settings["repeat"]
        self.shuffle: bool = bool(settings["shuffle"])
        self._current_row: sqlite3.Row | None = None
        self._duration = 0
        self._counted = False
        self._pending_autoplay = False

        self.engine: BaseEngine = create_engine(settings["audio_backend"])
        self._wire_engine()
        self.engine.set_volume(int(settings["volume"]))
        self.engine.set_speed(float(settings["speed"]))
        if settings["eq_enabled"] and self.engine.supports_eq:
            self.engine.set_eq_enabled(True)
            self.engine.set_eq(float(settings["eq_preamp"]), list(settings["eq_bands"]))

        self._sleep_left = 0
        self._sleep_finish_track = False
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setInterval(1000)
        self._sleep_timer.timeout.connect(self._tick_sleep)

        self._save_timer = QTimer(self)
        self._save_timer.setInterval(5000)
        self._save_timer.timeout.connect(self._persist)
        self._save_timer.start()

    # -- engine wiring ------------------------------------------------------
    def _wire_engine(self) -> None:
        self.engine.positionChanged.connect(self._on_position)
        self.engine.durationChanged.connect(self._on_duration)
        self.engine.playingChanged.connect(self._on_playing)
        self.engine.ended.connect(self._on_ended)
        self.engine.errorOccurred.connect(self._on_error)

    def switch_backend(self, name: str) -> None:
        was_playing = self.engine.is_playing()
        pos = self.engine.position()
        path = self.engine.path
        try:
            self.engine.release()
        except Exception:
            pass
        self.engine = create_engine(name)
        self._wire_engine()
        self.engine.set_volume(int(settings["volume"]))
        self.engine.set_speed(float(settings["speed"]))
        if settings["eq_enabled"] and self.engine.supports_eq:
            self.engine.set_eq_enabled(True)
            self.engine.set_eq(float(settings["eq_preamp"]), list(settings["eq_bands"]))
        if path:
            self.engine.load(path, autoplay=was_playing, start_ms=pos)

    # -- queue access -------------------------------------------------------
    @property
    def queue(self) -> Queue:
        return self.queues[self.active]

    def set_active_queue(self, index: int, autoplay: bool = True) -> None:
        if not (0 <= index < len(self.queues)) or index == self.active:
            return
        self.queue.position = self.engine.position()
        was_playing = self.engine.is_playing()
        self._persist()
        self.active = index
        settings["active_queue"] = index
        self.activeQueueChanged.emit(index)
        self.queueChanged.emit(index)
        q = self.queue
        if q.current_id is not None:
            self._load_current(autoplay=autoplay and was_playing, resume=q.position)
        else:
            self.engine.stop()
            self._current_row = None
            self.currentChanged.emit(None)

    def current_song(self) -> sqlite3.Row | None:
        return self._current_row

    def current_rows(self, index: int | None = None) -> list[sqlite3.Row]:
        q = self.queues[index if index is not None else self.active]
        return db.songs_by_ids(q.ids)

    # -- playing ------------------------------------------------------------
    def play_songs(self, song_ids: Sequence[int], start: int = 0,
                   queue_index: int | None = None) -> None:
        if not song_ids:
            return
        idx = self.active if queue_index is None else queue_index
        q = self.queues[idx]
        q.replace(song_ids, start)
        if idx != self.active:
            self.active = idx
            settings["active_queue"] = idx
            self.activeQueueChanged.emit(idx)
        if self.shuffle:
            q.build_shuffle()
        self.queueChanged.emit(idx)
        self._load_current(autoplay=True)

    def play_at(self, position: int) -> None:
        q = self.queue
        if 0 <= position < len(q.ids):
            q.current = position
            if self.shuffle:
                q.build_shuffle()
            self._load_current(autoplay=True)

    def play_next_of(self, song_ids: Sequence[int]) -> None:
        if not song_ids:
            return
        q = self.queue
        empty = not q.ids
        q.insert_next(song_ids)
        self.queueChanged.emit(self.active)
        if empty:
            self._load_current(autoplay=True)
        else:
            self.message.emit(T.added_next.format(n=len(song_ids)))

    def enqueue(self, song_ids: Sequence[int], queue_index: int | None = None) -> None:
        if not song_ids:
            return
        idx = self.active if queue_index is None else queue_index
        q = self.queues[idx]
        empty = not q.ids
        q.append(song_ids)
        self.queueChanged.emit(idx)
        if empty and idx == self.active:
            self._load_current(autoplay=True)
        else:
            self.message.emit(T.added_to.format(n=len(song_ids), name=q.display_name))

    def _load_current(self, autoplay: bool = True, resume: int = 0) -> None:
        q = self.queue
        song_id = q.current_id
        if song_id is None:
            self.engine.stop()
            self._current_row = None
            self.currentChanged.emit(None)
            return
        row = db.song(song_id)
        if row is None:
            q.remove_at([q.current])
            self.queueChanged.emit(self.active)
            if q.current_id is not None:
                self._load_current(autoplay)
            return
        if not os.path.exists(row["path"]):
            self.message.emit(T.missing_file.format(name=row["filename"]))
            if len(q.ids) > 1:
                q.remove_at([q.current])
                self.queueChanged.emit(self.active)
                self._load_current(autoplay)
            return

        self._current_row = row
        self._counted = False
        self._duration = int(row["duration"]) * 1000
        start = resume
        if not start and int(row["duration"]) >= int(settings["bookmark_threshold"]):
            start = db.bookmark(int(row["id"]))
        self.engine.load(row["path"], autoplay=autoplay, start_ms=start)
        q.position = start
        self.currentChanged.emit(row)
        self.positionChanged.emit(start, self._duration)

    # -- transport ----------------------------------------------------------
    def toggle(self) -> None:
        if self.engine.is_playing():
            self.engine.pause()
            self._store_bookmark()
        elif self._current_row is not None:
            self.engine.play()
        elif self.queue.ids:
            self._load_current(autoplay=True)

    def play(self) -> None:
        if not self.engine.is_playing():
            self.toggle()

    def pause(self) -> None:
        if self.engine.is_playing():
            self.toggle()

    def stop(self) -> None:
        self._store_bookmark()
        self.engine.stop()

    def next(self, user: bool = True) -> None:
        q = self.queue
        if not q.ids:
            return
        if user and self._current_row is not None and not self._counted:
            db.bump_skip(int(self._current_row["id"]))
        nxt = self._neighbour(1, user)
        if nxt is None:
            self.engine.stop()
            self.engine.seek(0)
            return
        q.current = nxt
        self._load_current(autoplay=True)

    def previous(self) -> None:
        q = self.queue
        if not q.ids:
            return
        if self.engine.position() > 4000:
            self.engine.seek(0)
            return
        prv = self._neighbour(-1, True)
        if prv is None:
            self.engine.seek(0)
            return
        q.current = prv
        self._load_current(autoplay=True)

    def _neighbour(self, step: int, user: bool) -> int | None:
        q = self.queue
        n = len(q.ids)
        if n == 0:
            return None
        if self.repeat == REPEAT_ONE and not user:
            return q.current
        if self.shuffle:
            at = q.shuffled_neighbour(step)
            if at < 0 or at >= n:
                if self.repeat == REPEAT_ALL or user:
                    q.build_shuffle()
                    return q.shuffle_order[0] if q.shuffle_order else None
                return None
            return q.shuffle_order[at]
        nxt = q.current + step
        if nxt < 0:
            return n - 1 if (self.repeat == REPEAT_ALL or user) else None
        if nxt >= n:
            return 0 if (self.repeat == REPEAT_ALL or user) else None
        return nxt

    def seek(self, ms: int) -> None:
        self.engine.seek(ms)

    def seek_relative(self, delta_ms: int) -> None:
        self.engine.seek(max(0, self.engine.position() + delta_ms))

    # -- modes --------------------------------------------------------------
    def set_shuffle(self, on: bool) -> None:
        self.shuffle = on
        settings["shuffle"] = on
        if on:
            self.queue.build_shuffle()
        self.modeChanged.emit()

    def cycle_repeat(self) -> None:
        order = [REPEAT_OFF, REPEAT_ALL, REPEAT_ONE]
        self.repeat = order[(order.index(self.repeat) + 1) % 3]
        settings["repeat"] = self.repeat
        self.modeChanged.emit()

    def set_volume(self, value: int) -> None:
        settings["volume"] = int(value)
        self.engine.set_volume(int(value))

    def set_speed(self, value: float) -> None:
        settings["speed"] = float(value)
        self.engine.set_speed(float(value))

    def apply_eq(self, enabled: bool, preamp: float, bands: list[float]) -> None:
        settings["eq_enabled"] = enabled
        settings["eq_preamp"] = preamp
        settings["eq_bands"] = bands
        if self.engine.supports_eq:
            self.engine.set_eq_enabled(enabled)
            if enabled:
                self.engine.set_eq(preamp, bands)

    # -- queue editing ------------------------------------------------------
    def remove_from_queue(self, positions: Sequence[int]) -> None:
        q = self.queue
        was_playing = self.engine.is_playing()
        hit = q.remove_at(positions)
        self.queueChanged.emit(self.active)
        if hit:
            if q.current_id is None:
                self.engine.stop()
                self._current_row = None
                self.currentChanged.emit(None)
            else:
                self._load_current(autoplay=was_playing)

    def move_in_queue(self, src: int, dst: int) -> None:
        self.queue.move(src, dst)
        self.queueChanged.emit(self.active)

    def clear_queue(self, index: int | None = None) -> None:
        idx = self.active if index is None else index
        self.queues[idx].clear()
        self.queueChanged.emit(idx)
        if idx == self.active:
            self.engine.stop()
            self._current_row = None
            self.currentChanged.emit(None)

    def rename_queue(self, index: int, name: str) -> None:
        self.queues[index].name = name.strip()
        self.queueChanged.emit(index)
        self.activeQueueChanged.emit(self.active)

    def reload_queues(self) -> None:
        """Re-read every queue from the database (used after a restore)."""
        was_playing = self.engine.is_playing()
        for q in self.queues:
            q.load()
        self.active = max(0, min(len(self.queues) - 1, int(settings["active_queue"])))
        for q in self.queues:
            self.queueChanged.emit(q.index)
        self.activeQueueChanged.emit(self.active)
        if self.queue.current_id is None:
            self.engine.stop()
            self._current_row = None
            self.currentChanged.emit(None)
        else:
            self._load_current(autoplay=was_playing, resume=self.queue.position)

    # -- sleep timer --------------------------------------------------------
    def start_sleep_timer(self, minutes: int, finish_track: bool = True) -> None:
        self._sleep_left = max(0, int(minutes * 60))
        self._sleep_finish_track = finish_track
        if self._sleep_left:
            self._sleep_timer.start()
        else:
            self._sleep_timer.stop()
        self.sleepTimerChanged.emit(self._sleep_left)

    def cancel_sleep_timer(self) -> None:
        self._sleep_left = 0
        self._sleep_timer.stop()
        self.sleepTimerChanged.emit(0)

    @property
    def sleep_seconds_left(self) -> int:
        return self._sleep_left

    def _tick_sleep(self) -> None:
        if self._sleep_left <= 0:
            self._sleep_timer.stop()
            return
        self._sleep_left -= 1
        self.sleepTimerChanged.emit(self._sleep_left)
        if self._sleep_left == 0:
            self._sleep_timer.stop()
            if self._sleep_finish_track:
                self._sleep_finish_track = False
                self._sleep_left = -1     # pause when this track ends
            else:
                self.pause()
                self.message.emit(T.sleep_paused)

    # -- engine callbacks ---------------------------------------------------
    def _on_position(self, ms: int) -> None:
        self.queue.position = ms
        self.positionChanged.emit(ms, self._duration or self.engine.duration())
        if not self._counted and self._current_row is not None:
            dur = self._duration or self.engine.duration()
            if dur and (ms > dur * 0.5 or ms > 120_000):
                self._counted = True
                db.bump_play(int(self._current_row["id"]))

    def _on_duration(self, ms: int) -> None:
        if ms > 0:
            self._duration = ms
        self.positionChanged.emit(self.engine.position(), self._duration)

    def _on_playing(self, playing: bool) -> None:
        self.playingChanged.emit(playing)

    def _on_ended(self) -> None:
        if self._current_row is not None:
            db.clear_bookmark(int(self._current_row["id"]))
        if self._sleep_left == -1:
            self._sleep_left = 0
            self.sleepTimerChanged.emit(0)
            self.engine.stop()
            self.message.emit(T.sleep_stopped)
            return
        if self.repeat == REPEAT_ONE:
            self.engine.seek(0)
            self.engine.play()
            return
        self.next(user=False)

    def _on_error(self, message: str) -> None:
        self.message.emit(message)

    # -- persistence --------------------------------------------------------
    def _store_bookmark(self) -> None:
        row = self._current_row
        if row is None:
            return
        pos = self.engine.position()
        if int(row["duration"]) >= int(settings["bookmark_threshold"]) and pos > 15000:
            db.set_bookmark(int(row["id"]), pos)

    def _persist(self) -> None:
        q = self.queue
        q.position = self.engine.position()
        q.save()

    def persist_all(self) -> None:
        """Flush every queue to the database (before a backup, say)."""
        self.queue.position = self.engine.position()
        for q in self.queues:
            q.save()

    def shutdown(self) -> None:
        self._store_bookmark()
        self._save_timer.stop()
        for q in self.queues:
            q.save()
        settings["active_queue"] = self.active
        settings["repeat"] = self.repeat
        settings["shuffle"] = self.shuffle
        settings.save()
        try:
            self.engine.release()
        except Exception:
            pass


def format_time(ms: int) -> str:
    if ms is None or ms < 0:
        ms = 0
    total = int(ms // 1000)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_duration_secs(seconds: int) -> str:
    return format_time(int(seconds) * 1000)
