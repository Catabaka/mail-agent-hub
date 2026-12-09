"""SQLite 连接管理。

Windows 下未关闭的连接会锁住数据库文件，因此只通过 ``connect`` 上下文管理器
取得连接：成功则提交，异常则回滚，任何情况都关闭。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Callable, Concatenate, Iterator, Optional, ParamSpec, TypeVar

from backend.db.paths import APP_ROOT, db_path
from backend.schemas import Workspace

SCHEMA_PATH = APP_ROOT / "contracts" / "schema.sql"
BUSY_TIMEOUT_SECONDS = 10.0
_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_emails_account_read_id ON emails (account_id, is_read, id);
CREATE INDEX IF NOT EXISTS idx_emails_id_read ON emails (id, is_read);
"""

def _ensure_schema(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA user_version").fetchone()[0]:
        return
    # Version 0 is both a fresh database and the original unversioned schema.
    conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_PATH.read_text(encoding="utf-8") + "\n" + _INDEXES)
    with conn:
        if not conn.execute("PRAGMA user_version").fetchone()[0]:
            version = 2 if _create_search_index(conn) else 1
            conn.execute(f"PRAGMA user_version = {version}")

def _create_search_index(conn: sqlite3.Connection) -> bool:
    if sqlite3.sqlite_version_info < (3, 34) or not conn.execute(
        "SELECT sqlite_compileoption_used('ENABLE_FTS5')"
    ).fetchone()[0]:
        return False
    columns = "subject, sender_name, sender_address, body_text"
    try:
        conn.execute(f"""CREATE VIRTUAL TABLE email_search USING fts5(
            {columns}, content='emails', content_rowid='rowid', tokenize='trigram',
            detail='none', columnsize=0)""")
    except sqlite3.OperationalError as exc:
        if "no such tokenizer" in str(exc):
            return False
        raise
    new = ", ".join(f"new.{column}" for column in columns.split(", "))
    old = ", ".join(f"old.{column}" for column in columns.split(", "))
    insert = f"INSERT INTO email_search(rowid, {columns}) VALUES (new.rowid, {new});"
    delete = f"INSERT INTO email_search(email_search, rowid, {columns}) VALUES ('delete', old.rowid, {old});"
    for event, body in (("INSERT", insert), ("DELETE", delete), (f"UPDATE OF {columns}", delete + insert)):
        conn.execute(f"CREATE TRIGGER trg_search_{event.split()[0]} AFTER {event} ON emails BEGIN {body} END")
    conn.execute("INSERT INTO email_search(email_search) VALUES ('rebuild')")
    return True

@contextmanager
def read_snapshot(conn: sqlite3.Connection) -> Iterator[None]:
    """Keep count and rows consistent without taking a write lock."""
    if conn.in_transaction:
        yield
    else:
        conn.execute("BEGIN")
        try:
            yield
        finally:
            conn.rollback()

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

_P = ParamSpec("_P")
_T = TypeVar("_T")

def run_db(operation: Callable[Concatenate[sqlite3.Connection, _P], _T], *args: _P.args, **kwargs: _P.kwargs) -> _T:
    """Run one repository operation in its own managed connection."""
    with connect() as conn:
        return operation(conn, *args, **kwargs)

def init_db(workspace: Optional[Workspace] = None) -> None:
    with connect(workspace):
        pass
