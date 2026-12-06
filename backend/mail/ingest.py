"""把解析后的邮件写入数据库并将附件落盘。"""

from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime
from typing import Optional

from backend.db import emails, paths
from backend.db.util import new_id
from backend.mail.filenames import safe_filename, unique_name
from backend.mail.parser import ParsedEmail
from backend.mail.pdf import extract_text


def make_snippet(text: str, length: int = 120) -> str:
    return re.sub(r"\s+", " ", text).strip()[:length]


def store_email(
    conn: sqlite3.Connection,
    account_id: str,
    parsed: ParsedEmail,
    *,
    date: datetime,
    folder: str = "INBOX",
    imap_uid: Optional[int] = None,
    is_read: bool = False,
    email_id: Optional[str] = None,
    fixture_ai_json: Optional[str] = None,
) -> Optional[str]:
    """返回新邮件 ID；按 Message-ID 判定已存在时返回 None。"""
    if emails.message_id_exists(conn, account_id, parsed.message_id):
        return None
    email_id = email_id or new_id("eml")
    directory = paths.attachments_dir() / account_id / email_id
    try:
        records = []
        for index, attachment in enumerate(parsed.attachments, start=1):
            directory.mkdir(parents=True, exist_ok=True)
            name = unique_name(directory, safe_filename(attachment.filename, default=f"attachment_{index}"))
            target = directory / name
            target.write_bytes(attachment.payload)
            attachment_id = (
                f"att_{email_id[4:]}_{index}" if email_id.startswith("eml_demo_") else new_id("att")
            )
            records.append(
                emails.NewAttachment(
                    id=attachment_id,
                    filename=attachment.filename,
                    content_type=attachment.content_type,
                    size=len(attachment.payload),
                    rel_path=target.relative_to(paths.workspace_dir()).as_posix(),
                    extracted_text=extract_text(attachment.payload, attachment.content_type, name),
                )
            )
        inserted = emails.insert_email(
            conn,
            emails.NewEmail(
                id=email_id,
                account_id=account_id,
                message_id=parsed.message_id,
                folder=folder,
                imap_uid=imap_uid,
                subject=parsed.subject,
                sender=parsed.sender,
                to=parsed.to,
                cc=parsed.cc,
                date=date,
                snippet=make_snippet(parsed.body_text),
                body_text=parsed.body_text,
                body_html=parsed.body_html,
                is_read=is_read,
                fixture_ai_json=fixture_ai_json,
            ),
            records,
        )
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    if not inserted:
        shutil.rmtree(directory, ignore_errors=True)
        return None
    return email_id
