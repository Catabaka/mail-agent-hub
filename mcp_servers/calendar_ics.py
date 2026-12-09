"""calendar_ics：根据 DDL 生成 RFC 5545 .ics 日程文件（stdio）。"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Annotated, Any, Optional

from mcp.server.fastmcp import FastMCP
from pydantic import AwareDatetime, Field, TypeAdapter, ValidationError

from backend.schemas import ActionUrl
from mcp_servers import _common as common
from mcp_servers._filesystem import atomic_write

PRODID = "-//MailAgent Hub//calendar_ics 1.0//ZH"
_AWARE = TypeAdapter(AwareDatetime)
_URL = TypeAdapter(ActionUrl)

mcp = FastMCP("calendar_ics", log_level="WARNING")

def _parse_time(value: str, name: str) -> dt.datetime:
    try:
        return _AWARE.validate_python(value).replace(microsecond=0)
    except ValidationError:
        raise ValueError(f"{name} 必须是带时区的 ISO 8601 时间，例如 2026-12-10T18:00:00+08:00: {value!r}") from None

def _utc(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

def _escape(text: str) -> str:
    """TEXT 值转义（RFC 5545 §3.3.11），并去掉其余控制字符。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

def _unescape(text: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)

def _fold(line: str) -> str:
    """每行不超过 75 个八位组，且不拆开 UTF-8 字符（RFC 5545 §3.1）。"""
    chunks, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8", "replace"))
        limit = 75 if not chunks else 74  # 续行开头的空格占 1
        if size + width > limit:
            chunks.append(current)
            current, size = "", 0
        current += char
        size += width
    chunks.append(current)
    return "\r\n ".join(chunks)

def _alarm(title: str, minutes: int) -> list[str]:
    return [
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_escape(title)}",
        f"TRIGGER:-PT{minutes}M",
        "END:VALARM",
    ]

@mcp.tool()
def create_event(
    title: str,
    start: str,
    end: Optional[str] = None,
    description: str = "",
    email_id: Annotated[Optional[str], Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")] = None,
    reminder_minutes: Annotated[int, Field(ge=0, le=40320)] = 60,
    location: Optional[str] = None,
    url: Optional[str] = None,
) -> dict[str, Any]:
    """根据标题和 DDL/开始时间生成 .ics 日程文件，返回文件路径。

    start 与 end 为带时区的 ISO 8601；end 缺省为 start 后 1 小时；reminder_minutes 为 0 时不设提醒。
    """
    title = re.sub(r"\s+", " ", title).strip()
    if not title:
        raise ValueError("title 不能为空")
    begins = _parse_time(start, "start")
    ends = _parse_time(end, "end") if end else begins + dt.timedelta(hours=1)
    if ends <= begins:
        raise ValueError("end 必须晚于 start")
    if url:
        try:
            _URL.validate_python(url)
        except ValidationError:
            raise ValueError("url 只允许 http、https 或 mailto 链接") from None

    seed = "\x00".join((email_id or "", title, _utc(begins)))
    digest = hashlib.sha256(seed.encode("utf-8", "replace")).hexdigest()[:32]
    uid = f"{digest}@mailagent.local"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{_utc(dt.datetime.now(dt.timezone.utc))}",
        f"DTSTART:{_utc(begins)}",
        f"DTEND:{_utc(ends)}",
        f"SUMMARY:{_escape(title)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    if location:
        lines.append(f"LOCATION:{_escape(location)}")
    if url:
        lines.append(f"URL:{url}")  # URI 值类型不做 TEXT 转义；ActionUrl 已排除空白字符
    if email_id:
        lines.append(f"X-MAILAGENT-EMAIL-ID:{email_id}")
    if reminder_minutes:
        lines += _alarm(title, reminder_minutes)
    lines += ["END:VEVENT", "END:VCALENDAR"]

    workspace = common.workspace_dir()
    directory = common.ensure_inside(workspace, workspace / "calendar")
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{begins.astimezone():%Y%m%d}_{common.safe_filename(title.replace('.', '_'), 'event', 40)}_{digest[:8]}.ics"
    target = directory / name
    atomic_write(target, "".join(_fold(line) + "\r\n" for line in lines).encode("utf-8", "replace"))
    return {
        "uid": uid,
        "path": str(target),
        "title": title,
        "start": begins.isoformat(),
        "end": ends.isoformat(),
    }

def _read_event(path: Path) -> Optional[dict[str, Any]]:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        return None
    properties: dict[str, str] = {}
    depth: list[str] = []
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        name, _, value = line.partition(":")
        if name == "BEGIN":
            depth.append(value)
        elif name == "END" and depth:
            depth.pop()
        elif depth and depth[-1] == "VEVENT":
            properties.setdefault(name.split(";")[0], value)
    try:
        begins = dt.datetime.strptime(properties["DTSTART"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        ends = dt.datetime.strptime(properties["DTEND"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        return {
            "uid": properties["UID"],
            "title": _unescape(properties["SUMMARY"]),
            "start": begins.astimezone().isoformat(),
            "end": ends.astimezone().isoformat(),
            "path": str(path),
            "email_id": properties.get("X-MAILAGENT-EMAIL-ID"),
        }
    except (KeyError, ValueError):
        return None

@mcp.tool()
def list_events(date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None) -> dict[str, Any]:
    """列出本地日程，可按开始日期范围（YYYY-MM-DD，本机时区，含两端）过滤。"""
    workspace = common.workspace_dir()
    directory = common.ensure_inside(workspace, workspace / "calendar")
    events = []
    for path in directory.glob("*.ics"):
        if common.is_link(path):
            continue
        event = _read_event(path)
        if event is None:
            continue
        day = dt.datetime.fromisoformat(event["start"]).date()
        if (date_from and day < date_from) or (date_to and day > date_to):
            continue
        events.append(event)
    events.sort(key=lambda e: (dt.datetime.fromisoformat(e["start"]), e["uid"]))
    return {"events": events}

if __name__ == "__main__":
    mcp.run("stdio")
