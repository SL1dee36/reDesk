"""reDesk — P2P-style LAN Remote Desktop for Windows."""

from __future__ import annotations

from pathlib import Path

_VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
try:
    __version__ = _VERSION_FILE.read_text(encoding="utf-8").strip() or "2.0.0"
except OSError:
    __version__ = "2.0.0"

GITHUB_REPO = "SL1dee36/reDesk"
GITHUB_BRANCH = "main"
