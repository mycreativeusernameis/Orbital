"""Application stylesheet generated from design tokens."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTemporaryDir

from orbital.gui.theme import icons
from orbital.gui.theme.fonts import mono_family
from orbital.gui.theme.tokens import COLORS as C
from orbital.gui.theme.tokens import rgba

_ICON_DIR: QTemporaryDir | None = None


def _icon_files() -> dict[str, str]:
    """Write the few icons that QSS needs as files (kept for the app's lifetime)."""
    global _ICON_DIR
    if _ICON_DIR is None:
        _ICON_DIR = QTemporaryDir()
    base = Path(_ICON_DIR.path())
    files: dict[str, str] = {}
    for key, (name, color, size) in {
        "chevron": ("chevron-down", C.text_secondary, 14),
        "check": ("ok", C.text, 14),
    }.items():
        path = base / f"{key}.png"
        if not path.exists():
            icons.pixmap(name, color, size).save(str(path))
        files[key] = path.as_posix()
    return files


def build_stylesheet() -> str:
    files = _icon_files()
    mono = mono_family()
    return f"""
* {{ outline: none; }}
QMainWindow, QDialog {{ background: {C.window}; }}
QWidget {{ color: {C.text}; selection-background-color: {rgba(C.blue, 0.35)}; selection-color: {C.text}; }}
QFrame[role="panel"], QWidget[role="panel"] {{ background: {C.surface_1}; }}
QFrame[role="card"] {{ background: {C.surface_2}; border: 1px solid {C.border}; border-radius: 8px; }}
QFrame[role="divider"] {{ background: {C.border}; border: none; min-height: 1px; max-height: 1px; }}
QFrame[role="vdivider"] {{ background: {C.border}; border: none; min-width: 1px; max-width: 1px; }}

QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {C.text_muted}; }}
QLabel[role="secondary"] {{ color: {C.text_secondary}; }}
QLabel[role="error"] {{ color: {C.red}; }}
QLabel[role="mono"] {{ font-family: "{mono}"; }}

QToolTip {{
    background: {C.surface_3}; color: {C.text}; border: 1px solid {C.border_strong};
    border-radius: 6px; padding: 6px 8px;
}}

QSplitter::handle {{ background: {C.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QSplitter::handle:hover {{ background: {C.blue}; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 2px 2px; }}
QScrollBar::handle:vertical {{ background: {C.surface_4}; border-radius: 3px; min-height: 28px; margin: 0 2px; }}
QScrollBar::handle:horizontal {{ background: {C.surface_4}; border-radius: 3px; min-width: 28px; margin: 2px 0; }}
QScrollBar::handle:hover {{ background: {C.border_strong}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QLineEdit, QPlainTextEdit, QTextEdit {{
    background: {C.surface_3}; border: 1px solid {C.border}; border-radius: 5px;
    padding: 5px 8px; color: {C.text};
}}
QLineEdit:hover, QPlainTextEdit:hover {{ border-color: {C.border_strong}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {C.blue}; background: {C.surface_2}; }}
QLineEdit:disabled {{ color: {C.text_disabled}; }}
QLineEdit[invalid="true"] {{ border-color: {C.red}; background: {rgba(C.red, 0.08)}; }}
QLineEdit:read-only {{ background: {C.surface_2}; color: {C.text_secondary}; border-color: {C.border}; }}
QLineEdit[role="heading"] {{
    background: transparent; border: 1px solid transparent; padding: 2px 4px;
    font-size: 15px; font-weight: 600;
}}
QLineEdit[role="heading"]:hover {{ border-color: {C.border}; }}
QLineEdit[role="heading"]:focus {{ border-color: {C.blue}; background: {C.surface_3}; }}

QAbstractSpinBox {{
    background: {C.surface_3}; border: 1px solid {C.border}; border-radius: 5px;
    padding: 4px 6px; color: {C.text}; font-family: "{mono}"; font-size: 12px;
}}
QAbstractSpinBox:hover {{ border-color: {C.border_strong}; }}
QAbstractSpinBox:focus {{ border-color: {C.blue}; background: {C.surface_2}; }}
QAbstractSpinBox[invalid="true"] {{ border-color: {C.red}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}

QComboBox {{
    background: {C.surface_3}; border: 1px solid {C.border}; border-radius: 5px;
    padding: 4px 26px 4px 8px; color: {C.text};
}}
QComboBox:hover {{ border-color: {C.border_strong}; }}
QComboBox:focus {{ border-color: {C.blue}; }}
QComboBox::drop-down {{ border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url("{files['chevron']}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {C.surface_2}; border: 1px solid {C.border_strong}; border-radius: 6px;
    selection-background-color: {C.surface_4}; padding: 4px; outline: none;
}}

QPushButton {{
    background: {C.surface_3}; border: 1px solid {C.border}; border-radius: 6px;
    padding: 6px 14px; color: {C.text}; font-weight: 500;
}}
QPushButton:hover {{ background: {C.surface_4}; border-color: {C.border_strong}; }}
QPushButton:pressed {{ background: {C.surface_2}; }}
QPushButton:disabled {{ color: {C.text_disabled}; border-color: {C.border}; }}
QPushButton[variant="primary"] {{ background: {C.blue}; border-color: {C.blue}; color: white; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: #4C8DF8; border-color: #4C8DF8; }}
QPushButton[variant="primary"]:pressed {{ background: #2F6FDB; }}
QPushButton[variant="ghost"] {{ background: transparent; border-color: transparent; color: {C.text_secondary}; }}
QPushButton[variant="ghost"]:hover {{ background: {C.surface_3}; color: {C.text}; }}
QPushButton[variant="danger"]:hover {{ background: {rgba(C.red, 0.15)}; border-color: {rgba(C.red, 0.5)}; color: {C.red}; }}

QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 5px; color: {C.text_secondary};
}}
QToolButton:hover {{ background: {C.surface_3}; border-color: {C.border}; color: {C.text}; }}
QToolButton:pressed {{ background: {C.surface_4}; }}
QToolButton:checked {{ background: {rgba(C.blue, 0.16)}; border-color: {rgba(C.blue, 0.45)}; color: {C.text}; }}
QToolButton:disabled {{ color: {C.text_disabled}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton[role="text"] {{ padding: 5px 10px; font-weight: 500; }}

QMenu {{
    background: {C.surface_2}; border: 1px solid {C.border_strong}; border-radius: 8px; padding: 6px;
}}
QMenu::item {{ padding: 6px 26px 6px 10px; border-radius: 5px; color: {C.text}; background: transparent; }}
QMenu::item:selected {{ background: {C.surface_4}; }}
QMenu::item:disabled {{ color: {C.text_disabled}; }}
QMenu::separator {{ height: 1px; background: {C.border}; margin: 5px 6px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::right-arrow {{ width: 10px; height: 10px; }}

QCheckBox {{ spacing: 8px; color: {C.text}; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 4px; border: 1px solid {C.border_strong}; background: {C.surface_3};
}}
QCheckBox::indicator:hover {{ border-color: {C.blue}; }}
QCheckBox::indicator:checked {{ background: {C.blue}; border-color: {C.blue}; image: url("{files['check']}"); }}

QSlider {{ min-height: 16px; }}
QSlider::groove:horizontal {{ height: 3px; background: {C.surface_4}; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: {rgba(C.blue, 0.85)}; border-radius: 1px; }}
QSlider::handle:horizontal {{
    width: 11px; height: 11px; margin: -5px 0; border-radius: 6px; background: {C.text}; border: 2px solid {C.blue};
}}
QSlider::handle:horizontal:hover {{ background: white; }}

QHeaderView {{ background: {C.surface_1}; }}
QHeaderView::section {{
    background: {C.surface_1}; color: {C.text_muted}; border: none; border-bottom: 1px solid {C.border};
    padding: 6px 8px; font-weight: 600; font-size: 11px;
}}
QTableView {{
    background: {C.surface_1}; border: none; gridline-color: {C.border};
    selection-background-color: {rgba(C.blue, 0.18)}; alternate-background-color: #0C121A;
    font-family: "{mono}"; font-size: 12px;
}}
QTableView QTableCornerButton::section {{ background: {C.surface_1}; border: none; }}
QListView, QTreeView {{ background: {C.surface_1}; border: none; outline: none; }}

QStatusBar {{ background: {C.surface_1}; border-top: 1px solid {C.border}; color: {C.text_muted}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {C.text_muted}; padding: 0 8px; font-size: 11px; }}

QGraphicsView {{ border: none; background: {C.canvas}; }}
QFrame[role="overlay"] {{ background: {rgba("#0D131C", 0.90)}; border: 1px solid {C.border}; border-radius: 8px; }}
QFrame[role="overlay"] QToolButton {{ padding: 4px; border-radius: 5px; }}
QFrame[role="overlay"] QToolButton[role="text"] {{
    padding: 3px 6px; font-family: "{mono}"; font-size: 11px; color: {C.text_secondary};
}}
QFrame[role="toast"] {{ background: {C.surface_3}; border: 1px solid {C.border_strong}; border-radius: 8px; }}
QFrame[role="empty"] {{ background: {rgba(C.surface_1, 0.94)}; border: 1px solid {C.border}; border-radius: 12px; }}
QRubberBand {{ background: {rgba(C.blue, 0.10)}; border: 1px solid {rgba(C.blue, 0.6)}; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {C.text_muted}; padding: 7px 14px; border: none;
    border-bottom: 2px solid transparent; font-weight: 500;
}}
QTabBar::tab:selected {{ color: {C.text}; border-bottom-color: {C.blue}; }}
QTabBar::tab:hover {{ color: {C.text}; }}
"""
