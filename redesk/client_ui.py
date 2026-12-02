"""Native PySide6 desktop viewer window for reDesk."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

import aiohttp
from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QToolBar,
    QWidget,
)

from .input_control import get_clipboard_text, set_clipboard_text
from .network import ConnectionTarget, find_matching_local_ip


class ScreenCanvas(QWidget):
    """Hardware-friendly QWidget that paints the remote desktop frame and captures input."""

    def __init__(self, viewer: NativeViewer) -> None:
        super().__init__(viewer)
        self._viewer = viewer
        self._image: QImage | None = None
        self._img_rect = QRect(0, 0, 1, 1)
        self._last_move = 0.0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_frame(self, jpeg_bytes: bytes) -> tuple[int, int] | None:
        img = QImage.fromData(jpeg_bytes, "JPEG")
        if img.isNull():
            return None
        self._image = img
        self.update()
        return img.width(), img.height()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._image is None or self._image.isNull():
            return

        cw, ch = max(1, self.width()), max(1, self.height())
        iw, ih = max(1, self._image.width()), max(1, self._image.height())
        scale = min(cw / iw, ch / ih)
        dw = max(1, int(iw * scale))
        dh = max(1, int(ih * scale))
        x0 = (cw - dw) // 2
        y0 = (ch - dh) // 2
        self._img_rect = QRect(x0, y0, dw, dh)

        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(self._img_rect, self._image)

    def _norm_coords(self, event: QMouseEvent) -> tuple[float, float]:
        pos = event.position()
        r = self._img_rect
        nx = max(0.0, min(1.0, (pos.x() - r.x()) / max(1, r.width())))
        ny = max(0.0, min(1.0, (pos.y() - r.y()) / max(1, r.height())))
        return nx, ny

    @staticmethod
    def _qt_button_name(btn: Qt.MouseButton) -> str:
        if btn == Qt.MouseButton.LeftButton:
            return "left"
        if btn == Qt.MouseButton.RightButton:
            return "right"
        if btn == Qt.MouseButton.MiddleButton:
            return "middle"
        if btn == Qt.MouseButton.XButton1:
            return "x1"
        if btn == Qt.MouseButton.XButton2:
            return "x2"
        return "left"

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._viewer.view_only:
            return
        now = time.monotonic()
        if now - self._last_move < 0.012:
            return
        self._last_move = now
        nx, ny = self._norm_coords(event)
        self._viewer.send_json({"type": "mouse_move", "x": nx, "y": ny})

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if self._viewer.view_only:
            return
        nx, ny = self._norm_coords(event)
        self._viewer.send_json(
            {"type": "mouse_down", "button": self._qt_button_name(event.button()), "x": nx, "y": ny}
        )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._viewer.view_only:
            return
        nx, ny = self._norm_coords(event)
        self._viewer.send_json(
            {"type": "mouse_up", "button": self._qt_button_name(event.button()), "x": nx, "y": ny}
        )

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._viewer.view_only:
            return
        delta = event.angleDelta()
        self._viewer.send_json({"type": "wheel", "dy": int(delta.y()), "dx": int(delta.x())})

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F11:
            self._viewer.toggle_fullscreen()
            return
        if self._viewer.view_only:
            return
        vk = int(event.nativeVirtualKey())
        self._viewer.send_json({"type": "key_down", "vk": vk, "code": "", "key": event.text()})

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F11 or self._viewer.view_only:
            return
        vk = int(event.nativeVirtualKey())
        self._viewer.send_json({"type": "key_up", "vk": vk, "code": "", "key": event.text()})


class NativeViewer(QMainWindow):
    """Interactive PySide6 remote desktop viewer window."""

    frame_received = Signal(int, int, bytes)
    hello_received = Signal(dict)
    status_changed = Signal(str, str)
    clipboard_received = Signal(str)

    def __init__(self, target: ConnectionTarget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.target = target
        self.view_only = False

        self.setWindowTitle(f"reDesk — {target.host}:{target.port}")
        self.resize(1160, 720)
        self.setMinimumSize(640, 420)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._stop_event = threading.Event()
        self._send_queue: asyncio.Queue[str] | None = None

        self._fps_count = 0
        self._bytes_count = 0
        self._remote_size = (0, 0)
        self._monitor_map: dict[str, int] = {}

        self._build_ui()

        self.frame_received.connect(self._on_frame)
        self.hello_received.connect(self._on_hello)
        self.status_changed.connect(self._on_status)
        self.clipboard_received.connect(lambda text: set_clipboard_text(text))

        self._stats_timer = QTimer(self)
        self._stats_timer.timeout.connect(self._tick_stats)
        self._stats_timer.start(1000)

        self._start_network()

    def _build_ui(self) -> None:
        toolbar = QToolBar("Управление", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        bar_widget = QWidget()
        layout = QHBoxLayout(bar_widget)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)

        self.status_lbl = QLabel("Подключение...")
        self.status_lbl.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.status_lbl)

        self.stats_lbl = QLabel("")
        self.stats_lbl.setObjectName("mutedLabel")
        layout.addWidget(self.stats_lbl)
        layout.addStretch(1)

        self.monitor_combo = QComboBox()
        self.monitor_combo.setMinimumWidth(160)
        self.monitor_combo.currentTextChanged.connect(self._on_monitor_changed)
        layout.addWidget(self.monitor_combo)

        self.scale_combo = QComboBox()
        self.scale_combo.addItems(["100%", "75%", "50%"])
        self.scale_combo.currentTextChanged.connect(self._on_scale_changed)
        layout.addWidget(self.scale_combo)

        self.qual_combo = QComboBox()
        self.qual_combo.addItems(["50%", "75%", "90%"])
        self.qual_combo.setCurrentText("75%")
        self.qual_combo.currentTextChanged.connect(self._on_quality_changed)
        layout.addWidget(self.qual_combo)

        win_btn = QPushButton("Win")
        win_btn.clicked.connect(lambda: self._send_combo(["MetaLeft"]))
        layout.addWidget(win_btn)

        task_btn = QPushButton("Диспетчер")
        task_btn.clicked.connect(lambda: self._send_combo(["ControlLeft", "ShiftLeft", "Escape"]))
        layout.addWidget(task_btn)

        clip_btn = QPushButton("Буфер")
        clip_btn.clicked.connect(self._sync_clipboard)
        layout.addWidget(clip_btn)

        fs_btn = QPushButton("Полный экран (F11)")
        fs_btn.setObjectName("primaryBtn")
        fs_btn.clicked.connect(self.toggle_fullscreen)
        layout.addWidget(fs_btn)

        toolbar.addWidget(bar_widget)

        self.canvas = ScreenCanvas(self)
        self.setCentralWidget(self.canvas)
        self.canvas.setFocus()

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self.canvas.setFocus()

    def _start_network(self) -> None:
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="reDesk-Client")
        self._thread.start()

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._send_queue = asyncio.Queue()
        try:
            self._loop.run_until_complete(self._ws_client())
        finally:
            self._loop.close()
            self._loop = None

    async def _ws_client(self) -> None:
        url = f"http://{self.target.host}:{self.target.port}/ws?key={self.target.key}"
        local_ip = find_matching_local_ip(self.target.host)
        had_error = False
        try:
            connector = aiohttp.TCPConnector(local_addr=(local_ip, 0)) if local_ip else aiohttp.TCPConnector()
            timeout = aiohttp.ClientTimeout(total=None, connect=8.0, sock_connect=8.0)
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                async with session.ws_connect(
                    url, max_msg_size=16 * 1024 * 1024, heartbeat=15.0, compress=0
                ) as ws:
                    self._ws = ws
                    sender = asyncio.create_task(self._sender_loop(ws))
                    try:
                        async for msg in ws:
                            if self._stop_event.is_set():
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    data = json.loads(msg.data)
                                except json.JSONDecodeError:
                                    continue
                                if data.get("type") == "hello":
                                    self.hello_received.emit(data)
                                elif data.get("type") == "clipboard_data":
                                    self.clipboard_received.emit(str(data.get("text", "")))
                            elif msg.type == aiohttp.WSMsgType.BINARY:
                                raw = msg.data
                                if len(raw) > 9 and raw[0] == 0x01:
                                    w = int.from_bytes(raw[1:5], "big")
                                    h = int.from_bytes(raw[5:9], "big")
                                    self.frame_received.emit(w, h, bytes(raw[9:]))
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
                    finally:
                        sender.cancel()
        except Exception as exc:
            had_error = True
            if not self._stop_event.is_set():
                self.status_changed.emit(f"Ошибка: {exc}", "#ef4444")
        finally:
            self._ws = None
            if not had_error and not self._stop_event.is_set():
                self.status_changed.emit("Соединение закрыто", "#ef4444")

    async def _sender_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        assert self._send_queue is not None
        while not self._stop_event.is_set():
            payload = await self._send_queue.get()
            await ws.send_str(payload)

    def send_json(self, obj: dict[str, Any]) -> None:
        if self._loop and self._send_queue and not self._stop_event.is_set():
            self._loop.call_soon_threadsafe(self._send_queue.put_nowait, json.dumps(obj))

    def _on_frame(self, w: int, h: int, jpeg: bytes) -> None:
        res = self.canvas.set_frame(jpeg)
        # ACK lets the host send the next frame (flow control, no backlog on slow links)
        self.send_json({"type": "ack"})
        if res is not None:
            self._remote_size = (w, h)
            self._fps_count += 1
            self._bytes_count += len(jpeg)

    def _on_hello(self, msg: dict[str, Any]) -> None:
        hostname = msg.get("hostname", self.target.host)
        self.view_only = bool(msg.get("view_only", False))
        suffix = " (только просмотр)" if self.view_only else ""
        self._on_status(f"Подключено: {hostname}{suffix}", "#22c55e")

        monitors = msg.get("monitors", [])
        active = msg.get("active_monitor", 1)
        if monitors:
            self.monitor_combo.blockSignals(True)
            self.monitor_combo.clear()
            self._monitor_map = {m["label"]: m["index"] for m in monitors}
            for m in monitors:
                self.monitor_combo.addItem(m["label"])
                if m["index"] == active:
                    self.monitor_combo.setCurrentText(m["label"])
            self.monitor_combo.blockSignals(False)

        qual = str(msg.get("quality", 75)) + "%"
        if self.qual_combo.findText(qual) >= 0:
            self.qual_combo.blockSignals(True)
            self.qual_combo.setCurrentText(qual)
            self.qual_combo.blockSignals(False)

    def _on_status(self, text: str, color: str) -> None:
        self.status_lbl.setText(text)
        self.status_lbl.setStyleSheet(f"font-weight: 600; color: {color};")

    def _tick_stats(self) -> None:
        rw, rh = self._remote_size
        if rw > 0:
            kbps = self._bytes_count // 1024
            self.stats_lbl.setText(f"{rw}×{rh} | {self._fps_count} FPS | {kbps} КБ/с")
        elif self._ws is not None:
            self.stats_lbl.setText("Ожидание кадра...")
        self._fps_count = 0
        self._bytes_count = 0

    def _on_monitor_changed(self, label: str) -> None:
        idx = self._monitor_map.get(label)
        if idx is not None:
            self.send_json({"type": "set_config", "monitor": idx})
        self.canvas.setFocus()

    def _on_scale_changed(self, label: str) -> None:
        if label.endswith("%"):
            self.send_json({"type": "set_config", "scale": int(label[:-1]) / 100.0})
        self.canvas.setFocus()

    def _on_quality_changed(self, label: str) -> None:
        if label.endswith("%"):
            self.send_json({"type": "set_config", "quality": int(label[:-1])})
        self.canvas.setFocus()

    def _send_combo(self, codes: list[str]) -> None:
        if not self.view_only:
            self.send_json({"type": "combo", "codes": codes})
        self.canvas.setFocus()

    def _sync_clipboard(self) -> None:
        text = get_clipboard_text()
        if text and not self.view_only:
            self.send_json({"type": "clipboard_set", "text": text})
        self.send_json({"type": "clipboard_get"})
        self.canvas.setFocus()

    def closeEvent(self, event: Any) -> None:
        self._stop_event.set()
        self._stats_timer.stop()
        if self._loop and self._loop.is_running() and self._ws is not None:
            asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
        super().closeEvent(event)
