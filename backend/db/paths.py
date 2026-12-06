"""数据目录与工作区解析（SPEC §3.3）。

每次调用都重新读取，不缓存。``use_workspace`` 用于让后台任务（同步、演示导入）
固定在启动时的工作区，不受中途切换影响。
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator, Optional

from backend.schemas import Workspace

APP_ROOT = Path(__file__).resolve().parents[2]

_pinned: ContextVar[Optional[Workspace]] = ContextVar("mailagent_workspace", default=None)


def data_dir() -> Path:
    configured = os.environ.get("MAILAGENT_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "MailAgentHub"


def stored_workspace() -> Workspace:
    """workspace.json 中记录的当前工作区；缺失或损坏时视为 live。"""
    try:
        raw = json.loads((data_dir() / "workspace.json").read_text(encoding="utf-8-sig"))
        return Workspace(raw["workspace"])
    except (OSError, ValueError, KeyError, TypeError):
        return Workspace.LIVE


def active_workspace() -> Workspace:
    return _pinned.get() or stored_workspace()


def set_active_workspace(workspace: Workspace) -> None:
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    temp = root / "workspace.json.tmp"
    temp.write_text(json.dumps({"workspace": workspace.value}), encoding="utf-8")
    os.replace(temp, root / "workspace.json")


@contextmanager
def use_workspace(workspace: Workspace) -> Iterator[None]:
    token = _pinned.set(workspace)
    try:
        yield
    finally:
        _pinned.reset(token)


def workspace_dir(workspace: Optional[Workspace] = None) -> Path:
    return data_dir() / (workspace or active_workspace()).value


def db_path(workspace: Optional[Workspace] = None) -> Path:
    return workspace_dir(workspace) / "mailagent.db"


def attachments_dir(workspace: Optional[Workspace] = None) -> Path:
    return workspace_dir(workspace) / "attachments"


def archive_dir(workspace: Optional[Workspace] = None) -> Path:
    return workspace_dir(workspace) / "archive"


def calendar_dir(workspace: Optional[Workspace] = None) -> Path:
    return workspace_dir(workspace) / "calendar"


def drafts_dir(workspace: Optional[Workspace] = None) -> Path:
    return workspace_dir(workspace) / "drafts"


def resolve_in_workspace(rel_path: str, workspace: Optional[Workspace] = None) -> Path:
    """把 DB 中的相对路径解析为绝对路径，拒绝越出工作区。"""
    base = workspace_dir(workspace).resolve()
    target = (base / rel_path).resolve()
    if base != target and base not in target.parents:
        raise ValueError(f"路径越出工作区: {rel_path!r}")
    return target
