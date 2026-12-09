"""三个本地 MCP Server 共用的部分。

Server 是独立进程：不导入 backend.db / backend.mail，只读打开 SQLite（SPEC §8.3）。
工作区在每次工具调用时重新解析（SPEC §3.3）。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from mcp.server.lowlevel.server import request_ctx

from mcp_servers._filesystem import checked_workspace, data_dir, ensure_inside, is_link, read_workspace, safe_filename
from mcp_servers._queries import amount_of as amount_of, extraction_fields

WORKSPACE_META = "mailagent.hub/workspace"

def workspace_dir() -> Path:
    root = data_dir()
    current = read_workspace(root)
    context = request_ctx.get(None)
    expected = context.meta.model_extra.get(WORKSPACE_META) if context and context.meta else None
    if expected is not None and expected != current:
        raise ValueError("工作区已切换，未执行")
    return checked_workspace(root, current)

@contextmanager
def open_database(workspace: Path) -> Iterator[sqlite3.Connection]:
    path = workspace / "mailagent.db"
    if is_link(path) or not path.is_file():
        raise ValueError("当前工作区还没有邮件数据库，请先同步邮箱或导入演示邮件")
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN")
        yield conn
    finally:
        conn.close()

def require_email(conn: sqlite3.Connection, email_id: str) -> sqlite3.Row:
    row = conn.execute(
        """SELECT e.id, e.account_id, e.subject, e.sender_name, e.sender_address, e.to_json, e.date,
                  e.snippet, e.body_text,
                  a.category, a.summary, a.urgency, a.ddl, a.action_links_json, a.amount_value,
                  a.amount_currency, a.needs_reply
           FROM emails e LEFT JOIN email_ai a ON a.email_id = e.id WHERE e.id = ?""",
        (email_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"邮件不存在: {email_id}")
    return row

def attachment_rows(conn: sqlite3.Connection, email_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, filename, content_type, size, rel_path, extracted_text FROM attachments "
        "WHERE email_id = ? ORDER BY rowid",
        (email_id,),
    ).fetchall()

def sender_of(row: sqlite3.Row) -> dict[str, str]:
    return {"name": row["sender_name"], "address": row["sender_address"]}

def format_sender(row: sqlite3.Row) -> str:
    name, address = row["sender_name"], row["sender_address"]
    return f"{name} <{address}>" if name else address

def ai_of(row: sqlite3.Row) -> Optional[dict[str, Any]]:
    if row["category"] is None:
        return None
    fields = extraction_fields(row)
    fields["ddl"] = local_iso(fields["ddl"])
    return fields

def local_time(db_time: str) -> datetime:
    """DB 中的 UTC 时间转为本机时区。"""
    return datetime.fromisoformat(db_time).astimezone()

def local_iso(db_time: Optional[str]) -> Optional[str]:
    return local_time(db_time).isoformat() if db_time else None
