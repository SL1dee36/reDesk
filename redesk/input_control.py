"""Windows native mouse, keyboard, and clipboard control via ctypes SendInput."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_XDOWN = 0x0080
    MOUSEEVENTF_XUP = 0x0100
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_HWHEEL = 0x01000
    MOUSEEVENTF_VIRTUALDESK = 0x4000
    MOUSEEVENTF_ABSOLUTE = 0x8000

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002

    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79

    ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("u", _INPUT_UNION),
        ]

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT


# Mapping from browser KeyboardEvent.code AND Tkinter keysyms to Windows Virtual-Key (VK) codes
KEY_MAP: dict[str, int] = {
    # Letters
    **{f"Key{chr(c)}": c for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    # Digits
    **{f"Digit{d}": ord(str(d)) for d in range(10)},
    **{str(d): ord(str(d)) for d in range(10)},
    # Numpad
    **{f"Numpad{d}": 0x60 + d for d in range(10)},
    "NumpadMultiply": 0x6A,
    "NumpadAdd": 0x6B,
    "NumpadSubtract": 0x6D,
    "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F,
    "NumpadEnter": 0x0D,
    # Function keys
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
    # Control / navigation
    "Backspace": 0x08,
    "BackSpace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Return": 0x0D,
    "ShiftLeft": 0xA0,
    "ShiftRight": 0xA1,
    "Shift_L": 0xA0,
    "Shift_R": 0xA1,
    "ControlLeft": 0xA2,
    "ControlRight": 0xA3,
    "Control_L": 0xA2,
    "Control_R": 0xA3,
    "AltLeft": 0xA4,
    "AltRight": 0xA5,
    "Alt_L": 0xA4,
    "Alt_R": 0xA5,
    "Pause": 0x13,
    "CapsLock": 0x14,
    "Caps_Lock": 0x14,
    "Escape": 0x1B,
    "Space": 0x20,
    "space": 0x20,
    "PageUp": 0x21,
    "Prior": 0x21,
    "PageDown": 0x22,
    "Next": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "Left": 0x25,
    "ArrowUp": 0x26,
    "Up": 0x26,
    "ArrowRight": 0x27,
    "Right": 0x27,
    "ArrowDown": 0x28,
    "Down": 0x28,
    "PrintScreen": 0x2C,
    "Print": 0x2C,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "MetaLeft": 0x5B,
    "Super_L": 0x5B,
    "MetaRight": 0x5C,
    "Super_R": 0x5C,
    "ContextMenu": 0x5D,
    "Menu": 0x5D,
    "NumLock": 0x90,
    "Num_Lock": 0x90,
    "ScrollLock": 0x91,
    "Scroll_Lock": 0x91,
    # Punctuation (US layout VK codes)
    "Semicolon": 0xBA,
    "semicolon": 0xBA,
    "Equal": 0xBB,
    "equal": 0xBB,
    "Comma": 0xBC,
    "comma": 0xBC,
    "Minus": 0xBD,
    "minus": 0xBD,
    "Period": 0xBE,
    "period": 0xBE,
    "Slash": 0xBF,
    "slash": 0xBF,
    "Backquote": 0xC0,
    "grave": 0xC0,
    "BracketLeft": 0xDB,
    "bracketleft": 0xDB,
    "Backslash": 0xDC,
    "backslash": 0xDC,
    "BracketRight": 0xDD,
    "bracketright": 0xDD,
    "Quote": 0xDE,
    "apostrophe": 0xDE,
}

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5, 0x6F,
}


def resolve_vk(code: str, key: str = "") -> int | None:
    """Resolve a JS code/key or Tkinter keysym to a Windows Virtual-Key code."""
    if code in KEY_MAP:
        return KEY_MAP[code]
    if key in KEY_MAP:
        return KEY_MAP[key]
    if len(key) == 1 and IS_WINDOWS:
        res = user32.VkKeyScanW(ord(key))
        if res != -1:
            return res & 0xFF
    return None


class InputController:
    """Dispatches mouse and keyboard events to the local OS."""

    def _to_absolute(self, nx: float, ny: float, monitor_rect: tuple[int, int, int, int]) -> tuple[int, int]:
        m_left, m_top, m_width, m_height = monitor_rect
        px = m_left + max(0.0, min(1.0, nx)) * max(1, m_width - 1)
        py = m_top + max(0.0, min(1.0, ny)) * max(1, m_height - 1)

        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))

        abs_x = int(((px - vx) * 65535.0) / max(1, vw - 1))
        abs_y = int(((py - vy) * 65535.0) / max(1, vh - 1))
        return max(0, min(65535, abs_x)), max(0, min(65535, abs_y))

    def move_mouse(self, nx: float, ny: float, monitor_rect: tuple[int, int, int, int]) -> None:
        if not IS_WINDOWS:
            return
        abs_x, abs_y = self._to_absolute(nx, ny, monitor_rect)
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=abs_x,
                dy=abs_y,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=0,
            ),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def mouse_button(
        self,
        button: str,
        down: bool,
        nx: float | None = None,
        ny: float | None = None,
        monitor_rect: tuple[int, int, int, int] = (0, 0, 1920, 1080),
    ) -> None:
        if not IS_WINDOWS:
            return
        if nx is not None and ny is not None:
            self.move_mouse(nx, ny, monitor_rect)

        btn_map = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
            "x1": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 1),
            "x2": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 2),
        }
        entry = btn_map.get(button)
        if not entry:
            return
        flag = entry[0] if down else entry[1]
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(dx=0, dy=0, mouseData=entry[2], dwFlags=flag, time=0, dwExtraInfo=0),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def mouse_wheel(self, delta_y: int, delta_x: int = 0) -> None:
        if not IS_WINDOWS:
            return
        if delta_y:
            inp = INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=wintypes.DWORD(delta_y).value,
                    dwFlags=MOUSEEVENTF_WHEEL,
                    time=0,
                    dwExtraInfo=0,
                ),
            )
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if delta_x:
            inp = INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=wintypes.DWORD(delta_x).value,
                    dwFlags=MOUSEEVENTF_HWHEEL,
                    time=0,
                    dwExtraInfo=0,
                ),
            )
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def key_vk(self, vk: int, down: bool) -> None:
        """Send a raw Windows Virtual-Key event."""
        if not IS_WINDOWS or vk <= 0:
            return
        flags = 0 if down else KEYEVENTF_KEYUP
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        scan = user32.MapVirtualKeyW(vk, 0)
        inp = INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def key_event(self, code: str, down: bool, key: str = "") -> None:
        if not IS_WINDOWS:
            return
        vk = resolve_vk(code, key)
        if vk is None:
            return
        self.key_vk(vk, down)

    def send_combo(self, codes: list[str]) -> None:
        for c in codes:
            self.key_event(c, True)
        for c in reversed(codes):
            self.key_event(c, False)


def get_clipboard_text() -> str:
    """Read UTF-8 text from Windows clipboard."""
    if not IS_WINDOWS:
        return ""
    try:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                return str(data) if data else ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    return ""


def set_clipboard_text(text: str) -> bool:
    """Write UTF-8 text to Windows clipboard."""
    if not IS_WINDOWS:
        return False
    try:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            return True
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return False

