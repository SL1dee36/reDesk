"""Automated tests for reDesk core modules and HostServer."""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from redesk.input_control import resolve_vk
from redesk.network import (
    ConnectionTarget,
    find_available_port,
    find_matching_local_ip,
    generate_key,
    get_lan_ips,
    parse_connection_string,
)
from redesk.screen import ScreenCapturer, list_monitors
from redesk.server import HostConfig, HostServer
from redesk.updater import parse_version


def test_parse_connection_strings() -> None:
    t1 = parse_connection_string("http://192.168.1.42:8765/?key=abc123")
    assert t1 == ConnectionTarget(host="192.168.1.42", port=8765, key="abc123")

    t2 = parse_connection_string("redesk://10.0.0.5:9000?key=xyz")
    assert t2 == ConnectionTarget(host="10.0.0.5", port=9000, key="xyz")

    t3 = parse_connection_string("192.168.0.15:8765#mysecret")
    assert t3 == ConnectionTarget(host="192.168.0.15", port=8765, key="mysecret")

    t4 = parse_connection_string("192.168.0.15|mysecret")
    assert t4 == ConnectionTarget(host="192.168.0.15", port=8765, key="mysecret")

    with pytest.raises(ValueError):
        parse_connection_string("")
    with pytest.raises(ValueError):
        parse_connection_string("192.168.1.1:8765")


def test_network_helpers() -> None:
    key = generate_key()
    assert len(key) >= 8
    ips = get_lan_ips()
    assert len(ips) >= 1
    port = find_available_port(18765)
    assert 1 <= port <= 65535
    # Public IP should not match a local LAN adapter
    assert find_matching_local_ip("8.8.8.8") is None


def test_key_mapping() -> None:
    assert resolve_vk("KeyA") == ord("A")
    assert resolve_vk("Return") == 0x0D
    assert resolve_vk("Enter") == 0x0D
    assert resolve_vk("Escape") == 0x1B
    assert resolve_vk("MetaLeft") == 0x5B


def test_screen_capture() -> None:
    monitors = list_monitors()
    assert len(monitors) >= 1
    cap = ScreenCapturer(monitor_index=0, quality=60, scale=0.5)
    try:
        frame = cap.capture_frame(force=True)
        assert frame is not None
        jpeg, w, h = frame
        assert len(jpeg) > 100
        assert jpeg[:2] == b"\xff\xd8"  # JPEG SOI
        assert w > 0 and h > 0
    finally:
        cap.close()


def test_host_server_auth_and_stream() -> None:
    port = find_available_port(19765)
    key = "test-secret-key"
    cfg = HostConfig(port=port, key=key, fps=15, quality=50, monitor_index=0, view_only=True)
    server = HostServer(cfg)
    server.start()
    try:
        async def _verify() -> None:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/api/health") as resp:
                    assert resp.status == 200
                    body = await resp.json()
                    assert body["status"] == "ok"

                # Bad key must be rejected with 401
                with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                    await session.ws_connect(f"http://127.0.0.1:{port}/ws?key=wrong")
                assert exc_info.value.status == 401

                # Valid key connects, receives hello JSON and a binary JPEG frame
                async with session.ws_connect(f"http://127.0.0.1:{port}/ws?key={key}") as ws:
                    hello_msg = await asyncio.wait_for(ws.receive(), timeout=3.0)
                    assert hello_msg.type == aiohttp.WSMsgType.TEXT
                    hello = json.loads(hello_msg.data)
                    assert hello["type"] == "hello"
                    assert hello["view_only"] is True

                    frame_msg = await asyncio.wait_for(ws.receive(), timeout=3.0)
                    assert frame_msg.type == aiohttp.WSMsgType.BINARY
                    assert frame_msg.data[0] == 0x01
                    assert frame_msg.data[9:11] == b"\xff\xd8"

        asyncio.run(_verify())
    finally:
        server.stop()


def test_version_parsing_and_pyside6_imports() -> None:
    assert parse_version("2.0.1") > parse_version("2.0.0")
    assert parse_version("v2.1.0") > parse_version("2.0.9")
    assert parse_version("2.0.0") == (2, 0, 0)

    import redesk.app  # noqa: F401
    import redesk.client_ui  # noqa: F401
    import redesk.theme  # noqa: F401


