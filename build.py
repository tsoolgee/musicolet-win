#!/usr/bin/env python3
"""Build Musicolet for Windows into a single .exe.

    python build.py            # onefile, no console
    python build.py --dir      # folder build (starts faster)
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
RESOURCES = ROOT / "musicolet" / "resources"
ICON = RESOURCES / "app.ico"

# Qt ships far more than a music player needs; leaving these out roughly halves
# the executable.
EXCLUDES = [
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.Qt3DCore",
    "PySide6.Qt3DRender", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtDesigner", "PySide6.QtUiTools", "PySide6.QtHelp", "PySide6.QtTest",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtStateMachine",
    "PySide6.QtHttpServer", "PySide6.QtNetworkAuth",
    "tkinter", "unittest", "pydoc", "doctest", "test", "lib2to3",
    "numpy", "PIL", "matplotlib", "setuptools", "pip",
]


def make_icon() -> Path:
    """Render the app logo into a multi-size .ico."""
    RESOURCES.mkdir(parents=True, exist_ok=True)
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    sys.path.insert(0, str(ROOT))
    from musicolet import icons
    from musicolet.theme import MUSICOLET_GREEN

    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(icons.logo_pixmap(size, MUSICOLET_GREEN))
    if not icon.pixmap(256, 256).save(str(ICON), "ICO"):
        raise SystemExit("could not write " + str(ICON))
    del app
    return ICON


def main() -> int:
    onefile = "--dir" not in sys.argv
    make_icon()
    print("icon:", ICON)

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name", "Musicolet",
        "--icon", str(ICON),
        "--add-data", f"{RESOURCES}{';'}resources",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
    ]
    args.append("--onefile" if onefile else "--onedir")
    for module in EXCLUDES:
        args += ["--exclude-module", module]
    args.append(str(ROOT / "run.py"))

    print(" ".join(args))
    result = subprocess.run(args, cwd=str(ROOT))
    if result.returncode == 0:
        exe = ROOT / "dist" / ("Musicolet.exe" if onefile else "Musicolet/Musicolet.exe")
        if exe.exists():
            print(f"\nBuilt {exe}  ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
