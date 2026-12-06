"""MCP 审批动作与状态机（SPEC §9）。

状态转换用带源状态条件的 UPDATE 实现，并发时只有一个调用成功；
schema.sql 中的触发器作为兜底。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from backend.db.util import dumps, from_db_time, new_id, to_db_time, utcnow
from backend.schemas import (
    APPROVAL_TRANSITIONS,
    ApiError,
    Approval,
    ApprovalList,
    ApprovalListQuery,
    ApprovalOrigin,
    ApprovalStatus,
    ErrorCode,
    ToolResultPayload,
)


def _to_model(row: sqlite3.Row) -> Approval:
    return Approval(
        id=row["id"],
        status=row["status"],
        origin=row["origin"],
        server=row["server"],
        tool=row["tool"],
        arguments=json.loads(row["arguments_json"]),
        reason=row["reason"],
        session_id=row["session_id"],
        email_id=row["email_id"],
        rule_id=row["rule_id"],
        result=ToolResultPayload.model_validate_json(row["result_json"]) if row["result_json"] else None,
        error=row["error"],
        note=row["note"],
        created_at=from_db_time(row["created_at"]),
        decided_at=from_db_time(row["decided_at"]),
        executed_at=from_db_time(row["executed_at"]),
    )


def _not_found(approval_id: str) -> ApiError:
    return ApiError(ErrorCode.APPROVAL_NOT_FOUND, "审批不存在", {"approval_id": approval_id})


def create_approval(
    conn: sqlite3.Connection,
    *,
    origin: ApprovalOrigin,
    server: str,
    tool: str,
    arguments: dict[str, Any],
    reason: str = "",
    session_id: Optional[str] = None,
    email_id: Optional[str] = None,
    rule_id: Optional[str] = None,
    dedupe_key: Optional[str] = None,
    approval_id: Optional[str] = None,
) -> Optional[Approval]:
    """新建 pending 审批；dedupe_key 已存在时返回 None。"""
    approval_id = approval_id or new_id("apr")
    cursor = conn.execute(
        """INSERT INTO approvals (id, status, origin, server, tool, arguments_json, reason,
                                  session_id, email_id, rule_id, created_at, dedupe_key)
           VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (dedupe_key) DO NOTHING""",
        (approval_id, origin.value, server, tool, dumps(arguments), reason, session_id, email_id,
         rule_id, to_db_time(utcnow()), dedupe_key),
    )
    return get_approval(conn, approval_id) if cursor.rowcount else None


def get_approval(conn: sqlite3.Connection, approval_id: str) -> Approval:
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        raise _not_found(approval_id)
    return _to_model(row)


def list_approvals(conn: sqlite3.Connection, query: Optional[ApprovalListQuery] = None) -> ApprovalList:
    query = query or ApprovalListQuery()
    clauses, params = [], []
    for column, value in (
        ("status", query.status.value if query.status else None),
        ("session_id", query.session_id),
        ("email_id", query.email_id),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = conn.execute("SELECT COUNT(*) FROM approvals" + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM approvals" + where + " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
        [*params, query.page_size, (query.page - 1) * query.page_size],
    ).fetchall()
    return ApprovalList(
        items=[_to_model(r) for r in rows],
        total=total,
        page=query.page,
        page_size=query.page_size,
        pending_count=count_approvals(conn, ApprovalStatus.PENDING),
    )


def count_approvals(conn: sqlite3.Connection, status: Optional[ApprovalStatus] = None) -> int:
    if status is None:
        return conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM approvals WHERE status = ?", (status.value,)).fetchone()[0]


def transition(
    conn: sqlite3.Connection,
    approval_id: str,
    source: ApprovalStatus,
    target: ApprovalStatus,
    *,
    note: Optional[str] = None,
    result: Optional[ToolResultPayload] = None,
    error: Optional[str] = None,
) -> Approval:
    if target not in APPROVAL_TRANSITIONS[source]:
        raise ApiError(
            ErrorCode.APPROVAL_INVALID_STATE,
            f"不允许的状态转换 {source.value} -> {target.value}",
            {"approval_id": approval_id},
        )
    decided = source == ApprovalStatus.PENDING
    now = to_db_time(utcnow())
    cursor = conn.execute(
        """UPDATE approvals SET status = ?, note = COALESCE(?, note),
               result_json = COALESCE(?, result_json), error = COALESCE(?, error),
               decided_at = COALESCE(?, decided_at), executed_at = COALESCE(?, executed_at)
           WHERE id = ? AND status = ?""",
        (target.value, note, result.model_dump_json() if result else None, error,
         now if decided else None, None if decided else now, approval_id, source.value),
    )
    if cursor.rowcount == 0:
        current = get_approval(conn, approval_id).status  # 不存在时抛 APPROVAL_NOT_FOUND
        raise ApiError(
            ErrorCode.APPROVAL_INVALID_STATE,
            f"审批当前状态为 {current.value}，不能变更为 {target.value}",
            {"approval_id": approval_id, "status": current.value},
        )
    return get_approval(conn, approval_id)


def approve(conn: sqlite3.Connection, approval_id: str, note: Optional[str] = None) -> Approval:
    return transition(conn, approval_id, ApprovalStatus.PENDING, ApprovalStatus.APPROVED, note=note)


def reject(conn: sqlite3.Connection, approval_id: str, note: Optional[str] = None) -> Approval:
    return transition(conn, approval_id, ApprovalStatus.PENDING, ApprovalStatus.REJECTED, note=note)


def mark_executed(conn: sqlite3.Connection, approval_id: str, result: ToolResultPayload) -> Approval:
    return transition(conn, approval_id, ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED, result=result)


def mark_failed(conn: sqlite3.Connection, approval_id: str, error: str) -> Approval:
    return transition(conn, approval_id, ApprovalStatus.APPROVED, ApprovalStatus.FAILED, error=error)


def fail_interrupted(conn: sqlite3.Connection) -> int:
    """启动恢复：遗留的 approved 一律置 failed，绝不自动重放。"""
    return conn.execute(
        "UPDATE approvals SET status = 'failed', error = 'interrupted', executed_at = ? WHERE status = 'approved'",
        (to_db_time(utcnow()),),
    ).rowcount
