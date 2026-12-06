"""新邮件入库后的回调（SPEC §11.1）。分类流水线在集成阶段接入。"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from backend.db import use_workspace
from backend.schemas import ClassifyResponse, Workspace

logger = logging.getLogger(__name__)

PostIngestHook = Callable[[list[str]], ClassifyResponse]

_hook: Optional[PostIngestHook] = None


def set_post_ingest_hook(hook: Optional[PostIngestHook]) -> None:
    global _hook
    _hook = hook


def run_post_ingest_hook(email_ids: list[str], workspace: Workspace) -> Optional[ClassifyResponse]:
    """未接入或回调失败时返回 None；邮件保持 pending，可稍后重新分类。"""
    if _hook is None:
        return None
    if not email_ids:
        return ClassifyResponse(processed=0, succeeded=0, failed=0, skipped=0, approvals_created=0, failures=[])
    with use_workspace(workspace):
        try:
            return _hook(list(email_ids))
        except Exception:
            logger.exception("post-ingest hook 失败")
            return None
