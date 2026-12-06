"""自然语言自定义规则。"""

from __future__ import annotations

import sqlite3
from typing import Optional

from backend.db.util import from_db_time, new_id, to_db_time, utcnow
from backend.schemas import ApiError, ErrorCode, ParsedRule, Rule


def _to_model(row: sqlite3.Row) -> Rule:
    return Rule(
        id=row["id"],
        natural_text=row["natural_text"],
        parsed=ParsedRule.model_validate_json(row["parsed_json"]),
        enabled=bool(row["enabled"]),
        priority=row["priority"],
        created_at=from_db_time(row["created_at"]),
        updated_at=from_db_time(row["updated_at"]),
    )


def _not_found(rule_id: str) -> ApiError:
    return ApiError(ErrorCode.RULE_NOT_FOUND, "规则不存在", {"rule_id": rule_id})


def create_rule(
    conn: sqlite3.Connection,
    natural_text: str,
    parsed: ParsedRule,
    *,
    enabled: bool = True,
    priority: int = 100,
    rule_id: Optional[str] = None,
) -> Rule:
    rule_id = rule_id or new_id("rule")
    now = to_db_time(utcnow())
    conn.execute(
        """INSERT INTO rules (id, natural_text, parsed_json, enabled, priority, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (rule_id, natural_text, parsed.model_dump_json(), int(enabled), priority, now, now),
    )
    return get_rule(conn, rule_id)


def get_rule(conn: sqlite3.Connection, rule_id: str) -> Rule:
    row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    if row is None:
        raise _not_found(rule_id)
    return _to_model(row)


def list_rules(conn: sqlite3.Connection, *, enabled_only: bool = False) -> list[Rule]:
    """按执行顺序返回（SPEC §6.3）。"""
    where = " WHERE enabled = 1" if enabled_only else ""
    return [_to_model(r) for r in conn.execute(f"SELECT * FROM rules{where} ORDER BY priority, created_at, rowid")]


def update_rule(
    conn: sqlite3.Connection,
    rule_id: str,
    *,
    natural_text: Optional[str] = None,
    parsed: Optional[ParsedRule] = None,
    enabled: Optional[bool] = None,
    priority: Optional[int] = None,
) -> Rule:
    cursor = conn.execute(
        """UPDATE rules SET natural_text = COALESCE(?, natural_text), parsed_json = COALESCE(?, parsed_json),
               enabled = COALESCE(?, enabled), priority = COALESCE(?, priority), updated_at = ?
           WHERE id = ?""",
        (natural_text, parsed.model_dump_json() if parsed else None,
         None if enabled is None else int(enabled), priority, to_db_time(utcnow()), rule_id),
    )
    if cursor.rowcount == 0:
        raise _not_found(rule_id)
    return get_rule(conn, rule_id)


def delete_rule(conn: sqlite3.Connection, rule_id: str) -> None:
    if conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,)).rowcount == 0:
        raise _not_found(rule_id)
