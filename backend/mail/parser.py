"""MIME 解析，.eml 与 IMAP 共用。重点是中文邮件里常见的不规范编码。"""

from __future__ import annotations

import email
import hashlib
import mimetypes
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parsedate_to_datetime
from typing import Optional

from backend.mail.html_text import html_to_text, normalize_text
from backend.schemas import EmailAddress

SYNTHETIC_ID_DOMAIN = "synthetic.mailagent"

_CHARSET_ALIASES = {
    "gb2312": "gb18030", "gbk": "gb18030", "x-gbk": "gb18030", "cp936": "gb18030",
    "gb_2312-80": "gb18030", "ks_c_5601-1987": "cp949", "big5": "cp950",
    "unknown-8bit": "", "x-unknown": "", "default": "",
}
_MIME_TYPE = re.compile(r"^[\w.+-]+/[\w.+-]+$")
_SURROGATE = re.compile(r"[\udc80-\udcff]")

@dataclass
class ParsedAttachment:
    filename: str
    content_type: str
    payload: bytes

@dataclass
class ParsedEmail:
    message_id: str
    subject: str
    sender: EmailAddress
    to: list[EmailAddress]
    cc: list[EmailAddress]
    date: Optional[datetime]
    body_text: str
    body_html: Optional[str]
    attachments: list[ParsedAttachment] = field(default_factory=list)

def decode_bytes(data: bytes, charset: Optional[str] = None) -> str:
    """按声明编码解码；声明缺失或错误时依次尝试 UTF-8、GB18030。"""
    declared = (charset or "").strip().strip("\"'").lower()
    declared = _CHARSET_ALIASES.get(declared, declared)
    candidates = [c for c in (declared, "utf-8", "gb18030") if c]
    for candidate in candidates:
        try:
            return data.decode(candidate)
        except (LookupError, UnicodeError):
            continue
    try:
        return data.decode(candidates[0], errors="replace")
    except (LookupError, UnicodeError):
        return data.decode("utf-8", errors="replace")

def _repair_8bit(value: str) -> str:
    """未做 RFC 2047 编码的原始 8 位头部（解析后表现为代理项）。"""
    if not _SURROGATE.search(value):
        return value
    return decode_bytes(value.encode("utf-8", "surrogateescape"))

def decode_header_value(value: str) -> str:
    value = re.sub(r"\r?\n(?=[ \t])", "", _repair_8bit(value or ""))
    try:
        chunks = decode_header(value)
    except Exception:  # 损坏的编码词：原样返回
        return value.strip()
    out = []
    for chunk, charset in chunks:
        if isinstance(chunk, str):
            out.append(chunk)
        elif charset is None:
            # decode_header 把未编码片段按 raw-unicode-escape 转成了 bytes
            out.append(chunk.decode("raw-unicode-escape", errors="replace"))
        else:
            out.append(decode_bytes(chunk, charset))
    return re.sub(r"[\r\n\x00]+", " ", "".join(out)).strip()

def _raw_headers(message: Message, name: str) -> list[str]:
    wanted = name.lower()
    return [str(v) for k, v in message.raw_items() if k.lower() == wanted]

def _raw_header(message: Message, name: str) -> str:
    wanted = name.lower()
    return next((str(value) for key, value in message.raw_items() if key.lower() == wanted), "")

def _addresses(message: Message, name: str) -> list[EmailAddress]:
    values = [re.sub(r"\r?\n(?=[ \t])", "", _repair_8bit(v)) for v in _raw_headers(message, name)]
    result = []
    for display, address in getaddresses(values):
        display = decode_header_value(display)
        address = decode_header_value(address)
        if display or address:
            result.append(EmailAddress(name=display, address=address))
    return result

def message_id_of(message: Message) -> str:
    """Message-ID；缺失时用若干稳定头部的哈希合成，保证重复同步可去重。"""
    value = decode_header_value(_raw_header(message, "Message-ID"))
    if value:
        return value[:500]
    seed = "\n".join(
        decode_header_value(_raw_header(message, name)) for name in ("Date", "From", "To", "Subject")
    )
    return f"<{hashlib.sha256(seed.encode('utf-8', 'replace')).hexdigest()[:32]}@{SYNTHETIC_ID_DOMAIN}>"

def _date_of(message: Message) -> Optional[datetime]:
    try:
        parsed = parsedate_to_datetime(_raw_header(message, "Date"))
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def _filename_of(part: Message) -> str:
    raw = [_raw_header(part, header) for header in ("Content-Disposition", "Content-Type")]
    if any(_SURROGATE.search(value) for value in raw):
        # 原始 8 位文件名：标准库会把它解成替换字符，这里自行提取
        for value in raw:
            match = re.search(r'(?:file)?name="?([^";\r\n]+)', _repair_8bit(value), re.I)
            if match:
                return decode_header_value(match.group(1))
        return ""
    try:
        name = part.get_filename()
    except (TypeError, ValueError, LookupError):
        name = None
    return decode_header_value(str(name)) if name else ""

def _content_type_of(part: Message) -> str:
    value = part.get_content_type()
    return value if _MIME_TYPE.match(value) else "application/octet-stream"

class _Collector:
    def __init__(self) -> None:
        self.text: list[str] = []
        self.html: list[str] = []
        self.attachments: list[ParsedAttachment] = []

    def visit(self, part: Message) -> None:
        content_type = _content_type_of(part)
        if content_type == "message/rfc822" and part.is_multipart():
            inner = part.get_payload(0)
            name = _filename_of(part) or (decode_header_value(_raw_header(inner, "Subject")) or "forwarded") + ".eml"
            self.attachments.append(ParsedAttachment(name, content_type, inner.as_bytes()))
            return
        if part.is_multipart():
            for child in part.get_payload():
                self.visit(child)
            return
        disposition = part.get_content_disposition()
        filename = _filename_of(part)
        embedded_image = disposition == "inline" and part.get("Content-ID") and content_type.startswith("image/")
        if embedded_image:
            return
        payload = part.get_payload(decode=True)
        if payload is None:
            return
        if disposition == "attachment" or filename:
            if not filename:
                filename = f"attachment_{len(self.attachments) + 1}{mimetypes.guess_extension(content_type) or '.bin'}"
            self.attachments.append(ParsedAttachment(filename, content_type, payload))
        elif content_type == "text/plain":
            self.text.append(decode_bytes(payload, part.get_content_charset()))
        elif content_type == "text/html":
            self.html.append(decode_bytes(payload, part.get_content_charset()))

def parse_message(message: Message) -> ParsedEmail:
    collector = _Collector()
    collector.visit(message)
    body_html = "\n".join(collector.html) or None
    body_text = normalize_text("\n".join(collector.text))
    if not body_text and body_html:
        body_text = html_to_text(body_html)
    senders = _addresses(message, "From")
    return ParsedEmail(
        message_id=message_id_of(message),
        subject=decode_header_value(_raw_header(message, "Subject")),
        sender=senders[0] if senders else EmailAddress(name="", address=""),
        to=_addresses(message, "To"),
        cc=_addresses(message, "Cc"),
        date=_date_of(message),
        body_text=body_text,
        body_html=body_html,
        attachments=collector.attachments,
    )

def parse_bytes(raw: bytes) -> ParsedEmail:
    return parse_message(email.message_from_bytes(raw))
