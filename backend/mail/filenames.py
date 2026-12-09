"""把不可信的附件名清洗成可安全落盘的 Windows 文件名（SPEC §3.6）。"""

from __future__ import annotations

from pathlib import Path

from mcp_servers._filesystem import safe_filename

def unique_name(directory: Path, name: str) -> str:
    """目录内不重名的文件名（大小写不敏感，随文件系统）。"""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, index = name, 2
    while (directory / candidate).exists():
        candidate = f"{stem} ({index}){suffix}"
        index += 1
    return candidate
