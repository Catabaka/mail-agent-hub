"""Agent 会话历史。"""

from __future__ import annotations

import sqlite3
from typing import Optional, Sequence

from pydantic import TypeAdapter

from backend.db.util import from_db_time, new_id, to_db_time, utcnow
from backend.schemas import (
    AgentEvent,
    ApiError,
    ChatMessage,
    ChatRole,
    ChatSession,
    ChatSessionDetail,
    ErrorCode,
)

_EVENTS = TypeAdapter(list[AgentEvent])


def _session(row: sqlite3.Row) -> ChatSession:
    return ChatSession(
        id=row["id"],
        title=row["title"],
        created_at=from_db_time(row["created_at"]),
        updated_at=from_db_time(row["updated_at"]),
    )


def _message(row: sqlite3.Row) -> ChatMessage:
    return ChatMessage(
        id=row["id"],
        session_id=row["session_id"],
        role=row["role"],
        content=row["content"],
        events=_EVENTS.validate_json(row["events_json"]),
        created_at=from_db_time(row["created_at"]),
    )


def _not_found(session_id: str) -> ApiError:
    return ApiError(ErrorCode.SESSION_NOT_FOUND, "会话不存在", {"session_id": session_id})


def create_session(conn: sqlite3.Connection, title: str, session_id: Optional[str] = None) -> ChatSession:
    session_id = session_id or new_id("ses")
    now = to_db_time(utcnow())
    conn.execute(
        "INSERT INTO chat_sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (session_id, title, now, now),
    )
    return get_session(conn, session_id)


def get_session(conn: sqlite3.Connection, session_id: str) -> ChatSession:
    row = conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise _not_found(session_id)
    return _session(row)


def list_sessions(conn: sqlite3.Connection) -> list[ChatSession]:
    return [_session(r) for r in conn.execute("SELECT * FROM chat_sessions ORDER BY updated_at DESC, rowid DESC")]


def get_session_detail(conn: sqlite3.Connection, session_id: str) -> ChatSessionDetail:
    session = get_session(conn, session_id)
    rows = conn.execute(
        "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY created_at, rowid", (session_id,)
    ).fetchall()
    return ChatSessionDetail(**session.model_dump(), messages=[_message(r) for r in rows])


def add_message(
    conn: sqlite3.Connection,
    session_id: str,
    role: ChatRole,
    content: str,
    events: Sequence[AgentEvent] = (),
    message_id: Optional[str] = None,
) -> ChatMessage:
    get_session(conn, session_id)
    message_id = message_id or new_id("msg")
    now = to_db_time(utcnow())
    conn.execute(
        """INSERT INTO chat_messages (id, session_id, role, content, events_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (message_id, session_id, role.value, content, _EVENTS.dump_json(list(events)).decode("utf-8"), now),
    )
    conn.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
    return _message(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (message_id,)).fetchone())


def rename_session(conn: sqlite3.Connection, session_id: str, title: str) -> ChatSession:
    get_session(conn, session_id)
    conn.execute("UPDATE chat_sessions SET title = ? WHERE id = ?", (title, session_id))
    return get_session(conn, session_id)


def delete_session(conn: sqlite3.Connection, session_id: str) -> None:
    if conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,)).rowcount == 0:
        raise _not_found(session_id)
