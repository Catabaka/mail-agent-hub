"""分类与规则匹配所需的邮件视图（从数据库读出后与连接无关）。"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, field
from typing import Optional

from backend.db import emails
from backend.schemas import EmailAddress


@dataclass(frozen=True)
class MailView:
    id: str
    account_id: str
    subject: str
    sender: EmailAddress
    date: dt.datetime
    body_text: str = ""
    body_html: Optional[str] = None
    to: tuple[EmailAddress, ...] = ()
    cc: tuple[EmailAddress, ...] = ()
    attachment_names: tuple[str, ...] = ()
    attachment_text: str = ""
    fixture_ai_json: Optional[str] = field(default=None, repr=False)


def format_address(address: EmailAddress) -> str:
    return f"{address.name} <{address.address}>"


def load(conn: sqlite3.Connection, email_id: str) -> MailView:
    detail = emails.get_email_detail(conn, email_id)  # 不存在时抛 EMAIL_NOT_FOUND
    row = emails.get_email_row(conn, email_id)
    texts = [a["extracted_text"] for a in emails.list_attachment_rows(conn, email_id) if a["extracted_text"]]
    return MailView(
        id=detail.id,
        account_id=detail.account_id,
        subject=detail.subject,
        sender=detail.sender,
        date=detail.date,
        body_text=detail.body_text,
        body_html=detail.body_html,
        to=tuple(detail.to),
        cc=tuple(detail.cc),
        attachment_names=tuple(a.filename for a in detail.attachments),
        attachment_text="\n".join(texts),
        fixture_ai_json=row["fixture_ai_json"],
    )
