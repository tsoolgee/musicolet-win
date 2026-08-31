"""Colour palettes and the stylesheet built from them."""
from __future__ import annotations

from PySide6.QtGui import QColor

PALETTES: dict[str, dict[str, str]] = {
    # Tuned to match Musicolet's own dark surfaces.
    "dark": {
        "bg": "#121212",
        "surface": "#1b1b1b",
        "surface2": "#242424",
        "surface3": "#303030",
        "text": "#ffffff",
        "text_dim": "#b3b3b3",
        "text_faint": "#7a7a7a",
        "border": "#2b2b2b",
        "shadow": "#000000",
    },
    "black": {
        "bg": "#000000",
        "surface": "#0a0a0a",
        "surface2": "#151515",
        "surface3": "#202020",
        "text": "#ffffff",
        "text_dim": "#adadad",
        "text_faint": "#6f6f6f",
        "border": "#1f1f1f",
        "shadow": "#000000",
    },
    "light": {
        "bg": "#f5f6f5",
        "surface": "#ffffff",
        "surface2": "#eceeec",
        "surface3": "#dfe3e0",
        "text": "#141714",
        "text_dim": "#5a615c",
        "text_faint": "#8b918d",
        "border": "#d5dad7",
        "shadow": "#c8cdc9",
    },
}

# Musicolet's launcher icon is #65ffa0 - that spring green is the app's identity.
MUSICOLET_GREEN = "#65ffa0"

ACCENTS = [
    ("Musicolet", MUSICOLET_GREEN),
    ("Sunset", "#ff7043"),
    ("Amber", "#ffb300"),
    ("Ocean", "#3d9bff"),
    ("Violet", "#a06bff"),
    ("Rose", "#ff5c8a"),
    ("Lime", "#a4d43a"),
    ("Slate", "#8c9bb0"),
]


