"""数据目录与工作区解析（SPEC §3.3）。

每次调用都重新读取，不缓存。``use_workspace`` 用于让后台任务（同步、演示导入）
固定在启动时的工作区，不受中途切换影响。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator, Optional

from backend.schemas import Workspace
from mcp_servers._filesystem import atomic_write, checked_workspace, data_dir, ensure_inside, is_link, read_workspace

APP_ROOT = Path(__file__).resolve().parents[2]

_pinned: ContextVar[Optional[Workspace]] = ContextVar("mailagent_workspace", default=None)

def stored_workspace() -> Workspace:
    return Workspace(read_workspace(data_dir()))

def active_workspace() -> Workspace:
    return _pinned.get() or stored_workspace()

def set_active_workspace(workspace: Workspace) -> None:
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    atomic_write(root / "workspace.json", json.dumps({"workspace": workspace.value}).encode("utf-8"))

@contextmanager
def use_workspace(workspace: Workspace) -> Iterator[None]:
    token = _pinned.set(workspace)
    try:
        yield
    finally:
        _pinned.reset(token)

def workspace_dir(workspace: Optional[Workspace] = None) -> Path:
    root = data_dir()
    chosen = workspace or _pinned.get()
    return checked_workspace(root, chosen.value if chosen else read_workspace(root))

def db_path(workspace: Optional[Workspace] = None) -> Path:
    path = workspace_dir(workspace) / "mailagent.db"
    if is_link(path):
        raise ValueError(f"数据库文件不能是链接: {path}")
    return path

def resolve_in_workspace(rel_path: str, workspace: Optional[Workspace] = None) -> Path:
    """把 DB 中的相对路径解析为绝对路径，拒绝越出工作区。"""
    base = workspace_dir(workspace)
    return ensure_inside(base, base / rel_path)
