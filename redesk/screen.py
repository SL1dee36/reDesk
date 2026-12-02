"""Fast screen capture and JPEG/WebP encoding using mss and Pillow."""

from __future__ import annotations

import io
import sys
import threading
import zlib
from dataclasses import dataclass

import mss
from mss.exception import ScreenShotError
from PIL import Image, ImageDraw, ImageGrab

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _CURSORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hCursor", wintypes.HANDLE),
            ("ptScreenPos", _POINT),
        ]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)

    def _get_cursor_pos() -> tuple[int, int] | None:
        ci = _CURSORINFO(cbSize=ctypes.sizeof(_CURSORINFO))
        if _user32.GetCursorInfo(ctypes.byref(ci)) and (ci.flags & 0x00000001):
            return int(ci.ptScreenPos.x), int(ci.ptScreenPos.y)
        return None
else:
    def _get_cursor_pos() -> tuple[int, int] | None:
        return None


@dataclass(frozen=True)
class MonitorInfo:
    index: int  # 0 = all monitors combined, 1..N = individual monitors
    left: int
    top: int
    width: int
    height: int
    label: str


def list_monitors() -> list[MonitorInfo]:
    """Enumerate available monitors via mss."""
    monitors: list[MonitorInfo] = []
    with mss.MSS() as sct:
        for idx, m in enumerate(sct.monitors):
            if idx == 0:
                label = f"Все экраны ({m['width']}x{m['height']})"
            else:
                label = f"Монитор {idx} ({m['width']}x{m['height']})"
            monitors.append(
                MonitorInfo(
                    index=idx,
                    left=int(m["left"]),
                    top=int(m["top"]),
                    width=int(m["width"]),
                    height=int(m["height"]),
                    label=label,
                )
            )
    return monitors


class ScreenCapturer:
    """Captures a monitor and encodes changed frames to JPEG bytes."""

    def __init__(self, monitor_index: int = 1, quality: int = 75, scale: float = 1.0) -> None:
        self.monitor_index = monitor_index
        self.quality = max(20, min(95, quality))
        self.scale = max(0.25, min(1.0, scale))
        self._tls = threading.local()
        self._last_crc: int | None = None
        self._current_rect: tuple[int, int, int, int] = (0, 0, 1920, 1080)

    def _ensure_sct(self) -> mss.MSS:
        sct = getattr(self._tls, "sct", None)
        if sct is None:
            sct = mss.MSS()
            self._tls.sct = sct
        return sct

    def get_monitor_rect(self) -> tuple[int, int, int, int]:
        """Return (left, top, width, height) of the active monitor."""
        sct = self._ensure_sct()
        idx = self.monitor_index
        if idx < 0 or idx >= len(sct.monitors):
            idx = 1 if len(sct.monitors) > 1 else 0
        m = sct.monitors[idx]
        self._current_rect = (int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"]))
        return self._current_rect

    def reset_cache(self) -> None:
        self._last_crc = None

    def _encode_image(self, img: Image.Image) -> tuple[bytes, int, int]:
        if self.scale < 0.99:
            new_w = max(160, int(img.width * self.scale))
            new_h = max(90, int(img.height * self.scale))
            img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.quality, optimize=False)
        return buf.getvalue(), img.width, img.height

    def capture_frame(self, force: bool = False) -> tuple[bytes, int, int] | None:
        """Capture and encode a frame. Returns None if unchanged and not forced."""
        sct = self._ensure_sct()
        idx = self.monitor_index
        if idx < 0 or idx >= len(sct.monitors):
            idx = 1 if len(sct.monitors) > 1 else 0
        mon = sct.monitors[idx]
        self._current_rect = (int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))

        try:
            shot = sct.grab(mon)
            raw = shot.raw
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        except ScreenShotError:
            # Fallback 1: Pillow ImageGrab
            img = None
            raw = b""
            try:
                bbox = (
                    int(mon["left"]),
                    int(mon["top"]),
                    int(mon["left"]) + int(mon["width"]),
                    int(mon["top"]) + int(mon["height"]),
                )
                img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
                raw = img.tobytes()
            except Exception:
                img = None

            if img is None:
                if not force:
                    return None
                w = max(320, min(1280, int(mon["width"])))
                h = max(180, min(720, int(mon["height"])))
                img = Image.new("RGB", (w, h), (15, 17, 23))
                draw = ImageDraw.Draw(img)
                draw.text((24, 24), "reDesk: экран недоступен (UAC / блокировка)", fill=(180, 190, 210))
                return self._encode_image(img)

        cursor = _get_cursor_pos()
        # Fast CRC32 over strided sample + cursor position so cursor movement triggers a frame
        sample = raw[::32]
        crc = zlib.crc32(sample)
        if cursor is not None:
            crc = zlib.crc32(f"{cursor[0]},{cursor[1]}".encode(), crc)
        if not force and crc == self._last_crc:
            return None
        self._last_crc = crc

        if cursor is not None:
            cx = cursor[0] - int(mon["left"])
            cy = cursor[1] - int(mon["top"])
            if 0 <= cx < img.width and 0 <= cy < img.height:
                draw = ImageDraw.Draw(img)
                poly = [
                    (cx, cy),
                    (cx, cy + 18),
                    (cx + 5, cy + 13),
                    (cx + 9, cy + 21),
                    (cx + 12, cy + 19),
                    (cx + 8, cy + 11),
                    (cx + 14, cy + 11),
                ]
                draw.polygon(poly, fill=(255, 255, 255), outline=(0, 0, 0))
        return self._encode_image(img)

    def close(self) -> None:
        sct = getattr(self._tls, "sct", None)
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            self._tls.sct = None
