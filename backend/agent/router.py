"""Agent 模块的 HTTP 接口（contracts/api.md #2–#3、#19–#40、#46–#48）。

错误以 ApiError 抛出，由应用层（backend/main.py）的异常处理器格式化。
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from backend.agent import approval_flow, llm, orchestrator, pipeline, rule_engine
from backend.agent.mcp_manager import BUILTIN_SERVER, get_manager, read_raw_config
from backend.db import accounts, active_workspace, approvals, chat, connect, emails, rules, use_workspace
from backend.db.connection import run_db
from backend.db.paths import workspace_dir
from mcp_servers._filesystem import ensure_inside, is_link
from backend.schemas import (
    ApiError, Approval, ApprovalCreate, ApprovalDecision, ApprovalList, ApprovalListQuery, ApprovalStatus, ChatRequest,
    ChatSessionDetail, ChatSessionList, ClassifyOneRequest, ClassifyRequest, ClassifyResponse, EmailDetail,
    ErrorCode, LLMModelList, LLMModelsRequest, LLMSettings, LLMSettingsUpdate, LLMTestRequest,
    LLMTestResult, McpConfig, McpServerList, McpServerStatus, McpServerToggle, McpToolList,
    McpToolListQuery, ParsedRule, Rule, RuleCreate, RuleList, RuleParseRequest, RuleParseResponse,
    RuleUpdate,
)

router = APIRouter(prefix="/api")

# LLM 设置

@router.get("/settings/llm", response_model=LLMSettings)
def get_llm_settings():
    return llm.load_config().public()

@router.put("/settings/llm", response_model=LLMSettings)
def put_llm_settings(payload: LLMSettingsUpdate):
    return llm.update_settings(payload)

@router.post("/settings/llm/models", response_model=LLMModelList)
def list_llm_models(payload: Optional[LLMModelsRequest] = None):
    """用界面上正在填写（可能尚未保存）的 base_url / api_key 查询服务商提供的模型。"""
    payload = payload or LLMModelsRequest()
    base_url, api_key = llm.resolve_probe_credentials(payload.base_url, payload.api_key)
    return LLMModelList(items=llm.list_models(base_url, api_key))

@router.post("/settings/llm/test", response_model=LLMTestResult)
def test_llm_tool_calling(payload: Optional[LLMTestRequest] = None):
    """检测模型会不会发起工具调用（Agent 读邮件、用 MCP 都靠它）。用界面上现填的值，不保存。"""
    payload = payload or LLMTestRequest()
    base_url, api_key = llm.resolve_probe_credentials(payload.base_url, payload.api_key)
    model = (payload.model or llm.load_config().model or "").strip()
    if not model:
        raise ApiError(ErrorCode.LLM_NOT_CONFIGURED, "请先填写模型名称")
    return llm.test_tool_calling(base_url, api_key, model)

# 分类

@router.post("/emails/{email_id}/classify", response_model=EmailDetail)
def classify_one(email_id: str, payload: Optional[ClassifyOneRequest] = None):
    with use_workspace(active_workspace()):
        run_db(emails.get_email_row, email_id)
        result = pipeline.classify_emails([email_id], force=bool(payload and payload.force))
        if result.failures:
            raise ApiError(ErrorCode.LLM_REQUEST_FAILED, result.failures[0].error, {"email_id": email_id})
        return run_db(emails.get_email_detail, email_id)

@router.post("/classify", response_model=ClassifyResponse)
def classify_batch(payload: Optional[ClassifyRequest] = None):
    payload = payload or ClassifyRequest()
    with use_workspace(active_workspace()):
        email_ids = payload.email_ids
        if email_ids is None:
            with connect() as conn:
                if payload.account_id:
                    accounts.get_account(conn, payload.account_id)
                email_ids = emails.list_email_ids(conn, payload.account_id)
        return pipeline.classify_emails(email_ids, force=payload.force)

# 规则

def _parameters(schema: dict[str, Any]) -> str:
    required = set(schema.get("required") or [])
    return ", ".join(name if name in required else f"{name}?" for name in schema.get("properties") or {})

def _parse(natural_text: str) -> RuleParseResponse:
    connected = [
        rule_engine.ToolInfo(t.server, t.name, _parameters(t.input_schema), t.description[:200])
        for t in get_manager().tools()
    ]
    return rule_engine.parse_rule(natural_text, llm.load_config(), rule_engine.merge_tools(connected))

def _check_actions(parsed: Optional[ParsedRule]) -> None:
    if parsed and any(action.server == BUILTIN_SERVER for action in parsed.mcp_actions):
        message = "规则不能引用内置的草稿/发信工具"
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            message,
            {"errors": [{"loc": ["body", "parsed", "mcp_actions"], "msg": message, "type": "value_error"}]},
        )

@router.post("/rules/parse", response_model=RuleParseResponse)
def parse_rule(payload: RuleParseRequest):
    return _parse(payload.natural_text)

@router.get("/rules", response_model=RuleList)
def list_rules():
    return RuleList(items=run_db(rules.list_rules))

@router.post("/rules", response_model=Rule, status_code=201)
def create_rule(payload: RuleCreate):
    _check_actions(payload.parsed)
    with use_workspace(active_workspace()):
        parsed = payload.parsed or _parse(payload.natural_text).parsed
        return run_db(rules.create_rule, payload.natural_text, parsed, enabled=payload.enabled, priority=payload.priority)

@router.get("/rules/{rule_id}", response_model=Rule)
def get_rule(rule_id: str):
    return run_db(rules.get_rule, rule_id)

@router.patch("/rules/{rule_id}", response_model=Rule)
def patch_rule(rule_id: str, payload: RuleUpdate):
    _check_actions(payload.parsed)
    with use_workspace(active_workspace()):
        run_db(rules.get_rule, rule_id)  # 先报 404，别为不存在的规则调用 LLM
        updates = payload.model_dump(exclude={"parsed"})
        parsed = payload.parsed
        if parsed is None and payload.natural_text is not None:
            parsed = _parse(payload.natural_text).parsed
        return run_db(rules.update_rule, rule_id, parsed=parsed, **updates)

@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: str):
    run_db(rules.delete_rule, rule_id)
    return Response(status_code=204)

# Agent 对话

@router.post("/agent/chat")
async def agent_chat(payload: ChatRequest):
    turn = await asyncio.to_thread(orchestrator.prepare_chat, payload)
    return StreamingResponse(
        orchestrator.stream_chat(turn),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@router.get("/agent/sessions", response_model=ChatSessionList)
def list_sessions():
    return ChatSessionList(items=run_db(chat.list_sessions))

@router.get("/agent/sessions/{session_id}", response_model=ChatSessionDetail)
def get_session(session_id: str):
    return run_db(chat.get_session_detail, session_id)

@router.delete("/agent/sessions/{session_id}", status_code=204)
def delete_session(session_id: str):
    run_db(chat.delete_session, session_id)
    return Response(status_code=204)

# MCP

@router.get("/mcp/config", responses={200: {"model": McpConfig}})
def get_mcp_config():
    return JSONResponse(read_raw_config())  # 磁盘原文结构，不补默认值、不展开变量

@router.put("/mcp/config", responses={200: {"model": McpConfig}})
async def put_mcp_config(request: Request):
    try:  # 自行读请求体：结构错误要报 MCP_CONFIG_INVALID 而不是通用的 422
        raw = await request.json()
    except ValueError:
        raise ApiError(ErrorCode.MCP_CONFIG_INVALID, "请求体不是合法的 JSON") from None
    return JSONResponse(await get_manager().replace_config(raw))

@router.get("/mcp/servers", response_model=McpServerList)
async def list_mcp_servers():
    return get_manager().statuses()

@router.patch("/mcp/servers/{server_name}", response_model=McpServerStatus)
async def toggle_mcp_server(server_name: str, payload: McpServerToggle):
    return await get_manager().set_enabled(server_name, payload.enabled)

@router.get("/mcp/tools", response_model=McpToolList)
async def list_mcp_tools(query: Annotated[McpToolListQuery, Query()]):
    return McpToolList(items=get_manager().tools(query.server))

# 审批

_ARTIFACT_TOOLS = {
    ("file_archiver", "archive_attachments"): ("directory", "archive"),
    ("calendar_ics", "create_event"): ("path", "calendar"),
}


def _approval_artifact(approval: Approval) -> tuple[Path, str]:
    spec = _ARTIFACT_TOOLS.get((approval.server, approval.tool))
    if approval.status != ApprovalStatus.EXECUTED or spec is None:
        raise ApiError(ErrorCode.APPROVAL_INVALID_STATE, "该审批没有可打开的已执行产物")
    field, directory = spec
    data = approval.result.structured if approval.result else None
    raw = data.get(field) if data else None
    missing = ApiError(ErrorCode.ARTIFACT_NOT_FOUND, "本地产物已丢失或不允许打开")
    if not isinstance(raw, str) or not raw:
        raise missing
    try:
        candidate = Path(raw)
        # 只接受本地普通绝对路径。驱动器冒号合法，其余冒号（包括 ADS）一律拒绝。
        if not candidate.is_absolute() or raw.startswith(("\\\\", "//")) or (
            candidate.drive and not re.fullmatch(r"[A-Za-z]:", candidate.drive)
        ):
            raise ValueError("not a local absolute path")
        base = workspace_dir().resolve(strict=True) / directory
        relative = candidate.relative_to(base)
        if len(relative.parts) != 1:
            raise ValueError("unexpected artifact location")
        for part in relative.parts:
            if part in (".", "..") or part.endswith((" ", ".")) or any(c in part for c in ':<>"|?*'):
                raise ValueError("unsupported path component")
        if is_link(base) or is_link(candidate):
            raise ValueError("reparse point")
        resolved = ensure_inside(base, candidate.resolve(strict=True))
        if directory == "archive" and resolved.is_dir():
            return resolved, "explore"
        if directory == "calendar" and resolved.suffix.lower() == ".ics" and resolved.is_file():
            return resolved, "open"
    except (OSError, RuntimeError, ValueError):
        raise missing from None
    raise missing


@router.post("/approvals/{approval_id}/artifacts/open", status_code=204)
def open_approval_artifact(approval_id: str):
    approval = run_db(approvals.get_approval, approval_id)
    path, operation = _approval_artifact(approval)
    launch = getattr(os, "startfile", None)
    if launch is None:
        raise ApiError(ErrorCode.ARTIFACT_OPEN_FAILED, "只能在 Windows 上打开本地产物")
    try:
        launch(str(path), operation)
    except OSError:
        raise ApiError(ErrorCode.ARTIFACT_OPEN_FAILED, "Windows 无法打开本地产物，请检查默认应用设置") from None
    return Response(status_code=204)


@router.get("/approvals", response_model=ApprovalList)
def list_approvals(query: Annotated[ApprovalListQuery, Query()]):
    return run_db(approvals.list_approvals, query)

@router.post("/approvals", response_model=Approval, status_code=201)
async def create_approval(payload: ApprovalCreate):
    return await approval_flow.create_manual(payload)

@router.get("/approvals/{approval_id}", response_model=Approval)
def get_approval(approval_id: str):
    return run_db(approvals.get_approval, approval_id)

@router.post("/approvals/{approval_id}/approve", response_model=Approval)
async def approve(approval_id: str, payload: Optional[ApprovalDecision] = None):
    return await approval_flow.approve(approval_id, payload.note if payload else None)

@router.post("/approvals/{approval_id}/reject", response_model=Approval)
async def reject(approval_id: str, payload: Optional[ApprovalDecision] = None):
    return await approval_flow.reject(approval_id, payload.note if payload else None)
