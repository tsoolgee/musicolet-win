"""Application paths and persisted settings."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from . import APP_ID


def _app_dir() -> Path:
    """Where the program itself lives."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _hide(path: Path) -> None:
    """Mark a folder hidden, the way a portable app's data folder should be."""
    if os.name != "nt":
        return
    try:
        import ctypes
        FILE_ATTRIBUTE_HIDDEN = 0x02
        ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN)
    except Exception:
        pass


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def _roaming_dir() -> Path:
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    return Path(root) / APP_ID


def _portable_dir() -> Path:
    return _app_dir() / "DATA"


def portable_marker() -> Path:
    """The file whose presence says "keep my data next to the program"."""
    return _app_dir() / "portable.flag"


def is_portable() -> bool:
    return portable_marker().is_file() and _writable(_portable_dir())


def _base_dir() -> Path:
    """Where everything is kept.

    The user folder by default, the way a normal Windows program behaves.
    Portable mode is a deliberate choice made inside the program: it drops a
    marker beside the executable, and only then is the hidden DATA folder used.
    """
    if is_portable():
        portable = _portable_dir()
        _hide(portable)
        return portable
    return _roaming_dir()


DATA_FILES = ("library.db", "settings.json")


def copy_data(source: Path, target: Path) -> None:
    """Copy a data folder somewhere else, database included, safely."""
    import shutil
    if source.resolve() == target.resolve():
        return          # already there: switching back before a restart
    target.mkdir(parents=True, exist_ok=True)
    old_db = source / "library.db"
    if old_db.is_file():
        try:
            # A live database is a database plus a write-ahead log, and copying
            # the two as plain files can catch them out of step. Ask SQLite.
            import sqlite3
            src = sqlite3.connect(str(old_db))
            dst = sqlite3.connect(str(target / "library.db"))
            with dst:
                src.backup(dst)
            dst.close()
            src.close()
        except Exception:
            shutil.copy2(old_db, target / "library.db")
    settings_file = source / "settings.json"
    if settings_file.is_file():
        shutil.copy2(settings_file, target / "settings.json")
    art = source / "artcache"
    if art.is_dir():
        shutil.copytree(art, target / "artcache", dirs_exist_ok=True)


DATA_DIR = _base_dir()
ART_DIR = DATA_DIR / "artcache"
DB_PATH = DATA_DIR / "library.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
ART_DIR.mkdir(parents=True, exist_ok=True)


def resource_dir() -> Path:
    """Directory holding bundled resources (works frozen and from source)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "resources"
    return Path(__file__).parent / "resources"


def default_music_folders() -> list[str]:
    candidates = []
    profile = Path(os.path.expanduser("~"))
    for name in ("Music", "Musik", "Musique", "מוזיקה"):
        p = profile / name
        if p.is_dir():
            candidates.append(str(p))
    return candidates or [str(profile)]


DEFAULTS: dict[str, Any] = {
    "folders": [],
    "excluded_folders": [],
    "min_duration": 20,            # seconds; shorter files are treated as clips
    "theme": "dark",               # dark | black | light
    "accent": "#65ffa0",
    "volume": 80,
    "speed": 1.0,
    "repeat": "off",               # off | all | one
    "shuffle": False,
    "active_queue": 0,
    "queue_count": 5,
    "last_tab": 0,
    "sort": {},
    "resume_on_start": True,
    "scan_on_start": True,
    "tray_on_close": True,
    "media_keys": True,
    "audio_backend": "auto",       # auto | qt | vlc
    "eq_enabled": False,
    "eq_preamp": 0.0,
    "eq_bands": [0.0] * 10,
    "crossfade": 0,                # seconds, 0 = off
    "gapless": True,
    "show_lyrics": True,
    "auto_update": True,
    "invert_page_drag": False,   # flip which way a sideways drag turns

    "art_tap_action": "ask",   # ask | none | playpause | next | previous | lyrics | queue | info
    "window_geometry": "",
    "bookmark_threshold": 600,     # files longer than this remember their position
}


class Settings:
    """Tiny JSON-backed settings store."""

    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self._data: dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except Exception:
            raw = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                self._data[key] = value
        if not self._data.get("folders"):
            self._data["folders"] = default_music_folders()

    def save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def update(self, **kwargs: Any) -> None:
        self._data.update(kwargs)

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)


settings = Settings()


def switch_storage(to_portable: bool) -> Path:
    """Move the data to the other location and return where it now lives.

    The folder in use stays untouched, because it is open: the copy goes to
    the new place and the marker decides which one the next start reads.
    """
    target = _portable_dir() if to_portable else _roaming_dir()
    if to_portable and not _writable(target):
        raise OSError(f"cannot write to {target}")
    copy_data(DATA_DIR, target)
    if to_portable:
        _hide(target)
        portable_marker().write_text(
            "This file keeps Musicolet's data in the DATA folder beside it.\n",
            encoding="utf-8",
        )
    else:
        marker = portable_marker()
        if marker.is_file():
            marker.unlink()
    return target
