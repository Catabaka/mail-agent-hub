"""审批动作的创建、批准执行与拒绝（SPEC §9）。状态机本身在 ``backend.db.approvals``。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional, TypeVar

from backend.agent import builtin_tools
from backend.agent.mcp_manager import BUILTIN_SERVER, ToolOutcome, get_manager
from backend.db import active_workspace, approvals, connect, emails, stored_workspace, use_workspace
from backend.schemas import (
    ApiError,
    Approval,
    ApprovalCreate,
    ApprovalOrigin,
    ApprovalStatus,
    ErrorCode,
    Workspace,
)

logger = logging.getLogger(__name__)

SHUTDOWN_GRACE = 30.0

T = TypeVar("T")

# 正在执行中的批准任务：客户端断开不能打断它们，关停时要等它们收尾
_inflight: set[asyncio.Task] = set()


def _finished(task: asyncio.Task) -> None:
    _inflight.discard(task)
    if not task.cancelled():
        task.exception()  # 调用方已断开时没人取结果，这里取走以免产生“未取回的异常”警告


async def _db(operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    def work() -> T:
        with connect() as conn:
            return operation(conn, *args, **kwargs)

    return await asyncio.to_thread(work)  # to_thread 会带上固定的工作区


async def create_manual(payload: ApprovalCreate) -> Approval:
    """用户在界面上发起的动作：同样只创建 pending，等批准。"""
    with use_workspace(active_workspace()):
        await get_manager().require_tool(payload.server, payload.tool)
        if payload.email_id:
            await _db(emails.get_email_row, payload.email_id)
        return await _db(
            approvals.create_approval,
            origin=ApprovalOrigin.MANUAL,
            server=payload.server,
            tool=payload.tool,
            arguments=payload.arguments,
            reason=payload.reason,
            email_id=payload.email_id,
        )


async def _perform(workspace: Workspace, record: Approval) -> ToolOutcome:
    # MCP Server 按 workspace.json 决定读写哪个库，切换过就不能再执行
    if stored_workspace() != workspace:
        return ToolOutcome(False, error="工作区已切换，未执行")
    if record.server == BUILTIN_SERVER:
        if record.origin != ApprovalOrigin.AGENT:  # 只认经过 builtin_tools.prepare 校验的审批
            return ToolOutcome(False, error="内置草稿/发信工具只接受内置 Agent 生成的审批")
        return await asyncio.to_thread(builtin_tools.execute, record.tool, record.arguments)
    return await get_manager().call_tool(record.server, record.tool, record.arguments)


async def _execute(workspace: Workspace, approval_id: str, note: Optional[str]) -> Approval:
    record = await _db(approvals.approve, approval_id, note)  # 原子转换，并发时只有一个成功
    try:
        outcome = await _perform(workspace, record)
    except ApiError as exc:
        outcome = ToolOutcome(False, error=exc.message)
    except Exception as exc:
        logger.exception("执行审批动作出错: %s", approval_id)
        outcome = ToolOutcome(False, error=f"执行出错: {type(exc).__name__}")
    if outcome.ok and outcome.result:
        return await _db(approvals.mark_executed, approval_id, outcome.result)
    return await _db(approvals.mark_failed, approval_id, outcome.error or "执行失败")


async def approve(approval_id: str, note: Optional[str] = None) -> Approval:
    """批准并同步执行，返回终态。目标 Server 不可用时抛错且记录保持 pending。"""
    workspace = active_workspace()
    with use_workspace(workspace):
        record = await _db(approvals.get_approval, approval_id)
        if record.status != ApprovalStatus.PENDING:
            raise ApiError(
                ErrorCode.APPROVAL_INVALID_STATE,
                f"审批当前状态为 {record.status.value}，不能批准",
                {"approval_id": approval_id, "status": record.status.value},
            )
        if record.server != BUILTIN_SERVER:
            await get_manager().ensure_available(record.server)
        task = asyncio.create_task(_execute(workspace, approval_id, note))
    _inflight.add(task)
    task.add_done_callback(_finished)
    return await asyncio.shield(task)


async def reject(approval_id: str, note: Optional[str] = None) -> Approval:
    with use_workspace(active_workspace()):
        return await _db(approvals.reject, approval_id, note)


async def wait_idle(timeout: float = SHUTDOWN_GRACE) -> None:
    loop = asyncio.get_running_loop()
    pending = {task for task in _inflight if task.get_loop() is loop}
    if pending:
        await asyncio.wait(pending, timeout=timeout)
