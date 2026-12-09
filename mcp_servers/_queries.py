"""SQL filters shared by mailbox repositories and standalone MCP tools."""

import json
import sqlite3
from typing import Any

def equality_filters(fields: dict[str, object]) -> tuple[list[str], list[object]]:
    """Field names come from code. Bind all non-null values as parameters."""
    active = {column: value for column, value in fields.items() if value is not None}
    return [f"{column} = ?" for column in active], list(active.values())

def where_clause(clauses: list[str]) -> str:
    return " WHERE " + " AND ".join(clauses) if clauses else ""

def like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"

def substring_filter(columns: tuple[str, ...], text: str) -> tuple[str, list[str]]:
    clause = " OR ".join(f"{column} LIKE ? ESCAPE '\\'" for column in columns)
    return f"({clause})", [like_pattern(text)] * len(columns)

def amount_of(row: sqlite3.Row, prefix: str = "") -> dict[str, Any] | None:
    value = row[prefix + "amount_value"]
    return None if value is None else {"value": value, "currency": row[prefix + "amount_currency"] or "CNY"}

def extraction_fields(row: sqlite3.Row, prefix: str = "") -> dict[str, Any]:
    fields = {key: row[prefix + key] for key in ("category", "summary", "urgency", "ddl")}
    fields.update(action_links=json.loads(row[prefix + "action_links_json"]),
                  amount=amount_of(row, prefix), needs_reply=bool(row[prefix + "needs_reply"]))
    return fields
