"""Network utilities: LAN IP detection, connection link/key generation & parsing, firewall helper."""

from __future__ import annotations

import base64
import ipaddress
import secrets
import socket
import subprocess
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class ConnectionTarget:
    host: str
    port: int
    key: str

    def to_http_url(self) -> str:
        return f"http://{self.host}:{self.port}/?key={self.key}"

    def to_redesk_uri(self) -> str:
        return f"redesk://{self.host}:{self.port}?key={self.key}"

    def to_short_code(self) -> str:
        return f"{self.host}:{self.port}#{self.key}"


def generate_key(length_bytes: int = 9) -> str:
    """Generate a URL-safe random connection key (e.g. 12 chars)."""
    return secrets.token_urlsafe(length_bytes)


def get_lan_ips() -> list[str]:
    """Return a prioritized list of local IPv4 addresses (private LAN IPs first)."""
    ips: list[str] = []

    # Primary outbound interface IP (best guess for active LAN adapter)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.2)
            s.connect(("192.0.2.1", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass

    # All interface addresses via hostname resolution
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    def _sort_key(ip_str: str) -> tuple[int, int, str]:
        try:
            addr = ipaddress.IPv4Address(ip_str)
            # Prefer real LAN subnets (192.168.x.x, then 10.x.x.x, then 172.16-31.x.x)
            # and deprioritize typical virtual host-only/WSL gateway ".1" addresses
            if addr.is_private and not addr.is_link_local:
                is_virtual_gw = 1 if ip_str.endswith(".1") else 0
                if ip_str.startswith("192.168."):
                    return (0, is_virtual_gw, ip_str)
                if ip_str.startswith("10."):
                    return (1, is_virtual_gw, ip_str)
                return (2, is_virtual_gw, ip_str)
            if addr.is_link_local:
                return (4, 0, ip_str)
            return (3, 0, ip_str)
        except ValueError:
            return (5, 0, ip_str)

    ips.sort(key=_sort_key)
    return ips or ["127.0.0.1"]


def find_available_port(preferred: int = 8765, max_tries: int = 20) -> int:
    """Return `preferred` if bindable on 0.0.0.0, otherwise scan nearby ports."""
    for offset in range(max_tries):
        port = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("0.0.0.0", 0))
        return int(s.getsockname()[1])


def parse_connection_string(raw: str, default_port: int = 8765) -> ConnectionTarget:
    """Parse http://, redesk://, or IP:PORT#KEY / IP:PORT|KEY strings."""
    text = raw.strip()
    if not text:
        raise ValueError("Пустая строка подключения")

    if "://" in text:
        parsed = urlparse(text)
        host = parsed.hostname
        if not host:
            raise ValueError("Не удалось определить IP/хост в ссылке")
        port = parsed.port or (443 if parsed.scheme == "https" else default_port)
        qs = parse_qs(parsed.query)
        key = (qs.get("key") or qs.get("token") or [""])[0] or parsed.fragment
        if not key:
            raise ValueError("В ссылке отсутствует ключ подключения (key)")
        return ConnectionTarget(host=host, port=port, key=key)

    # Support IP:PORT#KEY or IP:PORT|KEY
    key = ""
    addr_part = text
    for sep in ("#", "|", "@"):
        if sep in text:
            addr_part, key = text.split(sep, 1)
            break

    addr_part = addr_part.strip()
    key = key.strip()
    if not key:
        raise ValueError("Укажите ключ подключения (например: 192.168.1.10:8765#КЛЮЧ)")

    if ":" in addr_part:
        host, port_str = addr_part.rsplit(":", 1)
        try:
            port = int(port_str)
        except ValueError as exc:
            raise ValueError(f"Некорректный порт: {port_str}") from exc
    else:
        host = addr_part
        port = default_port

    if not host:
        raise ValueError("Не указан IP-адрес хоста")

    return ConnectionTarget(host=host, port=port, key=key)


def find_matching_local_ip(remote_host: str) -> str | None:
    """Find a local IPv4 address in the same /24 (or /16) subnet as `remote_host`."""
    try:
        target_ip = ipaddress.IPv4Address(remote_host)
    except ValueError:
        return None
    if not target_ip.is_private:
        return None

    lan_ips = get_lan_ips()
    target_parts = remote_host.split(".")
    for ip in lan_ips:
        if ip.split(".")[:3] == target_parts[:3]:
            return ip
    for ip in lan_ips:
        if ip.split(".")[:2] == target_parts[:2]:
            return ip
    return None


def _run_elevated_powershell(script: str, timeout: int = 25) -> tuple[bool, str]:
    """Run a PowerShell script with UAC elevation using -EncodedCommand to avoid quoting bugs."""
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    wrapper = (
        f"$p = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
        f"-ArgumentList '-NoProfile', '-EncodedCommand', '{encoded}'; "
        f"exit $p.ExitCode"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", wrapper],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout or "").strip() or f"Код ошибки: {proc.returncode}"


def add_windows_firewall_rule(port: int, rule_name: str = "reDesk Remote Access") -> tuple[bool, str]:
    """Open TCP port in Windows Defender Firewall for all profiles (elevates via UAC if needed)."""
    ps_script = (
        f'netsh advfirewall firewall delete rule name="{rule_name} (TCP {port})" | Out-Null; '
        f'netsh advfirewall firewall add rule name="{rule_name} (TCP {port})" '
        f'dir=in action=allow protocol=TCP localport={port} profile=any'
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0:
            return True, f"Порт TCP {port} открыт в брандмауэре Windows (все профили)."
        ok, err = _run_elevated_powershell(ps_script)
        if ok:
            return True, f"Порт TCP {port} открыт в брандмауэре Windows (с правами администратора)."
        return False, err
    except Exception as exc:
        return False, str(exc)


def setup_lan_for_vpn(lan_ip: str, port: int) -> tuple[bool, str]:
    """Open firewall (profile=any) and add a high-priority on-link /24 LAN route to bypass VPN capture."""
    parts = lan_ip.split(".")
    if len(parts) != 4:
        return add_windows_firewall_rule(port)
    subnet = f"{parts[0]}.{parts[1]}.{parts[2]}.0"

    ps_script = (
        f'netsh advfirewall firewall delete rule name="reDesk Remote Access (TCP {port})" | Out-Null; '
        f'netsh advfirewall firewall add rule name="reDesk Remote Access (TCP {port})" '
        f'dir=in action=allow protocol=TCP localport={port} profile=any; '
        f'$iface = (Get-NetIPAddress -IPAddress "{lan_ip}" -AddressFamily IPv4 -ErrorAction SilentlyContinue).InterfaceIndex; '
        f'if ($iface) {{ '
        f'Remove-NetRoute -DestinationPrefix "{subnet}/24" -Confirm:$false -ErrorAction SilentlyContinue; '
        f'New-NetRoute -DestinationPrefix "{subnet}/24" -InterfaceIndex $iface -NextHop "0.0.0.0" -RouteMetric 1 -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Out-Null '
        f'}}'
    )
    try:
        ok, err = _run_elevated_powershell(ps_script)
        if ok:
            return True, f"Порт TCP {port} открыт и добавлен приоритетный маршрут {subnet}/24 в обход VPN."
        return False, err or "Отменено пользователем или недостаточно прав."
    except Exception as exc:
        return False, str(exc)

