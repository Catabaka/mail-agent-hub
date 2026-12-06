"""Agent 模块的启动与关停：数据库恢复、MCP 子进程的拉起和清理。"""

from __future__ import annotations

import logging

from backend.agent import approval_flow
from backend.agent.mcp_manager import ensure_config, get_manager
from backend.db import approvals, connect, db_path, init_db
from backend.schemas import Workspace

logger = logging.getLogger(__name__)


def _recover() -> None:
    init_db()
    for workspace in Workspace:  # 两个工作区的库都要恢复，但不为此新建库
        if db_path(workspace).exists():
            with connect(workspace) as conn:
                interrupted = approvals.fail_interrupted(conn)
            if interrupted:
                logger.warning("%s 工作区有 %d 条审批在上次运行中被打断，已置为 failed", workspace.value, interrupted)


async def startup() -> None:
    _recover()
    ensure_config()
    await get_manager().start()


async def shutdown() -> None:
    await approval_flow.wait_idle()
    await get_manager().stop()
