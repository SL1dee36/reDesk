"""Entry point for reDesk (PySide6 GUI by default, or CLI --host / --connect / --update)."""

from __future__ import annotations

import argparse
import signal
import sys
import time

from PySide6.QtWidgets import QApplication

from redesk.app import run_gui
from redesk.client_ui import NativeViewer
from redesk.network import (
    ConnectionTarget,
    find_available_port,
    generate_key,
    get_lan_ips,
    parse_connection_string,
)
from redesk.server import HostConfig, HostServer
from redesk.theme import apply_adaptive_theme
from redesk.updater import main as updater_main


def _run_headless_host(port: int, key: str | None, fps: int, quality: int, view_only: bool) -> None:
    actual_port = port or find_available_port(8765)
    actual_key = key or generate_key()
    ips = get_lan_ips()
    target = ConnectionTarget(host=ips[0], port=actual_port, key=actual_key)

    cfg = HostConfig(port=actual_port, key=actual_key, fps=fps, quality=quality, view_only=view_only)
    server = HostServer(cfg, on_log=lambda m: print(f"[reDesk] {m}", flush=True))
    server.start()

    print("\n=== reDesk Узел связи запущен ===")
    print(f"Ссылка (браузер/клиент): {target.to_http_url()}")
    print(f"Короткий ключ:           {target.to_short_code()}")
    print("Нажмите Ctrl+C для остановки.\n", flush=True)

    stop = False

    def _sig(_s: int, _f: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    try:
        while not stop and server.is_running:
            time.sleep(0.3)
    finally:
        server.stop()


def _run_direct_connect(conn_str: str) -> int:
    target = parse_connection_string(conn_str)
    app = QApplication.instance() or QApplication(sys.argv)
    apply_adaptive_theme(app)
    viewer = NativeViewer(target)
    viewer.show()
    return app.exec()


def main() -> int:
    parser = argparse.ArgumentParser(description="reDesk — Локальный удалённый доступ к ПК")
    parser.add_argument("--host", action="store_true", help="Запустить только узел связи (без GUI)")
    parser.add_argument("--connect", type=str, help="Сразу подключиться по ссылке или ключу")
    parser.add_argument("--update", action="store_true", help="Проверить и установить обновление с GitHub")
    parser.add_argument("--port", type=int, default=0, help="TCP порт для --host (по умолчанию 8765)")
    parser.add_argument("--key", type=str, default="", help="Ключ подключения для --host")
    parser.add_argument("--fps", type=int, default=30, help="Ограничение FPS (по умолчанию 30)")
    parser.add_argument("--quality", type=int, default=75, help="Качество JPEG 20-95 (по умолчанию 75)")
    parser.add_argument("--view-only", action="store_true", help="Режим только просмотра")
    args = parser.parse_args()

    if args.update:
        return updater_main()

    if args.host:
        _run_headless_host(args.port, args.key or None, args.fps, args.quality, args.view_only)
        return 0

    if args.connect:
        return _run_direct_connect(args.connect)

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
