"""Adaptive Windows native Light/Dark theme helper for PySide6."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def is_windows_dark_mode() -> bool:
    """Detect whether Windows AppsUseLightTheme is disabled (dark mode)."""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except OSError:
            pass
    app = QApplication.instance()
    if app is not None:
        return app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return False


def apply_adaptive_theme(app: QApplication) -> bool:
    """Apply Fusion style + native Windows adaptive Light/Dark palette and QSS. Returns True if dark."""
    app.setStyle("Fusion")
    dark = is_windows_dark_mode()

    palette = QPalette()
    if dark:
        bg = QColor("#181a20")
        card = QColor("#20232b")
        base = QColor("#14161b")
        text = QColor("#eef1f6")
        muted = QColor("#94a3b8")
        border = "#2e3340"
        accent = QColor("#3b82f6")
        btn_bg = QColor("#2a2f3a")
    else:
        bg = QColor("#f3f4f6")
        card = QColor("#ffffff")
        base = QColor("#ffffff")
        text = QColor("#111827")
        muted = QColor("#6b7280")
        border = "#d1d5db"
        accent = QColor("#2563eb")
        btn_bg = QColor("#e5e7eb")

    palette.setColor(QPalette.ColorRole.Window, bg)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Base, base)
    palette.setColor(QPalette.ColorRole.AlternateBase, card)
    palette.setColor(QPalette.ColorRole.ToolTipBase, card)
    palette.setColor(QPalette.ColorRole.ToolTipText, text)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, btn_bg)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, muted)
    app.setPalette(palette)

    card_hex = card.name()
    bg_hex = bg.name()
    base_hex = base.name()
    text_hex = text.name()
    muted_hex = muted.name()
    accent_hex = accent.name()

    app.setStyleSheet(
        f"""
        QMainWindow, QDialog {{
            background-color: {bg_hex};
            color: {text_hex};
            font-family: "Segoe UI", sans-serif;
            font-size: 13px;
        }}
        QGroupBox {{
            background-color: {card_hex};
            border: 1px solid {border};
            border-radius: 10px;
            margin-top: 10px;
            padding: 14px 12px 12px 12px;
            font-weight: 600;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
            color: {text_hex};
        }}
        QLineEdit, QComboBox, QPlainTextEdit {{
            background-color: {base_hex};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 5px 8px;
            color: {text_hex};
        }}
        QLineEdit:focus, QComboBox:focus {{
            border-color: {accent_hex};
        }}
        QPushButton {{
            border: 1px solid {border};
            border-radius: 6px;
            padding: 6px 12px;
            font-weight: 500;
        }}
        QPushButton:hover {{
            border-color: {accent_hex};
        }}
        QPushButton#primaryBtn {{
            background-color: {accent_hex};
            color: #ffffff;
            border: none;
            font-weight: 600;
        }}
        QPushButton#primaryBtn:hover {{
            background-color: #1d4ed8;
        }}
        QPushButton#dangerBtn {{
            background-color: #dc2626;
            color: #ffffff;
            border: none;
            font-weight: 600;
        }}
        QPushButton#dangerBtn:hover {{
            background-color: #b91c1c;
        }}
        QLabel#mutedLabel {{
            color: {muted_hex};
            font-size: 12px;
        }}
        """
    )
    return dark

