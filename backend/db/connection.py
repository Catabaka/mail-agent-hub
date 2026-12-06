"""SQLite 连接管理。

Windows 下未关闭的连接会锁住数据库文件，因此只通过 ``connect`` 上下文管理器
取得连接：成功则提交，异常则回滚，任何情况都关闭。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator, Optional

from backend.db.paths import APP_ROOT, db_path
from backend.schemas import Workspace

SCHEMA_PATH = APP_ROOT / "contracts" / "schema.sql"
BUSY_TIMEOUT_SECONDS = 10.0
_LAST_SCHEMA_OBJECT = "trg_approvals_immutable_call"


def _ensure_schema(conn: sqlite3.Connection) -> None:
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (_LAST_SCHEMA_OBJECT,)).fetchone()
    if found is None:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


@contextmanager
def connect(workspace: Optional[Workspace] = None) -> Iterator[sqlite3.Connection]:
    path = db_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_SECONDS)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        _ensure_schema(conn)
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(workspace: Optional[Workspace] = None) -> None:
    with connect(workspace):
        pass
