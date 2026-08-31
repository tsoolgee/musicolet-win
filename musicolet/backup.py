"""Backup and restore, the way Musicolet does it.

Everything is keyed by file path rather than by database id, so a backup keeps
working after a full rescan or a move to another machine with the same library.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import __version__
from .config import settings
from .db import db

FORMAT = 1


def build() -> dict[str, Any]:
    """Collect everything worth keeping into a plain dictionary."""
    songs = {int(r["id"]): r["path"] for r in db.query("SELECT id, path FROM songs")}

    playlists = []
    for row in db.playlists():
        paths = [r["path"] for r in db.playlist_songs(int(row["id"]))]
        playlists.append({"name": row["name"], "songs": paths})

    queues = []
    for index in range(int(settings["queue_count"])):
        ids, current, position, name = db.load_queue(index)
        queues.append({
            "index": index,
            "name": name,
            "current": current,
            "position": position,
            "songs": [songs[i] for i in ids if i in songs],
        })

    stats = [
        {"path": r["path"], "play_count": int(r["play_count"]),
         "skip_count": int(r["skip_count"]), "last_played": float(r["last_played"]),
         "rating": int(r["rating"])}
        for r in db.query(
            "SELECT path, play_count, skip_count, last_played, rating FROM songs "
            "WHERE play_count > 0 OR skip_count > 0 OR rating > 0"
        )
    ]

    bookmarks = [
        {"path": r["path"], "position": int(r["bookmark"])}
        for r in db.bookmarked_songs()
    ]

    return {
        "format": FORMAT,
        "app": "MusicoletWin",
        "version": __version__,
        "created": time.time(),
        "settings": {k: settings.get(k) for k in (
            "folders", "excluded_folders", "min_duration", "theme", "accent",
            "volume", "speed", "repeat", "shuffle", "queue_count", "sort",
            "resume_on_start", "scan_on_start", "tray_on_close", "media_keys",
            "audio_backend", "eq_enabled", "eq_preamp", "eq_bands", "show_lyrics",
            "bookmark_threshold",
        )},
        "playlists": playlists,
        "queues": queues,
        "stats": stats,
        "bookmarks": bookmarks,
    }


def export_backup(path: str | Path) -> dict[str, int]:
    data = build()
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
    return {
        "playlists": len(data["playlists"]),
        "queues": sum(1 for q in data["queues"] if q["songs"]),
        "stats": len(data["stats"]),
        "bookmarks": len(data["bookmarks"]),
    }


def import_backup(path: str | Path, *, restore_settings: bool = True) -> dict[str, int]:
    """Merge a backup back in. Unknown paths are skipped, never invented."""
    data = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(data, dict) or data.get("app") != "MusicoletWin":
        raise ValueError("not a Musicolet backup")

    by_path = {r["path"]: int(r["id"]) for r in db.query("SELECT id, path FROM songs")}
    result = {"playlists": 0, "queues": 0, "stats": 0, "bookmarks": 0, "missing": 0}

    def ids_for(paths: list[str]) -> list[int]:
        out = []
        for p in paths:
            song_id = by_path.get(p)
            if song_id is None:
                result["missing"] += 1
            else:
                out.append(song_id)
        return out

    if restore_settings and isinstance(data.get("settings"), dict):
        for key, value in data["settings"].items():
            settings.set(key, value)
        settings.save()

    for entry in data.get("playlists", []):
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        song_ids = ids_for(list(entry.get("songs", [])))
        pid = db.playlist_id(name)
        if pid is None:
            pid = db.create_playlist(name)
        db.set_playlist_songs(pid, song_ids)
        result["playlists"] += 1

    for entry in data.get("queues", []):
        index = int(entry.get("index", -1))
        if index < 0:
            continue
        song_ids = ids_for(list(entry.get("songs", [])))
        db.save_queue(index, song_ids, int(entry.get("current", -1)),
                      int(entry.get("position", 0)), str(entry.get("name") or ""))
        if song_ids:
            result["queues"] += 1

    for entry in data.get("stats", []):
        song_id = by_path.get(entry.get("path", ""))
        if song_id is None:
            continue
        db.execute(
            "UPDATE songs SET play_count=?, skip_count=?, last_played=?, rating=? "
            "WHERE id=?",
            (int(entry.get("play_count", 0)), int(entry.get("skip_count", 0)),
             float(entry.get("last_played", 0)), int(entry.get("rating", 0)), song_id),
        )
        result["stats"] += 1

    for entry in data.get("bookmarks", []):
        song_id = by_path.get(entry.get("path", ""))
        if song_id is None:
            continue
        db.set_bookmark(song_id, int(entry.get("position", 0)))
        result["bookmarks"] += 1

    return result
