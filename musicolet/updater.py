"""Self-update against GitHub releases.

A frozen build cannot overwrite its own .exe while it is running, so the new
file is downloaded alongside it and a tiny batch script does the swap once the
process has exited, then starts the new version.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__

REPO = "tsoolgee/musicolet-win"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
TIMEOUT = 20
USER_AGENT = f"MusicoletWin/{__version__}"


@dataclass
class Release:
    version: str
    tag: str
    notes: str
    url: str
    asset_name: str
    asset_url: str
    asset_size: int


def _version_tuple(text: str) -> tuple[int, ...]:
    digits = []
    for part in text.strip().lstrip("vV").replace("-", ".").split("."):
        number = "".join(ch for ch in part if ch.isdigit())
        if not number:
            break
        digits.append(int(number))
    return tuple(digits) or (0,)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return _version_tuple(candidate) > _version_tuple(current)


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_exe() -> Path:
    return Path(sys.executable if frozen() else sys.argv[0]).resolve()


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    })


def fetch_latest() -> Release | None:
    """Ask GitHub for the newest release. Returns None when there is none."""
    with urllib.request.urlopen(_request(API), timeout=TIMEOUT) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("draft"):
        return None
    tag = str(payload.get("tag_name") or "")
    if not tag:
        return None

    asset_name = asset_url = ""
    asset_size = 0
    for asset in payload.get("assets", []):
        name = str(asset.get("name", ""))
        if name.lower().endswith(".exe"):
            asset_name = name
            asset_url = str(asset.get("browser_download_url", ""))
            asset_size = int(asset.get("size") or 0)
            break

    return Release(
        version=tag.lstrip("vV"),
        tag=tag,
        notes=str(payload.get("body") or "").strip(),
        url=str(payload.get("html_url") or RELEASES_URL),
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
    )


def download(release: Release, on_progress: Callable[[int, int], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> Path:
    """Download the release .exe to a temp file and return its path."""
    if not release.asset_url:
        raise RuntimeError("release has no .exe asset")
    target = Path(tempfile.gettempdir()) / f"Musicolet-{release.version}.exe"
    total = release.asset_size
    done = 0
    with urllib.request.urlopen(_request(release.asset_url), timeout=TIMEOUT) as response:
        if not total:
            total = int(response.headers.get("Content-Length") or 0)
        with open(target, "wb") as fh:
            while True:
                if cancelled is not None and cancelled():
                    raise RuntimeError("cancelled")
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
    if total and done < total:
        raise RuntimeError("download was cut short")
    return target


SWAP_SCRIPT = """@echo off
setlocal
set "TARGET=%~1"
set "SOURCE=%~2"
rem Wait for the old process to let go of the file.
for /L %%i in (1,1,60) do (
    move /Y "%SOURCE%" "%TARGET%" >nul 2>&1 && goto :done
    ping -n 2 127.0.0.1 >nul
)
echo Could not replace "%TARGET%".
exit /b 1
:done
start "" "%TARGET%"
del "%~f0" >nul 2>&1
"""


def apply_update(downloaded: Path, target: Path | None = None) -> None:
    """Hand the swap to a detached batch file and let this process exit."""
    target = target or current_exe()
    script = Path(tempfile.gettempdir()) / "musicolet-update.cmd"
    script.write_text(SWAP_SCRIPT, encoding="ascii")
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    subprocess.Popen(
        ["cmd", "/c", str(script), str(target), str(downloaded)],
        creationflags=flags, close_fds=True,
    )
