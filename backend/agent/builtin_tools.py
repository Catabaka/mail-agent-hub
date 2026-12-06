"""宿主内置的写操作：保存回复草稿、发送回复（SPEC §7、§13）。

它们不是 MCP Server（MCP 侧永远不能发信），只提供给内置 Agent，且一律需要审批。
参数在生成审批时就校验并补全默认值，用户批准的内容就是最终发出的内容；
收件人限定为原邮件的参与者，避免邮件内容诱导 Agent 向外部地址投递数据。
"""

from __future__ import annotations

from email.utils import parseaddr
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.agent.mcp_manager import BUILTIN_SERVER, ToolOutcome
from backend.db import accounts, active_workspace, connect, emails
from backend.mail import drafts, smtp
from backend.schemas import (
    ApiError,
    EmailAddressStr,
    McpTool,
    ResourceId,
    ToolResultPayload,
    Workspace,
)

SAVE_DRAFT = "save_draft"
SEND_REPLY = "send_reply"
BODY_LIMIT = 20_000


class _ReplyArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email_id: ResourceId
    body: str = Field(min_length=1, max_length=BODY_LIMIT)
    subject: Optional[str] = Field(default=None, max_length=500)
    to: Optional[list[EmailAddressStr]] = Field(default=None, max_length=20)
    cc: list[EmailAddressStr] = Field(default_factory=list, max_length=20)

    @field_validator("to", "cc", mode="before")
    @classmethod
    def _as_addresses(cls, value: Any) -> Any:
        """接受单个字符串以及 “名字 <地址>” 写法。"""
        if value is None:
            return value
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, list):
            return value
        return [parseaddr(i)[1] or i if isinstance(i, str) else i for i in items]


_ADDRESS_LIST = {"type": "array", "items": {"type": "string"}}
_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "email_id": {"type": "string", "description": "要回复的邮件 ID"},
        "body": {"type": "string", "description": "回复正文（纯文本）"},
        "subject": {"type": "string", "description": "主题；缺省为 Re: 原主题"},
        "to": {**_ADDRESS_LIST, "description": "收件人，只能是原邮件的参与者；缺省为原发件人"},
        "cc": {**_ADDRESS_LIST, "description": "抄送，只能是原邮件的参与者"},
    },
    "required": ["email_id", "body"],
}
_DESCRIPTIONS = {
    SAVE_DRAFT: "把一封回复保存为本地 .eml 草稿（不发送）",
    SEND_REPLY: "通过该账号的 SMTP 发送一封回复",
}


def _can_send() -> bool:
    if active_workspace() == Workspace.DEMO:
        return False
    with connect() as conn:
        return any(not account.is_demo for account in accounts.list_accounts(conn))


def tools() -> list[McpTool]:
    """当前工作区可提供给模型的内置工具。演示模式下没有发信工具。"""
    names = [SAVE_DRAFT, SEND_REPLY] if _can_send() else [SAVE_DRAFT]
    return [
        McpTool(
            server=BUILTIN_SERVER,
            name=name,
            description=_DESCRIPTIONS[name],
            input_schema=_INPUT_SCHEMA,
            requires_approval=True,
        )
        for name in names
    ]


def prepare(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """生成审批前校验并补全参数。不合法抛 ValueError（消息可回给模型），邮件不存在抛 ApiError。"""
    if tool not in _DESCRIPTIONS:
        raise ValueError(f"没有名为 {tool} 的内置工具")
    try:
        args = _ReplyArguments.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
        raise ValueError(f"参数不合法: {problems}") from None
    if not args.body.strip():
        raise ValueError("回复正文不能为空")
    with connect() as conn:
        original = emails.get_email_detail(conn, args.email_id)
        account = accounts.get_account_row(conn, original.account_id)
        sendable = bool(account["secret_blob"]) and not account["is_demo"]
    if tool == SEND_REPLY and (active_workspace() == Workspace.DEMO or not sendable):
        raise ValueError("演示模式或演示账号只能保存草稿，不能发送；请改用 save_draft")
    to = args.to if args.to is not None else [original.sender.address]
    if not to:
        raise ValueError("至少需要一个收件人")
    participants = {a.address.lower() for a in (original.sender, *original.to, *original.cc)}
    outsiders = [a for a in (*to, *args.cc) if a.lower() not in participants]
    if outsiders:
        raise ValueError(f"收件人只能是原邮件的参与者，以下地址不在其中: {', '.join(outsiders)}")
    subject = " ".join((args.subject or "").split()) or drafts.reply_subject(original.subject)
    return {"email_id": args.email_id, "to": to, "cc": args.cc, "subject": subject, "body": args.body}


def execute(tool: str, arguments: dict[str, Any]) -> ToolOutcome:
    """批准后执行（阻塞调用）。"""
    action = {SAVE_DRAFT: drafts.save_reply_draft, SEND_REPLY: smtp.send_reply}.get(tool)
    if action is None:
        return ToolOutcome(False, error=f"没有名为 {tool} 的内置工具")
    try:
        draft = action(
            arguments["email_id"],
            arguments["body"],
            subject=arguments.get("subject"),
            to=arguments.get("to"),
            cc=arguments.get("cc") or (),
        )
    except (drafts.DraftError, smtp.MailSendError) as exc:
        suffix = "（草稿已保留在本地）" if tool == SEND_REPLY else ""
        return ToolOutcome(False, error=f"{exc}{suffix}")
    except ApiError as exc:
        return ToolOutcome(False, error=exc.message)
    done = "已发送给" if tool == SEND_REPLY else "已保存草稿，收件人"
    return ToolOutcome(
        True,
        ToolResultPayload(
            text=f"{done} {', '.join(draft.to)}",
            structured={"draft_id": draft.id, "path": str(draft.path), "to": draft.to},
        ),
    )
