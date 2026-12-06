"""AI 抽取结果。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Iterable, Optional

from backend.db.util import dumps, from_db_time, to_db_time, utcnow
from backend.schemas import (
    AIExtraction,
    AISource,
    ApiError,
    Category,
    ErrorCode,
    Money,
    Urgency,
)


def extraction_from_row(row: sqlite3.Row, prefix: str = "") -> AIExtraction:
    amount_value = row[prefix + "amount_value"]
    return AIExtraction(
        category=row[prefix + "category"],
        summary=row[prefix + "summary"],
        urgency=row[prefix + "urgency"],
        ddl=from_db_time(row[prefix + "ddl"]),
        action_links=json.loads(row[prefix + "action_links_json"]),
        amount=None
        if amount_value is None
        else Money(value=amount_value, currency=row[prefix + "amount_currency"] or "CNY"),
        needs_reply=bool(row[prefix + "needs_reply"]),
    )


def _require_email(conn: sqlite3.Connection, email_id: str) -> None:
    if conn.execute("SELECT 1 FROM emails WHERE id = ?", (email_id,)).fetchone() is None:
        raise ApiError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在", {"email_id": email_id})


def get_ai_result(conn: sqlite3.Connection, email_id: str) -> Optional[AIExtraction]:
    row = conn.execute("SELECT * FROM email_ai WHERE email_id = ?", (email_id,)).fetchone()
    return extraction_from_row(row) if row else None


def save_ai_result(
    conn: sqlite3.Connection,
    email_id: str,
    extraction: AIExtraction,
    source: AISource,
    *,
    matched_rule_ids: Iterable[str] = (),
    classified_at: Optional[datetime] = None,
    error: Optional[str] = None,
) -> None:
    _require_email(conn, email_id)
    conn.execute(
        """INSERT INTO email_ai (email_id, category, summary, urgency, ddl, action_links_json,
                                 amount_value, amount_currency, needs_reply, source, classified_at,
                                 matched_rule_ids_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (email_id) DO UPDATE SET
               category = excluded.category, summary = excluded.summary, urgency = excluded.urgency,
               ddl = excluded.ddl, action_links_json = excluded.action_links_json,
               amount_value = excluded.amount_value, amount_currency = excluded.amount_currency,
               needs_reply = excluded.needs_reply, source = excluded.source,
               classified_at = excluded.classified_at,
               matched_rule_ids_json = excluded.matched_rule_ids_json""",
        (email_id, extraction.category.value, extraction.summary, extraction.urgency.value,
         to_db_time(extraction.ddl) if extraction.ddl else None,
         dumps([link.model_dump() for link in extraction.action_links]),
         extraction.amount.value if extraction.amount else None,
         extraction.amount.currency if extraction.amount else None,
         int(extraction.needs_reply), source.value, to_db_time(classified_at or utcnow()),
         dumps(list(matched_rule_ids))),
    )
    conn.execute("UPDATE emails SET ai_status = 'done', ai_error = ? WHERE id = ?", (error, email_id))


def mark_ai_failed(conn: sqlite3.Connection, email_id: str, error: str) -> None:
    """已有结果时保留为 done，只记录错误（SPEC §5.1）。"""
    _require_email(conn, email_id)
    conn.execute(
        """UPDATE emails SET ai_error = ?,
               ai_status = CASE WHEN EXISTS (SELECT 1 FROM email_ai WHERE email_id = emails.id)
                                THEN 'done' ELSE 'failed' END
           WHERE id = ?""",
        (error, email_id),
    )


def override_ai_result(
    conn: sqlite3.Connection,
    email_id: str,
    *,
    category: Optional[Category] = None,
    urgency: Optional[Urgency] = None,
    needs_reply: Optional[bool] = None,
) -> None:
    """用户手改：来源置为 manual。"""
    _require_email(conn, email_id)
    cursor = conn.execute(
        """UPDATE email_ai SET category = COALESCE(?, category), urgency = COALESCE(?, urgency),
               needs_reply = COALESCE(?, needs_reply), source = 'manual', classified_at = ?
           WHERE email_id = ?""",
        (category.value if category else None, urgency.value if urgency else None,
         None if needs_reply is None else int(needs_reply), to_db_time(utcnow()), email_id),
    )
    if cursor.rowcount == 0:
        raise ApiError(ErrorCode.EMAIL_NOT_CLASSIFIED, "邮件尚无 AI 结果，无法修改", {"email_id": email_id})


def delete_ai_result(conn: sqlite3.Connection, email_id: str) -> None:
    conn.execute("DELETE FROM email_ai WHERE email_id = ?", (email_id,))
    conn.execute("UPDATE emails SET ai_status = 'pending', ai_error = NULL WHERE id = ?", (email_id,))
