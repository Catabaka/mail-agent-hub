"""邮件与附件。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from backend.db.ai import extraction_from_row
from backend.db.util import dumps, from_db_time, like_pattern, to_db_time
from backend.schemas import (
    AIStatus,
    ApiError,
    AttachmentMeta,
    Category,
    CategoryStat,
    CategoryStats,
    EmailAddress,
    EmailDetail,
    EmailList,
    EmailListQuery,
    EmailSummary,
    ErrorCode,
)


@dataclass
class NewEmail:
    id: str
    account_id: str
    message_id: str
    date: datetime
    folder: str = "INBOX"
    imap_uid: Optional[int] = None
    subject: str = ""
    sender: EmailAddress = field(default_factory=lambda: EmailAddress(name="", address=""))
    to: list[EmailAddress] = field(default_factory=list)
    cc: list[EmailAddress] = field(default_factory=list)
    snippet: str = ""
    body_text: str = ""
    body_html: Optional[str] = None
    is_read: bool = False
    fixture_ai_json: Optional[str] = None


@dataclass
class NewAttachment:
    id: str
    filename: str
    content_type: str
    size: int
    rel_path: str
    extracted_text: Optional[str] = None


_SELECT = """
SELECT e.*,
       EXISTS (SELECT 1 FROM attachments t WHERE t.email_id = e.id) AS has_attachments,
       a.category AS ai_category, a.summary AS ai_summary, a.urgency AS ai_urgency, a.ddl AS ai_ddl,
       a.action_links_json AS ai_action_links_json, a.amount_value AS ai_amount_value,
       a.amount_currency AS ai_amount_currency, a.needs_reply AS ai_needs_reply,
       a.source AS ai_source, a.classified_at AS ai_classified_at,
       a.matched_rule_ids_json AS ai_matched_rule_ids_json
FROM emails e
LEFT JOIN email_ai a ON a.email_id = e.id
"""


def _addresses(raw: str) -> list[EmailAddress]:
    return [EmailAddress(**item) for item in json.loads(raw or "[]")]


def _summary_fields(row: sqlite3.Row) -> dict:
    extraction = extraction_from_row(row, prefix="ai_") if row["ai_category"] is not None else None
    # ai_status 与 ai 是否存在保持一致（SPEC §5.1）
    status = AIStatus.DONE if extraction else AIStatus(row["ai_status"])
    if extraction is None and status == AIStatus.DONE:
        status = AIStatus.PENDING
    return dict(
        id=row["id"],
        account_id=row["account_id"],
        subject=row["subject"],
        sender=EmailAddress(name=row["sender_name"], address=row["sender_address"]),
        date=from_db_time(row["date"]),
        snippet=row["snippet"][:200],
        is_read=bool(row["is_read"]),
        has_attachments=bool(row["has_attachments"]),
        ai_status=status,
        ai=extraction,
    )


def _not_found(email_id: str) -> ApiError:
    return ApiError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在", {"email_id": email_id})


def message_id_exists(conn: sqlite3.Connection, account_id: str, message_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM emails WHERE account_id = ? AND message_id = ?", (account_id, message_id)
        ).fetchone()
        is not None
    )


def insert_email(conn: sqlite3.Connection, email: NewEmail, attachments: list[NewAttachment]) -> bool:
    """按 (account_id, message_id) 去重；已存在返回 False。"""
    cursor = conn.execute(
        """INSERT INTO emails (id, account_id, message_id, folder, imap_uid, subject, sender_name,
                               sender_address, to_json, cc_json, date, snippet, body_text, body_html,
                               is_read, fixture_ai_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (account_id, message_id) DO NOTHING""",
        (email.id, email.account_id, email.message_id, email.folder, email.imap_uid, email.subject,
         email.sender.name, email.sender.address, dumps([a.model_dump() for a in email.to]),
         dumps([a.model_dump() for a in email.cc]), to_db_time(email.date), email.snippet,
         email.body_text, email.body_html, int(email.is_read), email.fixture_ai_json),
    )
    if cursor.rowcount == 0:
        return False
    conn.executemany(
        """INSERT INTO attachments (id, email_id, filename, content_type, size, rel_path, extracted_text)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [(a.id, email.id, a.filename, a.content_type, a.size, a.rel_path, a.extracted_text) for a in attachments],
    )
    return True


def get_email_row(conn: sqlite3.Connection, email_id: str) -> sqlite3.Row:
    row = conn.execute(_SELECT + " WHERE e.id = ?", (email_id,)).fetchone()
    if row is None:
        raise _not_found(email_id)
    return row


