"""Filesystem helpers shared by the backend and the standalone MCP servers."""
from __future__ import annotations

import json
import os
import re
import stat
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# 零宽字符与双向控制符：可用来伪装扩展名
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in "123456789¹²³"
}

def safe_filename(name: str, default: str = "file", max_length: int = 100) -> str:
    if max_length < 1:
        raise ValueError("max_length must be positive")
    cleaned = unicodedata.normalize("NFC", name or "")
    cleaned = _INVISIBLE.sub("", cleaned).encode("utf-8", "replace").decode("utf-8")
    cleaned = _ILLEGAL.sub("_", cleaned).strip(" .")
    if not cleaned:
        return safe_filename(default, "file", max_length)
    stem, dot, suffix = cleaned.rpartition(".")
    if not dot or not stem or len(suffix) >= 16 or len(suffix) + 1 >= max_length:
        stem, suffix = cleaned, ""
    else:
        suffix = "." + suffix
    available = max_length - len(suffix)
    stem = stem[:available].rstrip(" .") or "_"
    if stem.split(".")[0].strip().upper() in _RESERVED:
        stem = ("_" + stem)[:available].rstrip(" .")
    return (stem + suffix).strip(" .")

def data_dir() -> Path:
    configured = os.environ.get("MAILAGENT_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "MailAgentHub"

def read_workspace(root: Path) -> str:
    try:
        name = json.loads((root / "workspace.json").read_text(encoding="utf-8-sig"))["workspace"]
    except (OSError, ValueError, KeyError, TypeError):
        name = "live"
    return name if name in ("live", "demo") else "live"

def is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )

def checked_workspace(root: Path, name: str) -> Path:
    directory = root / name
    if is_link(directory):
        raise ValueError(f"工作区目录不能是链接: {directory}")
    return directory

def atomic_write(path: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            for attempt in range(10):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 9:
                        raise
                    sleep(0.01)
        finally:
            temporary.unlink(missing_ok=True)

def ensure_inside(base: Path, target: Path) -> Path:
    base, resolved = base.resolve(), target.resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError(f"拒绝访问工作区之外的路径: {target}")
    return resolved
