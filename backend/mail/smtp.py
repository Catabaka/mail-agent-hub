"""SMTP 回复发送（SPEC §13）。

只在两种情况下调用：用户在界面上显式发送，或用户批准了内置 Agent 的 send_reply 审批
（backend/agent/builtin_tools.py）。MCP Server 不得导入本模块。
"""

from __future__ import annotations

import smtplib
import ssl
import threading
from email.message import EmailMessage
from typing import Optional, Sequence

from backend.db import accounts, active_workspace, connect, dpapi
from backend.mail import drafts
from backend.mail.providers import SMTP_PORT, SmtpSettings, resolve_smtp
from backend.schemas import AccountProvider, Workspace

TIMEOUT_SECONDS = 30
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class MailSendError(Exception):
    """发送失败。消息可直接展示给用户，不包含凭证。"""


class SendNotAllowed(MailSendError):
    """演示工作区不能发信。"""


class DraftAlreadySent(MailSendError):
    """草稿已发送或正在发送。"""


# 同一草稿的并发发送请求只放行一个
_sending: set[str] = set()
_sending_lock = threading.Lock()


def is_loopback(host: str) -> bool:
    return host.lower() in _LOOPBACK


def _deliver(message: EmailMessage, settings: SmtpSettings, username: str, password: str) -> None:
    context = ssl.create_default_context()
    if settings.port == SMTP_PORT:
        client: smtplib.SMTP = smtplib.SMTP_SSL(settings.host, settings.port, timeout=TIMEOUT_SECONDS, context=context)
    else:
        client = smtplib.SMTP(settings.host, settings.port, timeout=TIMEOUT_SECONDS)
    with client:
        client.ehlo()
        if settings.port != SMTP_PORT:
            if client.has_extn("starttls"):
                client.starttls(context=context)
                client.ehlo()
            elif not is_loopback(settings.host):
                raise MailSendError("服务器不支持 STARTTLS，拒绝以明文发送授权码")
        client.login(username, password)
        client.send_message(message)


def send_draft(draft_id: str, smtp: Optional[SmtpSettings] = None) -> drafts.Draft:
    """发送草稿，成功后移入 drafts\\sent。"""
    if active_workspace() == Workspace.DEMO:
        raise SendNotAllowed("演示模式只能保存草稿，不能发送")
    with _sending_lock:
        if draft_id in _sending:
            raise DraftAlreadySent("该草稿正在发送")
        _sending.add(draft_id)
    try:
        return _send(draft_id, smtp)
    finally:
        with _sending_lock:
            _sending.discard(draft_id)


def _send(draft_id: str, smtp: Optional[SmtpSettings]) -> drafts.Draft:
    draft = drafts.load_draft(draft_id)
    if draft.sent:
        raise DraftAlreadySent("该草稿已经发送过")
    with connect() as conn:
        row = dict(accounts.get_account_row(conn, draft.account_id))
    if row["is_demo"] or not row["secret_blob"]:
        raise MailSendError("该账号没有可用的发信凭证")
    settings = smtp or resolve_smtp(AccountProvider(row["provider"]), row["imap_host"])
    try:
        _deliver(drafts.outgoing_message(draft), settings, row["username"], dpapi.unprotect(row["secret_blob"]))
    except smtplib.SMTPAuthenticationError:
        raise MailSendError("SMTP 认证失败，请检查授权码") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise MailSendError(f"发送失败: {type(exc).__name__}（{settings.host}:{settings.port}）") from None
    return drafts.mark_sent(draft)


def send_reply(
    email_id: str,
    body: str,
    *,
    subject: Optional[str] = None,
    to: Optional[Sequence[str]] = None,
    cc: Sequence[str] = (),
    smtp: Optional[SmtpSettings] = None,
) -> drafts.Draft:
    """先落本地草稿再发送；发送失败时草稿保留。"""
    draft = drafts.save_reply_draft(email_id, body, subject=subject, to=to, cc=cc)
    return send_draft(draft.id, smtp)
