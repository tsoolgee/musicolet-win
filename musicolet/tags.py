"""Tag reading/writing and album-art extraction, built on mutagen."""
from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Any

import mutagen
from mutagen.aiff import AIFF
from mutagen.asf import ASF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, APIC, TALB, TCON, TCOM, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, USLT
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggvorbis import OggVorbis

from .config import ART_DIR

AUDIO_EXTS = {
    ".mp3", ".flac", ".m4a", ".m4b", ".mp4", ".aac", ".ogg", ".oga", ".opus",
    ".wma", ".wav", ".aiff", ".aif", ".ape", ".wv", ".mpc", ".mka", ".alac", ".dsf",
}
COVER_NAMES = (
    "cover", "folder", "front", "albumart", "album", "artwork", "thumb", "画像",
)
COVER_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")

_TRACK_RE = re.compile(r"^\s*(\d+)")


def _first(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else ""
    return str(value)


def _to_int(value: Any) -> int:
    text = _first(value)
    if not text:
        return 0
    m = _TRACK_RE.match(text)
    if not m:
        return 0
    try:
        return int(m.group(1))
    except ValueError:
        return 0


def _art_key(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def store_art(data: bytes) -> str:
    """Write picture bytes into the art cache and return its key."""
    if not data:
        return ""
    key = _art_key(data)
    target = ART_DIR / (key + ".img")
    if not target.exists():
        try:
            target.write_bytes(data)
        except OSError:
            return ""
    return key


def art_path(key: str) -> Path | None:
    if not key:
        return None
    p = ART_DIR / (key + ".img")
    return p if p.exists() else None


def folder_cover(folder: str) -> bytes:
    """Look for a cover image sitting next to the audio files."""
    try:
        entries = os.listdir(folder)
    except OSError:
        return b""
    lowered = {e.lower(): e for e in entries}
    for name in COVER_NAMES:
        for ext in COVER_EXTS:
            hit = lowered.get(name + ext)
            if hit:
                try:
                    data = (Path(folder) / hit).read_bytes()
                    if len(data) <= 8 * 1024 * 1024:
                        return data
                except OSError:
                    pass
    return b""


def embedded_art(audio: Any) -> bytes:
    """Pull the first embedded picture out of any mutagen file object."""
    try:
        if isinstance(audio, (MP3, AIFF)) or isinstance(getattr(audio, "tags", None), ID3):
            tags = audio.tags
            if tags:
                for key in tags.keys():
                    if key.startswith("APIC"):
                        return bytes(tags[key].data)
        if isinstance(audio, FLAC):
            if audio.pictures:
                return bytes(audio.pictures[0].data)
        if isinstance(audio, MP4):
            covers = audio.tags.get("covr") if audio.tags else None
            if covers:
                return bytes(covers[0])
        if isinstance(audio, ASF):
            pics = audio.tags.get("WM/Picture") if audio.tags else None
            if pics:
                raw = bytes(pics[0].value)
                idx = raw.find(b"\xff\xd8\xff")
                if idx == -1:
                    idx = raw.find(b"\x89PNG")
                return raw[idx:] if idx >= 0 else b""
        tags = getattr(audio, "tags", None)
        if tags is not None:
            for field in ("metadata_block_picture", "coverart"):
                vals = tags.get(field) if hasattr(tags, "get") else None
                if vals:
                    import base64
                    data = base64.b64decode(vals[0])
                    if field == "metadata_block_picture":
                        return bytes(Picture(data).data)
                    return data
    except Exception:
        pass
    return b""


def embedded_lyrics(audio: Any) -> str:
    try:
        tags = getattr(audio, "tags", None)
        if tags is None:
            return ""
        if isinstance(tags, ID3):
            for key in tags.keys():
                if key.startswith("USLT"):
                    return str(tags[key].text)
        if isinstance(audio, MP4):
            vals = tags.get("\xa9lyr")
            if vals:
                return str(vals[0])
        for field in ("LYRICS", "lyrics", "UNSYNCEDLYRICS", "WM/Lyrics"):
            try:
                vals = tags.get(field)
            except Exception:
                vals = None
            if vals:
                return _first(vals)
    except Exception:
        pass
    return ""


_TAG_MAP = {
    "title": ("TIT2", "\xa9nam", "TITLE", "Title"),
    "artist": ("TPE1", "\xa9ART", "ARTIST", "Author"),
    "album": ("TALB", "\xa9alb", "ALBUM", "WM/AlbumTitle"),
    "albumartist": ("TPE2", "aART", "ALBUMARTIST", "WM/AlbumArtist"),
    "genre": ("TCON", "\xa9gen", "GENRE", "WM/Genre"),
    "composer": ("TCOM", "\xa9wrt", "COMPOSER", "WM/Composer"),
    "date": ("TDRC", "\xa9day", "DATE", "WM/Year"),
    "track": ("TRCK", "trkn", "TRACKNUMBER", "WM/TrackNumber"),
    "disc": ("TPOS", "disk", "DISCNUMBER", "WM/PartOfSet"),
}


def _read_field(tags: Any, names: tuple[str, ...]) -> str:
    if tags is None:
        return ""
    for name in names:
        try:
            val = tags[name]
        except Exception:
            continue
        if val is None:
            continue
        if isinstance(val, list) and val and isinstance(val[0], tuple):
            return str(val[0][0])
        return _first(val)
    return ""


def read_song(path: str, folder_art: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Read one audio file into a library record. Returns None if unreadable."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    try:
        audio = mutagen.File(path)
    except Exception:
        audio = None
    if audio is None:
        return None

    tags = getattr(audio, "tags", None)
    info = getattr(audio, "info", None)
    folder = os.path.dirname(path)
    filename = os.path.basename(path)

    title = _read_field(tags, _TAG_MAP["title"]).strip()
    if not title:
        title = os.path.splitext(filename)[0]

    date = _read_field(tags, _TAG_MAP["date"])
    year = 0
    m = re.search(r"(\d{4})", date)
    if m:
        year = int(m.group(1))

    art_key = ""
    data = embedded_art(audio)
    if data:
        art_key = store_art(data)
    elif folder_art is not None:
        if folder in folder_art:
            art_key = folder_art[folder]
        else:
            art_key = store_art(folder_cover(folder))
            folder_art[folder] = art_key

    return {
        "path": path,
        "folder": folder,
        "filename": filename,
        "title": title,
        "artist": _read_field(tags, _TAG_MAP["artist"]).strip(),
        "album": _read_field(tags, _TAG_MAP["album"]).strip(),
        "albumartist": _read_field(tags, _TAG_MAP["albumartist"]).strip(),
        "genre": _read_field(tags, _TAG_MAP["genre"]).strip(),
        "composer": _read_field(tags, _TAG_MAP["composer"]).strip(),
        "track": _to_int(_read_field(tags, _TAG_MAP["track"])),
        "disc": _to_int(_read_field(tags, _TAG_MAP["disc"])),
        "year": year,
        "duration": int(getattr(info, "length", 0) or 0),
        "bitrate": int(getattr(info, "bitrate", 0) or 0),
        "samplerate": int(getattr(info, "sample_rate", 0) or 0),
        "channels": int(getattr(info, "channels", 0) or 0),
        "size": stat.st_size,
        "mtime": stat.st_mtime,
        "art_key": art_key,
        "lyrics": embedded_lyrics(audio),
        "date_added": time.time(),
    }


# --------------------------------------------------------------------------
# Writing tags back


def write_tags(path: str, values: dict[str, str], art: bytes | None = None,
               remove_art: bool = False) -> None:
    """Write tags to a file. `values` keys: title/artist/album/albumartist/genre/
    composer/track/disc/year/lyrics. Raises on failure."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".mp3", ".aiff", ".aif", ".wav"):
        _write_id3(path, values, art, remove_art)
    elif ext in (".m4a", ".mp4", ".m4b", ".aac", ".alac"):
        _write_mp4(path, values, art, remove_art)
    elif ext == ".flac":
        _write_flac(path, values, art, remove_art)
    else:
        _write_generic(path, values)


def _write_id3(path: str, v: dict[str, str], art: bytes | None, remove_art: bool) -> None:
    try:
        tags = ID3(path)
    except Exception:
        tags = ID3()
    mapping = {
        "title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2,
        "genre": TCON, "composer": TCOM,
    }
    for key, frame in mapping.items():
        if key in v:
            tags.setall(frame.__name__, [frame(encoding=3, text=v[key])] if v[key] else [])
    if "track" in v:
        tags.setall("TRCK", [TRCK(encoding=3, text=v["track"])] if v["track"] else [])
    if "disc" in v:
        tags.setall("TPOS", [TPOS(encoding=3, text=v["disc"])] if v["disc"] else [])
    if "year" in v:
        tags.setall("TDRC", [TDRC(encoding=3, text=v["year"])] if v["year"] else [])
    if "lyrics" in v:
        tags.delall("USLT")
        if v["lyrics"]:
            tags.add(USLT(encoding=3, lang="eng", desc="", text=v["lyrics"]))
    if remove_art:
        tags.delall("APIC")
    elif art:
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=_mime(art), type=3, desc="Cover", data=art))
    tags.save(path, v2_version=3)


def _write_mp4(path: str, v: dict[str, str], art: bytes | None, remove_art: bool) -> None:
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    mapping = {
        "title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb",
        "albumartist": "aART", "genre": "\xa9gen", "composer": "\xa9wrt",
        "year": "\xa9day", "lyrics": "\xa9lyr",
    }
    for key, atom in mapping.items():
        if key in v:
            if v[key]:
                tags[atom] = [v[key]]
            elif atom in tags:
                del tags[atom]
    for key, atom in (("track", "trkn"), ("disc", "disk")):
        if key in v:
            num = _to_int(v[key])
            if num:
                tags[atom] = [(num, 0)]
            elif atom in tags:
                del tags[atom]
    if remove_art and "covr" in tags:
        del tags["covr"]
    elif art:
        fmt = MP4Cover.FORMAT_PNG if art[:4] == b"\x89PNG" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(art, imageformat=fmt)]
    audio.save()


def _write_flac(path: str, v: dict[str, str], art: bytes | None, remove_art: bool) -> None:
    audio = FLAC(path)
    mapping = {
        "title": "TITLE", "artist": "ARTIST", "album": "ALBUM",
        "albumartist": "ALBUMARTIST", "genre": "GENRE", "composer": "COMPOSER",
        "year": "DATE", "track": "TRACKNUMBER", "disc": "DISCNUMBER",
        "lyrics": "LYRICS",
    }
    for key, field in mapping.items():
        if key in v:
            if v[key]:
                audio[field] = [v[key]]
            elif field in audio:
                del audio[field]
    if remove_art:
        audio.clear_pictures()
    elif art:
        audio.clear_pictures()
        pic = Picture()
        pic.data = art
        pic.type = 3
        pic.mime = _mime(art)
        audio.add_picture(pic)
    audio.save()


def _write_generic(path: str, v: dict[str, str]) -> None:
    audio = mutagen.File(path)
    if audio is None:
        raise RuntimeError("unsupported file")
    if audio.tags is None:
        try:
            audio.add_tags()
        except Exception:
            pass
    mapping = {
        "title": "title", "artist": "artist", "album": "album",
        "albumartist": "albumartist", "genre": "genre", "composer": "composer",
        "year": "date", "track": "tracknumber", "disc": "discnumber",
        "lyrics": "lyrics",
    }
    for key, field in mapping.items():
        if key in v and audio.tags is not None:
            try:
                if v[key]:
                    audio.tags[field] = [v[key]]
                elif field in audio.tags:
                    del audio.tags[field]
            except Exception:
                pass
    audio.save()


def _mime(data: bytes) -> str:
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"