def list_attachment_rows(conn: sqlite3.Connection, email_id: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM attachments WHERE email_id = ? ORDER BY rowid", (email_id,)).fetchall()


def get_attachment_row(conn: sqlite3.Connection, email_id: str, attachment_id: str) -> sqlite3.Row:
    get_email_row(conn, email_id)
    row = conn.execute(
        "SELECT * FROM attachments WHERE id = ? AND email_id = ?", (attachment_id, email_id)
    ).fetchone()
    if row is None:
        raise ApiError(ErrorCode.ATTACHMENT_NOT_FOUND, "附件不存在", {"attachment_id": attachment_id})
    return row


def get_email_detail(conn: sqlite3.Connection, email_id: str) -> EmailDetail:
    row = get_email_row(conn, email_id)
    classified = row["ai_category"] is not None
    return EmailDetail(
        **_summary_fields(row),
        message_id=row["message_id"],
        folder=row["folder"],
        to=_addresses(row["to_json"]),
        cc=_addresses(row["cc_json"]),
        body_text=row["body_text"],
        body_html=row["body_html"],
        attachments=[
            AttachmentMeta(id=a["id"], filename=a["filename"], content_type=a["content_type"], size=a["size"])
            for a in list_attachment_rows(conn, email_id)
        ],
        ai_source=row["ai_source"],
        ai_error=row["ai_error"],
        classified_at=from_db_time(row["ai_classified_at"]),
        matched_rule_ids=json.loads(row["ai_matched_rule_ids_json"]) if classified else [],
    )


def list_emails(conn: sqlite3.Connection, query: Optional[EmailListQuery] = None) -> EmailList:
    query = query or EmailListQuery()
    clauses: list[str] = []
    params: list[object] = []
    if query.account_id is not None:
        clauses.append("e.account_id = ?")
        params.append(query.account_id)
    if query.category is not None:
        clauses.append("a.category = ?")
        params.append(query.category.value)
    if query.urgency is not None:
        clauses.append("a.urgency = ?")
        params.append(query.urgency.value)
    if query.needs_reply is not None:
        clauses.append("a.needs_reply = ?")
        params.append(int(query.needs_reply))
    if query.is_read is not None:
        clauses.append("e.is_read = ?")
        params.append(int(query.is_read))
    if query.q and query.q.strip():
        columns = ("e.subject", "e.sender_name", "e.sender_address", "e.body_text")
        clauses.append("(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in columns) + ")")
        params.extend([like_pattern(query.q.strip())] * len(columns))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = conn.execute(
        "SELECT COUNT(*) FROM emails e LEFT JOIN email_ai a ON a.email_id = e.id" + where, params
    ).fetchone()[0]
    rows = conn.execute(
        _SELECT + where + " ORDER BY e.date DESC, e.id LIMIT ? OFFSET ?",
        [*params, query.page_size, (query.page - 1) * query.page_size],
    ).fetchall()
    return EmailList(
        items=[EmailSummary(**_summary_fields(r)) for r in rows],
        total=total,
        page=query.page,
        page_size=query.page_size,
    )


def list_email_ids(conn: sqlite3.Connection, account_id: Optional[str] = None) -> list[str]:
    where, params = ("", ()) if account_id is None else (" WHERE account_id = ?", (account_id,))
    rows = conn.execute("SELECT id FROM emails" + where + " ORDER BY date DESC, id", params)
    return [row[0] for row in rows]


def set_read(conn: sqlite3.Connection, email_id: str, is_read: bool) -> None:
    if conn.execute("UPDATE emails SET is_read = ? WHERE id = ?", (int(is_read), email_id)).rowcount == 0:
        raise _not_found(email_id)


def delete_email(conn: sqlite3.Connection, email_id: str) -> None:
    if conn.execute("DELETE FROM emails WHERE id = ?", (email_id,)).rowcount == 0:
        raise _not_found(email_id)


def count_emails(conn: sqlite3.Connection, account_id: Optional[str] = None) -> int:
    if account_id is None:
        return conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM emails WHERE account_id = ?", (account_id,)).fetchone()[0]


def category_stats(conn: sqlite3.Connection, account_id: Optional[str] = None) -> CategoryStats:
    where, params = ("", ()) if account_id is None else (" WHERE e.account_id = ?", (account_id,))
    rows = conn.execute(
        """SELECT a.category AS category, COUNT(*) AS total,
                  SUM(CASE WHEN e.is_read = 0 THEN 1 ELSE 0 END) AS unread,
                  SUM(CASE WHEN a.urgency = 'high' THEN 1 ELSE 0 END) AS high
           FROM emails e LEFT JOIN email_ai a ON a.email_id = e.id"""
        + where
        + " GROUP BY a.category",
        params,
    ).fetchall()
    by_category = {r["category"]: r for r in rows}
    items = []
    for category in Category:
        row = by_category.get(category.value)
        items.append(
            CategoryStat(
                category=category,
                total=row["total"] if row else 0,
                unread=row["unread"] if row else 0,
                high_urgency=row["high"] if row else 0,
            )
        )
    unclassified = by_category.get(None)
    return CategoryStats(
        items=items,
        total=sum(r["total"] for r in rows),
        unread=sum(r["unread"] for r in rows),
        unclassified=unclassified["total"] if unclassified else 0,
    )
