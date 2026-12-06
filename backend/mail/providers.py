"""邮箱服务商预设。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from backend.schemas import AccountProvider

IMAP_PORT = 993
SMTP_PORT = 465

IMAP_HOSTS = {AccountProvider.QQ: "imap.qq.com", AccountProvider.NETEASE_163: "imap.163.com"}
SMTP_HOSTS = {AccountProvider.QQ: "smtp.qq.com", AccountProvider.NETEASE_163: "smtp.163.com"}

# 网易系在 SELECT 之前要求客户端发送 IMAP ID，否则报 "Unsafe Login"
_NETEASE_SUFFIXES = ("163.com", "126.com", "yeah.net")


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int = SMTP_PORT


def resolve_imap(provider: AccountProvider, host: Optional[str], port: Optional[int]) -> tuple[Optional[str], int]:
    return host or IMAP_HOSTS.get(provider), port or IMAP_PORT


def resolve_smtp(provider: AccountProvider, imap_host: Optional[str]) -> SmtpSettings:
    """qq / 163 用固定预设；其他账号由 IMAP 主机推导（SPEC §13）。"""
    if provider in SMTP_HOSTS:
        return SmtpSettings(SMTP_HOSTS[provider])
    if not imap_host:
        raise ValueError("账号没有 IMAP 主机，无法推导 SMTP 服务器")
    host = "smtp." + imap_host[len("imap."):] if imap_host.lower().startswith("imap.") else imap_host
    return SmtpSettings(host)


def needs_imap_id(provider: AccountProvider, host: str) -> bool:
    return provider == AccountProvider.NETEASE_163 or host.lower().endswith(_NETEASE_SUFFIXES)