class Theme:
    def __init__(self, name: str = "dark", accent: str = MUSICOLET_GREEN) -> None:
        self.name = name if name in PALETTES else "dark"
        self.accent = accent
        self.colors = dict(PALETTES[self.name])
        self.colors["accent"] = accent
        self.colors["accent_dim"] = self.mix(accent, self.colors["bg"], 0.45)
        self.colors["accent_soft"] = self.mix(accent, self.colors["surface"], 0.18)
        self.colors["on_accent"] = "#101114" if self.is_bright(accent) else "#ffffff"
        self.colors["hover"] = self.mix(self.colors["text"], self.colors["surface"], 0.08)
        self.colors["selected"] = self.mix(accent, self.colors["surface"], 0.22)

    @property
    def is_light(self) -> bool:
        return self.name == "light"

    @staticmethod
    def is_bright(color: str) -> bool:
        c = QColor(color)
        return (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000 > 150

    @staticmethod
    def mix(a: str, b: str, ratio: float) -> str:
        ca, cb = QColor(a), QColor(b)
        return QColor(
            int(ca.red() * ratio + cb.red() * (1 - ratio)),
            int(ca.green() * ratio + cb.green() * (1 - ratio)),
            int(ca.blue() * ratio + cb.blue() * (1 - ratio)),
        ).name()

    def c(self, key: str) -> str:
        return self.colors.get(key, "#ff00ff")

    def stylesheet(self) -> str:
        return STYLE.format(**self.colors)


STYLE = """
* {{ outline: 0; }}

QWidget {{
    background: {bg};
    color: {text};
    font-family: "Segoe UI", "Noto Sans Hebrew", "Segoe UI Emoji", sans-serif;
    font-size: 10.5pt;
}}
QMainWindow, QDialog {{ background: {bg}; }}
QLabel {{ background: transparent; }}
QToolTip {{
    background: {surface3}; color: {text};
    border: 1px solid {border}; padding: 5px 8px; border-radius: 5px;
}}

/* ---- Buttons ---------------------------------------------------------- */
QPushButton {{
    background: {surface2};
    border: 1px solid {border};
    border-radius: 7px;
    padding: 7px 15px;
    color: {text};
}}
QPushButton:hover  {{ background: {surface3}; }}
QPushButton:pressed {{ background: {surface}; }}
QPushButton:disabled {{ color: {text_faint}; background: {surface}; }}
QPushButton[accent="true"] {{
    background: {accent}; color: {on_accent}; border: none; font-weight: 600;
}}
QPushButton[accent="true"]:hover {{ background: {accent_soft}; color: {text}; }}
QPushButton[flat="true"] {{ background: transparent; border: none; padding: 6px 10px; }}
QPushButton[flat="true"]:hover {{ background: {surface2}; }}

QToolButton {{
    background: transparent; border: none; border-radius: 8px; padding: 6px;
}}
QToolButton:hover  {{ background: {surface2}; }}
QToolButton:pressed {{ background: {surface3}; }}
QToolButton:checked {{ background: {selected}; }}
QToolButton::menu-indicator {{ image: none; }}

/* ---- Text inputs ------------------------------------------------------ */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {surface2};
    border: 1px solid {border};
    border-radius: 7px;
    padding: 6px 9px;
    selection-background-color: {accent};
    selection-color: {on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {accent}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {surface2}; border: 1px solid {border};
    selection-background-color: {selected}; padding: 4px;
}}

/* ---- Lists / trees ---------------------------------------------------- */
QListView, QTreeView, QTableView, QListWidget, QTreeWidget {{
    background: {bg};
    border: none;
    alternate-background-color: {surface};
    selection-background-color: {selected};
    selection-color: {text};
}}
QListView::item, QTreeView::item, QListWidget::item {{
    padding: 3px; border-radius: 6px;
}}
QListView::item:hover, QTreeView::item:hover, QListWidget::item:hover {{ background: {hover}; }}
QListView::item:selected, QTreeView::item:selected, QListWidget::item:selected {{
    background: {selected}; color: {text};
}}
QHeaderView::section {{
    background: {surface}; color: {text_dim};
    border: none; border-bottom: 1px solid {border}; padding: 6px 8px;
}}

/* ---- Scrollbars ------------------------------------------------------- */
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {surface3}; border-radius: 5px; min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: {accent_dim}; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {surface3}; border-radius: 5px; min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{ background: {accent_dim}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---- Sliders ---------------------------------------------------------- */
QSlider::groove:horizontal {{
    height: 4px; background: {surface3}; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {accent}; width: 13px; height: 13px;
    margin: -5px 0; border-radius: 6px;
}}
QSlider::handle:horizontal:hover {{ background: {text}; }}
QSlider::groove:vertical {{ width: 4px; background: {surface3}; border-radius: 2px; }}
QSlider::add-page:vertical {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:vertical {{
    background: {accent}; width: 13px; height: 13px; margin: 0 -5px; border-radius: 6px;
}}

/* ---- Tabs ------------------------------------------------------------- */
QTabWidget::pane {{ border: none; background: {bg}; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent; color: {text_dim};
    padding: 9px 16px; margin-right: 2px;
    border: none; border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {accent}; border-bottom: 2px solid {accent}; }}
QTabBar::tab:hover:!selected {{ color: {text}; }}

/* ---- Menus ------------------------------------------------------------ */
QMenu {{
    background: {surface2}; border: 1px solid {border};
    border-radius: 9px; padding: 6px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {selected}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}

/* ---- Misc ------------------------------------------------------------- */
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid {text_faint}; background: {surface2};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {accent}; border: 1px solid {accent};
}}
QRadioButton::indicator {{ border-radius: 9px; }}
QProgressBar {{
    background: {surface2}; border: none; border-radius: 4px;
    height: 6px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
QSplitter::handle {{ background: {border}; }}
QGroupBox {{
    border: 1px solid {border}; border-radius: 9px;
    margin-top: 14px; padding-top: 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 12px; padding: 0 5px; color: {text_dim};
}}
QStatusBar {{ background: {surface}; color: {text_dim}; }}
QStatusBar::item {{ border: none; }}

/* ---- Named widgets ---------------------------------------------------- */
#PlayerBar {{ background: {surface}; border-top: 1px solid {border}; }}
#TopBar {{ background: {surface}; }}
#NowPlaying {{ background: {bg}; }}
#SectionTitle {{ color: {text_dim}; font-size: 9.5pt; font-weight: 600; }}
#BigTitle {{ font-size: 16pt; font-weight: 600; }}
#Subtle {{ color: {text_dim}; }}
#Faint {{ color: {text_faint}; font-size: 9pt; }}
#Chip {{
    background: {surface2}; border: 1px solid {border};
    border-radius: 13px; padding: 5px 13px; color: {text_dim};
}}
#Chip:hover {{ background: {surface3}; color: {text}; }}
#Chip[active="true"] {{
    background: {accent}; color: {on_accent}; border: 1px solid {accent}; font-weight: 600;
}}
#Card {{ background: {surface}; border: 1px solid {border}; border-radius: 11px; }}
#Empty {{ color: {text_faint}; font-size: 11pt; }}
#UpdateBanner {{
    background: {accent_soft};
    border-bottom: 1px solid {accent};
}}
#UpdateBanner QLabel {{ color: {text}; font-weight: 600; }}
#SelectionBar {{ background: {accent_soft}; border-bottom: 1px solid {accent}; }}
#SelectionBar QLabel {{ color: {text}; }}
#Credit {{ color: {accent}; font-weight: 600; }}
#Credit:hover {{ color: {text}; }}
"""
