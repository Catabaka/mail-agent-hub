"""ID、时间与 JSON 的统一编码方式。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from mcp_servers._queries import like_pattern as like_pattern

def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"

def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)

def to_db_time(value: datetime) -> str:
    """DB 内时间一律为 UTC ISO 8601，保证字符串顺序即时间顺序。"""
    if value.utcoffset() is None:
        raise ValueError("时间必须带时区")
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()

def from_db_time(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None

def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
