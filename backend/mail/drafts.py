"""本地回复草稿：标准 .eml 文件，可直接用其他邮件客户端打开（SPEC §13）。"""

from __future__ import annotations

import email
import os
import re
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, getaddresses, make_msgid, parsedate_to_datetime
from pathlib import Path
from typing import Optional, Sequence

from backend.db import accounts, connect, emails, paths
from backend.db.util import new_id, utcnow
from backend.mail.parser import SYNTHETIC_ID_DOMAIN
from mcp_servers._filesystem import atomic_write, is_link

_DRAFT_ID = re.compile(r"^drf_[0-9a-f]{32}$")
_ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+$")
_INTERNAL_HEADERS = ("X-Unsent", "X-MailAgent-Account-ID", "X-MailAgent-Email-ID")

class DraftError(Exception):
    """草稿不存在或内容不合法。"""

class DraftNotFound(DraftError):
    """指定的草稿不存在。"""

@dataclass
class Draft:
    id: str
    path: Path
    account_id: str
    email_id: str
    to: list[str]
    cc: list[str]
    subject: str
    body: str
    created_at: Optional[datetime]
    sent: bool

def _one_line(value: str) -> str:
    return re.sub(r"[\r\n\x00]+", " ", value).strip()

def _check_addresses(values: Sequence[str]) -> list[str]:
    cleaned = [v.strip() for v in values]
    for value in cleaned:
        if not _ADDRESS.match(value):
            raise DraftError(f"收件人地址不合法: {value!r}")
    return cleaned

def reply_subject(subject: str) -> str:
    subject = _one_line(subject)
    return subject if re.match(r"(?i)^(re|回复|答复)\s*[:：]", subject) else f"Re: {subject}"

def save_reply_draft(
    email_id: str,
    body: str,
    *,
    subject: Optional[str] = None,
    to: Optional[Sequence[str]] = None,
    cc: Sequence[str] = (),
) -> Draft:
    """基于一封已入库邮件生成回复草稿；默认回给原发件人。"""
    if not body.strip():
        raise DraftError("回复正文不能为空")
    with connect() as conn:
        original = emails.get_email_detail(conn, email_id)
        account = accounts.get_account(conn, original.account_id)
    recipients = _check_addresses(to if to is not None else [original.sender.address])
    if not recipients:
        raise DraftError("至少需要一个收件人")
    copies = _check_addresses(cc)

    message = EmailMessage()
    message["From"] = formataddr((_one_line(account.display_name), account.email))
    message["To"] = ", ".join(recipients)
    if copies:
        message["Cc"] = ", ".join(copies)
    message["Subject"] = _one_line(subject) if subject else reply_subject(original.subject)
    message["Date"] = format_datetime(utcnow())
    message["Message-ID"] = make_msgid(domain=account.email.rpartition("@")[2])
    original_id = _one_line(original.message_id)
    if SYNTHETIC_ID_DOMAIN not in original_id and original_id.isascii():
        message["In-Reply-To"] = original_id
        message["References"] = original_id
    message["X-Unsent"] = "1"
    message["X-MailAgent-Account-ID"] = account.id
    message["X-MailAgent-Email-ID"] = email_id
    message.set_content(body)

    draft_id = new_id("drf")
    directory = paths.resolve_in_workspace("drafts")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{draft_id}.eml"
    atomic_write(target, message.as_bytes(policy=policy.SMTP))
    return _load(target, sent=False)

def read_message(path: Path) -> EmailMessage:
    return email.message_from_bytes(path.read_bytes(), policy=policy.default)

def _load(path: Path, sent: bool) -> Draft:
    message = read_message(path)

    def addresses(name: str) -> list[str]:
        return [a for _, a in getaddresses([str(v) for v in message.get_all(name, [])]) if a]

    try:
        created = parsedate_to_datetime(str(message["Date"]))
    except (TypeError, ValueError):
        created = None
    return Draft(
        id=path.stem,
        path=path,
        account_id=str(message["X-MailAgent-Account-ID"] or ""),
        email_id=str(message["X-MailAgent-Email-ID"] or ""),
        to=addresses("To"),
        cc=addresses("Cc"),
        subject=str(message["Subject"] or ""),
        body=message.get_content().replace("\r\n", "\n"),
        created_at=created,
        sent=sent,
    )

def _locate(draft_id: str) -> tuple[Path, bool]:
    if _DRAFT_ID.fullmatch(draft_id):
        for relative, sent in (("drafts", False), ("drafts/sent", True)):
            candidate = paths.resolve_in_workspace(relative) / f"{draft_id}.eml"
            if not is_link(candidate) and candidate.is_file():
                return candidate, sent
    raise DraftNotFound("草稿不存在")

def load_draft(draft_id: str) -> Draft:
    path, sent = _locate(draft_id)
    return _load(path, sent)

def list_drafts(*, sent: bool = False) -> list[Draft]:
    directory = paths.resolve_in_workspace("drafts/sent" if sent else "drafts")
    if not directory.is_dir():
        return []
    found = [_load(p, sent) for p in directory.glob("drf_*.eml") if not is_link(p)]
    return sorted(found, key=lambda d: (d.created_at.timestamp() if d.created_at else 0, d.id), reverse=True)

def delete_draft(draft_id: str) -> None:
    _locate(draft_id)[0].unlink()

def mark_sent(draft: Draft) -> Draft:
    directory = paths.resolve_in_workspace("drafts/sent")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / draft.path.name
    os.replace(draft.path, target)
    return _load(target, sent=True)

def outgoing_message(draft: Draft) -> EmailMessage:
    message = read_message(draft.path)
    for header in _INTERNAL_HEADERS:
        del message[header]
    return message
