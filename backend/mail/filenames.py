"""把不可信的附件名清洗成可安全落盘的 Windows 文件名（SPEC §3.6）。"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# 零宽字符与双向控制符：可用来伪装扩展名
_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁩﻿]")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in "123456789¹²³"
}
_MAX_SUFFIX = 16


def safe_filename(name: str, default: str = "file", max_length: int = 100) -> str:
    cleaned = unicodedata.normalize("NFC", name or "")
    cleaned = _INVISIBLE.sub("", cleaned)
    cleaned = cleaned.encode("utf-8", "replace").decode("utf-8")  # 去掉孤立代理项
    cleaned = _ILLEGAL.sub("_", cleaned).strip(" .")
    if not cleaned:
        return default
    stem, dot, suffix = cleaned.rpartition(".")
    if not dot or not stem or len(suffix) >= _MAX_SUFFIX:
        stem, suffix = cleaned, ""
    else:
        suffix = "." + suffix
    if stem.split(".")[0].strip().upper() in _RESERVED:
        stem = "_" + stem
    stem = stem[: max(1, max_length - len(suffix))].rstrip(" .") or default
    return stem + suffix


def unique_name(directory: Path, name: str) -> str:
    """目录内不重名的文件名（大小写不敏感，随文件系统）。"""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, index = name, 2
    while (directory / candidate).exists():
        candidate = f"{stem} ({index}){suffix}"
        index += 1
    return candidate
