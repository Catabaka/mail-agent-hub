"""分类与规则匹配所需的邮件视图（从数据库读出后与连接无关）。"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, field
from typing import Optional

from backend.db import emails
from backend.db.util import from_db_time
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
    return from_rows(emails.get_email_row(conn, email_id), emails.list_attachment_rows(conn, email_id))

def from_rows(row: sqlite3.Row, attachments: list[sqlite3.Row]) -> MailView:
    return MailView(
        id=row["id"], account_id=row["account_id"], subject=row["subject"],
        sender=EmailAddress(name=row["sender_name"], address=row["sender_address"]),
        date=from_db_time(row["date"]), body_text=row["body_text"], body_html=row["body_html"],
        to=tuple(emails.decode_addresses(row["to_json"])), cc=tuple(emails.decode_addresses(row["cc_json"])),
        attachment_names=tuple(a["filename"] for a in attachments),
        attachment_text="\n".join(a["extracted_text"] for a in attachments if a["extracted_text"]),
        fixture_ai_json=row["fixture_ai_json"],
    )
