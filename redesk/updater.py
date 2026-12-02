"""On-the-fly updater for reDesk via GitHub."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

from . import GITHUB_BRANCH, GITHUB_REPO, __version__

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Managed paths that are replaced during an update (preserves .git, .venv, local data)
MANAGED_DIRS = ("redesk", "tests")
MANAGED_FILES = (
    "main.py",
    "VERSION",
    "requirements.txt",
    "start.bat",
    "update.bat",
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
)


@dataclass(frozen=True)
class UpdateInfo:
    available: bool
    current: str
    latest: str
    error: str | None = None


def parse_version(ver: str) -> tuple[int, ...]:
    """Parse a SemVer string like '2.0.1' into a comparable tuple (2, 0, 1)."""
    clean = ver.strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0,)


def check_for_updates(timeout: float = 6.0) -> UpdateInfo:
    """Check remote VERSION on GitHub against local __version__."""
    url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/VERSION?t={int(time.time())}"
    req = urllib.request.Request(url, headers={"User-Agent": f"reDesk/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latest = resp.read().decode("utf-8").strip()
        avail = parse_version(latest) > parse_version(__version__)
        return UpdateInfo(available=avail, current=__version__, latest=latest)
    except Exception as exc:
        return UpdateInfo(available=False, current=__version__, latest=__version__, error=str(exc))


def perform_update(project_dir: Path | None = None, *, restart: bool = False) -> tuple[bool, str]:
    """Download latest archive from GitHub, replace old files, install deps, and optionally restart."""
    root = (project_dir or PROJECT_ROOT).resolve()
    zip_url = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"

    with tempfile.TemporaryDirectory(prefix="redesk_upd_") as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / "update.zip"

        try:
            req = urllib.request.Request(zip_url, headers={"User-Agent": f"reDesk/{__version__}"})
            with urllib.request.urlopen(req, timeout=30.0) as resp, open(zip_path, "wb") as f:
                shutil.copyfileobj(resp, f)
        except Exception as exc:
            return False, f"Ошибка скачивания обновления: {exc}"

        extract_dir = tmp_path / "extracted"
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)
        except Exception as exc:
            return False, f"Ошибка распаковки архива: {exc}"

        subdirs = [p for p in extract_dir.iterdir() if p.is_dir()]
        if not subdirs:
            return False, "Архив обновления пуст."
        src_root = subdirs[0]

        old_req = (root / "requirements.txt").read_text(encoding="utf-8") if (root / "requirements.txt").exists() else ""

        # Remove old managed directories and files
        for d in MANAGED_DIRS:
            target_d = root / d
            if target_d.exists():
                shutil.rmtree(target_d, ignore_errors=True)
        for fn in MANAGED_FILES:
            target_f = root / fn
            if target_f.exists():
                try:
                    target_f.unlink()
                except OSError:
                    pass

        # Copy new directories and files
        for d in MANAGED_DIRS:
            src_d = src_root / d
            if src_d.exists():
                shutil.copytree(src_d, root / d, dirs_exist_ok=True)
        for fn in MANAGED_FILES:
            src_f = src_root / fn
            if src_f.exists():
                shutil.copy2(src_f, root / fn)

        new_ver_file = root / "VERSION"
        new_ver = new_ver_file.read_text(encoding="utf-8").strip() if new_ver_file.exists() else "?"

        new_req = (root / "requirements.txt").read_text(encoding="utf-8") if (root / "requirements.txt").exists() else ""
        if new_req and new_req != old_req:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", str(root / "requirements.txt"), "--quiet"],
                cwd=str(root),
                check=False,
            )

    if restart:
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([sys.executable, str(root / "main.py")], cwd=str(root), creationflags=flags)

    return True, f"Обновлено до версии v{new_ver}."


def main() -> int:
    print(f"Текущая версия reDesk: v{__version__}")
    info = check_for_updates()
    if info.error:
        print(f"Не удалось проверить обновления: {info.error}")
        return 1
    if not info.available:
        print(f"Установлена актуальная версия (v{info.current}).")
    else:
        print(f"Найдена новая версия: v{info.latest}. Загрузка...")
    ok, msg = perform_update(restart=True)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

