"""三个本地 MCP Server 共用的部分。

Server 是独立进程：不导入 backend.db / backend.mail，只读打开 SQLite（SPEC §8.3）。
工作区在每次工具调用时重新解析（SPEC §3.3）。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁩﻿]")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in "123456789¹²³"
}


def data_dir() -> Path:
    configured = os.environ.get("MAILAGENT_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "MailAgentHub"


def workspace_dir() -> Path:
    root = data_dir()
    try:
        name = json.loads((root / "workspace.json").read_text(encoding="utf-8-sig"))["workspace"]
    except (OSError, ValueError, KeyError, TypeError):
        name = "live"
    return root / (name if name in ("live", "demo") else "live")


@contextmanager
def open_database(workspace: Path) -> Iterator[sqlite3.Connection]:
    path = workspace / "mailagent.db"
    if not path.is_file():
        raise ValueError("当前工作区还没有邮件数据库，请先同步邮箱或导入演示邮件")
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        conn.row_factory = sqlite3.Row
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


def amount_of(row: sqlite3.Row) -> Optional[dict[str, Any]]:
    if row["amount_value"] is None:
        return None
    return {"value": row["amount_value"], "currency": row["amount_currency"] or "CNY"}


def ai_of(row: sqlite3.Row) -> Optional[dict[str, Any]]:
    if row["category"] is None:
        return None
    return {
        "category": row["category"],
        "summary": row["summary"],
        "urgency": row["urgency"],
        "ddl": local_iso(row["ddl"]),
        "action_links": json.loads(row["action_links_json"]),
        "amount": amount_of(row),
        "needs_reply": bool(row["needs_reply"]),
    }


def local_time(db_time: str) -> datetime:
    """DB 中的 UTC 时间转为本机时区。"""
    return datetime.fromisoformat(db_time).astimezone()


def local_iso(db_time: Optional[str]) -> Optional[str]:
    return local_time(db_time).isoformat() if db_time else None


def safe_filename(name: str, default: str = "file", max_length: int = 100) -> str:
    """清洗不可信字符串，使其可作 Windows 文件名（SPEC §3.6）。"""
    cleaned = unicodedata.normalize("NFC", name or "")
    cleaned = _INVISIBLE.sub("", cleaned).encode("utf-8", "replace").decode("utf-8")
    cleaned = _ILLEGAL.sub("_", cleaned).strip(" .")
    if not cleaned:
        return default
    stem, dot, suffix = cleaned.rpartition(".")
    if not dot or not stem or len(suffix) >= 16:
        stem, suffix = cleaned, ""
    else:
        suffix = "." + suffix
    if stem.split(".")[0].strip().upper() in _RESERVED:
        stem = "_" + stem
    stem = stem[: max(1, max_length - len(suffix))].rstrip(" .") or default
    return stem + suffix


def ensure_inside(base: Path, target: Path) -> Path:
    base, resolved = base.resolve(), target.resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError(f"拒绝访问工作区之外的路径: {target}")
    return resolved
