"""Asyncio HTTP + WebSocket Host server for reDesk."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import socket
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from aiohttp import WSMsgType, web

from .input_control import InputController, get_clipboard_text, set_clipboard_text
from .screen import ScreenCapturer, list_monitors

WEB_DIR = Path(__file__).parent / "web"


@dataclass
class _ClientState:
    label: str
    ack: asyncio.Event
    task: asyncio.Task | None = None
    last_seq: int = 0
    sent_frames: int = 0
    sent_bytes: int = 0


@dataclass
class HostConfig:
    port: int = 8765
    key: str = ""
    fps: int = 30
    quality: int = 75
    scale: float = 1.0
    monitor_index: int = 1
    view_only: bool = False


class HostServer:
    """Runs an HTTP + WebSocket remote desktop host in a background thread."""

    def __init__(
        self,
        config: HostConfig,
        on_log: Callable[[str], None] | None = None,
        on_clients_changed: Callable[[list[str]], None] | None = None,
    ) -> None:
        self.config = config
        self._on_log = on_log
        self._on_clients_changed = on_clients_changed

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._runner: web.AppRunner | None = None
        self._stop_event = threading.Event()
        self._started_event = threading.Event()
        self._start_error: Exception | None = None

        self._clients: dict[web.WebSocketResponse, _ClientState] = {}
        self._frame_seq = 0
        self._frame_packet = b""
        self._frame_cond: asyncio.Condition | None = None
        self._failed_attempts: dict[str, list[float]] = {}
        self._capturer = ScreenCapturer(
            monitor_index=config.monitor_index,
            quality=config.quality,
            scale=config.scale,
        )
        self._input = InputController()
        self._stream_task: asyncio.Task | None = None
        self._cap_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reDesk-Cap")

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _notify_clients(self) -> None:
        if self._on_clients_changed:
            self._on_clients_changed([st.label for st in self._clients.values()])

    def _check_key(self, candidate: str | None, remote_ip: str) -> bool:
        now = time.monotonic()
        attempts = [t for t in self._failed_attempts.get(remote_ip, []) if now - t < 60.0]
        self._failed_attempts[remote_ip] = attempts
        if len(attempts) >= 8:
            return False

        if candidate and hmac.compare_digest(candidate, self.config.key):
            return True

        attempts.append(now)
        self._failed_attempts[remote_ip] = attempts
        return False

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._started_event.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._run_thread, daemon=True, name="reDesk-Host")
        self._thread.start()
        self._started_event.wait(timeout=5.0)
        if self._start_error is not None:
            raise self._start_error

    def stop(self) -> None:
        self._stop_event.set()
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        self._capturer.close()
        self._cap_executor.shutdown(wait=False)

    def disconnect_all(self) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._close_all_clients(), self._loop)

    def update_settings(
        self,
        *,
        fps: int | None = None,
        quality: int | None = None,
        scale: float | None = None,
        monitor_index: int | None = None,
        view_only: bool | None = None,
    ) -> None:
        if fps is not None:
            self.config.fps = max(5, min(60, fps))
        if quality is not None:
            self.config.quality = max(20, min(95, quality))
            self._capturer.quality = self.config.quality
        if scale is not None:
            self.config.scale = max(0.25, min(1.0, scale))
            self._capturer.scale = self.config.scale
        if monitor_index is not None:
            self.config.monitor_index = monitor_index
            self._capturer.monitor_index = monitor_index
        if view_only is not None:
            self.config.view_only = view_only
        self._capturer.reset_cache()

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as exc:
            self._start_error = exc
            self._started_event.set()
        finally:
            try:
                self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            except Exception:
                pass
            self._loop.close()
            self._loop = None

    async def _serve(self) -> None:
        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/ws", self._handle_ws)
        app.router.add_get("/api/health", self._handle_health)

        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, host="0.0.0.0", port=self.config.port)
        await site.start()

        self._frame_cond = asyncio.Condition()
        self._stream_task = asyncio.create_task(self._broadcast_loop())
        self._started_event.set()
        self._log(f"Узел связи запущен на порту TCP {self.config.port}")

        while not self._stop_event.is_set():
            await asyncio.sleep(0.2)

    async def _close_all_clients(self) -> None:
        for ws in list(self._clients.keys()):
            try:
                await ws.close(code=4000, message=b"Disconnected by host")
            except Exception:
                pass
        self._clients.clear()
        self._notify_clients()

    async def _shutdown(self) -> None:
        self._stop_event.set()
        if self._stream_task:
            self._stream_task.cancel()
        await self._close_all_clients()
        if self._runner:
            await self._runner.cleanup()
        self._log("Узел связи остановлен")

    async def _handle_health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "host": socket.gethostname()})

    async def _handle_index(self, request: web.Request) -> web.Response:
        html_path = WEB_DIR / "index.html"
        return web.FileResponse(html_path)

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        remote_ip = request.remote or "unknown"
        key = request.query.get("key", "")
        if not self._check_key(key, remote_ip):
            self._log(f"Отклонён неверный ключ от {remote_ip}")
            raise web.HTTPUnauthorized(text="Invalid connection key")

        # compress=False: JPEG is already compressed, permessage-deflate only adds latency/CPU
        ws = web.WebSocketResponse(max_msg_size=4 * 1024 * 1024, heartbeat=15.0, compress=False)
        await ws.prepare(request)

        client_label = f"{remote_ip}"
        state = _ClientState(label=client_label, ack=asyncio.Event())
        self._clients[ws] = state
        self._notify_clients()
        self._log(f"Подключился клиент: {client_label}")

        # Send initial host metadata & monitor list
        monitors = [
            {"index": m.index, "label": m.label, "width": m.width, "height": m.height}
            for m in list_monitors()
        ]
        await ws.send_json(
            {
                "type": "hello",
                "hostname": socket.gethostname(),
                "monitors": monitors,
                "active_monitor": self.config.monitor_index,
                "fps": self.config.fps,
                "quality": self.config.quality,
                "scale": self.config.scale,
                "view_only": self.config.view_only,
            }
        )
        self._capturer.reset_cache()
        state.task = asyncio.create_task(self._client_stream(ws, state))

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    await self._handle_client_message(ws, msg.data)
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            if state.task:
                state.task.cancel()
            self._clients.pop(ws, None)
            self._notify_clients()
            self._log(f"Отключился клиент: {client_label}")

        return ws

    async def _handle_client_message(self, ws: web.WebSocketResponse, raw: str) -> None:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        msg_type = data.get("type")
        if msg_type == "ack":
            st = self._clients.get(ws)
            if st is not None:
                st.ack.set()
            return

        if msg_type == "ping":
            await ws.send_json({"type": "pong", "ts": data.get("ts")})
            return

        if msg_type == "set_config":
            self.update_settings(
                fps=data.get("fps"),
                quality=data.get("quality"),
                scale=data.get("scale"),
                monitor_index=data.get("monitor"),
            )
            return

        if msg_type == "clipboard_get":
            text = await asyncio.to_thread(get_clipboard_text)
            await ws.send_json({"type": "clipboard_data", "text": text})
            return

        if self.config.view_only:
            return

        if msg_type == "clipboard_set":
            text = str(data.get("text", ""))
            await asyncio.to_thread(set_clipboard_text, text)
            return

        rect = self._capturer.get_monitor_rect()
        if msg_type == "mouse_move":
            self._input.move_mouse(float(data.get("x", 0)), float(data.get("y", 0)), rect)
        elif msg_type == "mouse_down":
            self._input.mouse_button(
                str(data.get("button", "left")),
                True,
                data.get("x"),
                data.get("y"),
                rect,
            )
        elif msg_type == "mouse_up":
            self._input.mouse_button(
                str(data.get("button", "left")),
                False,
                data.get("x"),
                data.get("y"),
                rect,
            )
        elif msg_type == "wheel":
            self._input.mouse_wheel(int(data.get("dy", 0)), int(data.get("dx", 0)))
        elif msg_type == "key_down":
            vk = data.get("vk")
            if isinstance(vk, int) and vk > 0:
                self._input.key_vk(vk, True)
            else:
                self._input.key_event(str(data.get("code", "")), True, str(data.get("key", "")))
        elif msg_type == "key_up":
            vk = data.get("vk")
            if isinstance(vk, int) and vk > 0:
                self._input.key_vk(vk, False)
            else:
                self._input.key_event(str(data.get("code", "")), False, str(data.get("key", "")))
        elif msg_type == "combo":
            codes = data.get("codes", [])
            if isinstance(codes, list):
                self._input.send_combo([str(c) for c in codes])

    async def _broadcast_loop(self) -> None:
        """Capture loop: grabs frames at target FPS and publishes the latest one to all client streams."""
        assert self._frame_cond is not None
        last_new = 0.0
        last_stats = time.monotonic()
        logged_first_frame = False
        loop = asyncio.get_running_loop()
        while not self._stop_event.is_set():
            interval = 1.0 / max(5, self.config.fps)
            t0 = time.monotonic()
            try:
                if not self._clients:
                    logged_first_frame = False
                    last_new = 0.0
                    await asyncio.sleep(0.15)
                    continue

                force = (last_new == 0.0) or ((t0 - last_new) >= 1.0)
                try:
                    result = await asyncio.wait_for(
                        loop.run_in_executor(self._cap_executor, self._capturer.capture_frame, force),
                        timeout=5.0,
                    )
                except asyncio.TimeoutError:
                    self._log("Таймаут захвата экрана (5с)")
                    result = None
                except Exception as exc:
                    self._log(f"Ошибка захвата экрана: {exc}")
                    result = None

                if result is not None:
                    last_new = time.monotonic()
                    jpeg_bytes, width, height = result
                    if not logged_first_frame:
                        logged_first_frame = True
                        self._log(f"Трансляция активна: {width}×{height} ({len(jpeg_bytes) // 1024} КБ/кадр)")
                    async with self._frame_cond:
                        self._frame_seq += 1
                        self._frame_packet = b"\x01" + struct.pack(">II", width, height) + jpeg_bytes
                        self._frame_cond.notify_all()

                now = time.monotonic()
                if now - last_stats >= 10.0:
                    span = now - last_stats
                    last_stats = now
                    for st in self._clients.values():
                        self._log(
                            f"→ {st.label}: {st.sent_frames / span:.1f} FPS, "
                            f"{st.sent_bytes / span / 1024:.0f} КБ/с"
                        )
                        st.sent_frames = 0
                        st.sent_bytes = 0
            except Exception as exc:
                self._log(f"Сбой цикла захвата: {exc}")
                await asyncio.sleep(0.2)
                continue

            elapsed = time.monotonic() - t0
            await asyncio.sleep(max(0.002, interval - elapsed))

    async def _client_stream(self, ws: web.WebSocketResponse, st: _ClientState) -> None:
        """Per-client sender. Sends the newest frame only after the client ACKs the previous one,
        so a slow network never accumulates a backlog (no buffer bloat, no send timeouts)."""
        assert self._frame_cond is not None
        warned = False
        try:
            while not ws.closed and not self._stop_event.is_set():
                if st.last_seq:
                    try:
                        await asyncio.wait_for(st.ack.wait(), timeout=4.0)
                        warned = False
                    except asyncio.TimeoutError:
                        if not warned:
                            warned = True
                            self._log(f"{st.label}: клиент не подтверждает кадры >4с (сеть/VPN режет трафик?)")
                st.ack.clear()

                async with self._frame_cond:
                    await self._frame_cond.wait_for(lambda: self._frame_seq > st.last_seq or ws.closed)
                if ws.closed:
                    break
                st.last_seq = self._frame_seq
                packet = self._frame_packet
                await ws.send_bytes(packet)
                st.sent_frames += 1
                st.sent_bytes += len(packet)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not ws.closed:
                self._log(f"Ошибка отправки кадра ({type(exc).__name__}): {exc}")
                try:
                    await ws.close()
                except Exception:
                    pass
