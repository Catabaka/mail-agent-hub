"""MailAgent Hub 公共契约模型（版本 1.4.0）。

与 contracts/api.md 一一对应；行为语义见 SPEC.md。
并行开发分支只读引用本文件：缺字段请停下上报，不要自行修改。
只放数据模型、枚举与契约常量，不放业务实现。需兼容 Python 3.10。
"""

from __future__ import annotations

import datetime as dt
import re
from enum import Enum
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    model_validator,
)

CONTRACT_VERSION = "1.4.0"
DEMO_EMAIL_COUNT = 20


class ContractModel(BaseModel):
    """所有契约模型的基类：拒绝未知字段。"""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# 基础类型
# ---------------------------------------------------------------------------

ResourceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
ServerName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:_[a-z0-9]+)*$", max_length=40)]
ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
SummaryLine = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\r\n]+$")]
ActionUrl = Annotated[str, StringConstraints(pattern=r"^(?i:https?://|mailto:)\S+$", max_length=2048)]
HttpUrlStr = Annotated[str, StringConstraints(pattern=r"^(?i:https?://)\S+$", max_length=2048)]
EmailAddressStr = Annotated[str, StringConstraints(pattern=r"^[^@\s]+@[^@\s]+$", max_length=254)]
NaturalText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------


class Category(str, Enum):
    JOB = "求职实习"
    ACADEMIC = "学业科研"
    BILLING = "账单发票"
    IMPORTANT = "重要通知"
    LOW_PRIORITY = "低优降噪"


class Urgency(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Workspace(str, Enum):
    LIVE = "live"
    DEMO = "demo"


class AccountProvider(str, Enum):
    QQ = "qq"
    NETEASE_163 = "163"
    SCHOOL = "school"
    CUSTOM = "custom"


class SyncState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AIStatus(str, Enum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class AISource(str, Enum):
    LLM = "llm"
    HEURISTIC = "heuristic"
    FIXTURE = "fixture"
    MANUAL = "manual"


class ParseSource(str, Enum):
    LLM = "llm"
    HEURISTIC = "heuristic"


class LLMConfigSource(str, Enum):
    ENV = "env"
    FILE = "file"
    NONE = "none"


class RuleField(str, Enum):
    FROM = "from"
    TO = "to"
    SUBJECT = "subject"
    BODY = "body"
    ATTACHMENT_NAME = "attachment_name"
    HAS_ATTACHMENT = "has_attachment"
    ACCOUNT_ID = "account_id"
    AMOUNT = "amount"


class RuleOperator(str, Enum):
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    EQUALS = "equals"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    REGEX = "regex"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class ConditionLogic(str, Enum):
    ALL = "all"
    ANY = "any"


class ChatRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"


class FinishReason(str, Enum):
    STOP = "stop"
    AWAITING_APPROVAL = "awaiting_approval"
    MAX_STEPS = "max_steps"
    ERROR = "error"


class McpTransport(str, Enum):
    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"


class McpServerState(str, Enum):
    CONNECTED = "connected"
    CONNECTING = "connecting"
    DISABLED = "disabled"
    ERROR = "error"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class ApprovalOrigin(str, Enum):
    AGENT = "agent"
    RULE = "rule"
    MANUAL = "manual"


class ErrorCode(str, Enum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    FORBIDDEN_ORIGIN = "FORBIDDEN_ORIGIN"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    ACCOUNT_NOT_FOUND = "ACCOUNT_NOT_FOUND"
    ACCOUNT_ALREADY_EXISTS = "ACCOUNT_ALREADY_EXISTS"
    IMAP_AUTH_FAILED = "IMAP_AUTH_FAILED"
    IMAP_CONNECTION_FAILED = "IMAP_CONNECTION_FAILED"
    SYNC_ALREADY_RUNNING = "SYNC_ALREADY_RUNNING"
    DEMO_ACCOUNT_NOT_SYNCABLE = "DEMO_ACCOUNT_NOT_SYNCABLE"
    WORKSPACE_IS_DEMO = "WORKSPACE_IS_DEMO"
    DEMO_FIXTURES_MISSING = "DEMO_FIXTURES_MISSING"
    EMAIL_NOT_FOUND = "EMAIL_NOT_FOUND"
    EMAIL_NOT_CLASSIFIED = "EMAIL_NOT_CLASSIFIED"
    ATTACHMENT_NOT_FOUND = "ATTACHMENT_NOT_FOUND"
    DRAFT_NOT_FOUND = "DRAFT_NOT_FOUND"
    DRAFT_ALREADY_SENT = "DRAFT_ALREADY_SENT"
    MAIL_SEND_FAILED = "MAIL_SEND_FAILED"
    RULE_NOT_FOUND = "RULE_NOT_FOUND"
    RULE_PARSE_FAILED = "RULE_PARSE_FAILED"
    LLM_NOT_CONFIGURED = "LLM_NOT_CONFIGURED"
    LLM_REQUEST_FAILED = "LLM_REQUEST_FAILED"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    MCP_CONFIG_INVALID = "MCP_CONFIG_INVALID"
    MCP_SERVER_NOT_FOUND = "MCP_SERVER_NOT_FOUND"
    MCP_TOOL_NOT_FOUND = "MCP_TOOL_NOT_FOUND"
    MCP_SERVER_UNAVAILABLE = "MCP_SERVER_UNAVAILABLE"
    APPROVAL_NOT_FOUND = "APPROVAL_NOT_FOUND"
    APPROVAL_INVALID_STATE = "APPROVAL_INVALID_STATE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# ---------------------------------------------------------------------------
# 契约常量
# ---------------------------------------------------------------------------

ERROR_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.FORBIDDEN_ORIGIN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.ACCOUNT_NOT_FOUND: 404,
    ErrorCode.ACCOUNT_ALREADY_EXISTS: 409,
    ErrorCode.IMAP_AUTH_FAILED: 400,
    ErrorCode.IMAP_CONNECTION_FAILED: 502,
    ErrorCode.SYNC_ALREADY_RUNNING: 409,
    ErrorCode.DEMO_ACCOUNT_NOT_SYNCABLE: 409,
    ErrorCode.WORKSPACE_IS_DEMO: 409,
    ErrorCode.DEMO_FIXTURES_MISSING: 500,
    ErrorCode.EMAIL_NOT_FOUND: 404,
    ErrorCode.EMAIL_NOT_CLASSIFIED: 409,
    ErrorCode.ATTACHMENT_NOT_FOUND: 404,
    ErrorCode.DRAFT_NOT_FOUND: 404,
    ErrorCode.DRAFT_ALREADY_SENT: 409,
    ErrorCode.MAIL_SEND_FAILED: 502,
    ErrorCode.RULE_NOT_FOUND: 404,
    ErrorCode.RULE_PARSE_FAILED: 422,
    ErrorCode.LLM_NOT_CONFIGURED: 409,
    ErrorCode.LLM_REQUEST_FAILED: 502,
    ErrorCode.SESSION_NOT_FOUND: 404,
    ErrorCode.MCP_CONFIG_INVALID: 422,
    ErrorCode.MCP_SERVER_NOT_FOUND: 404,
    ErrorCode.MCP_TOOL_NOT_FOUND: 404,
    ErrorCode.MCP_SERVER_UNAVAILABLE: 502,
    ErrorCode.APPROVAL_NOT_FOUND: 404,
    ErrorCode.APPROVAL_INVALID_STATE: 409,
    ErrorCode.INTERNAL_ERROR: 500,
}

APPROVAL_TRANSITIONS: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    ApprovalStatus.PENDING: frozenset({ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}),
    ApprovalStatus.APPROVED: frozenset({ApprovalStatus.EXECUTED, ApprovalStatus.FAILED}),
    ApprovalStatus.REJECTED: frozenset(),
    ApprovalStatus.EXECUTED: frozenset(),
    ApprovalStatus.FAILED: frozenset(),
}

_TEXT_OPERATORS = frozenset(
    {
        RuleOperator.CONTAINS,
        RuleOperator.NOT_CONTAINS,
        RuleOperator.EQUALS,
        RuleOperator.STARTS_WITH,
        RuleOperator.ENDS_WITH,
        RuleOperator.REGEX,
    }
)

RULE_FIELD_OPERATORS: dict[RuleField, frozenset[RuleOperator]] = {
    RuleField.FROM: _TEXT_OPERATORS,
    RuleField.TO: _TEXT_OPERATORS,
    RuleField.SUBJECT: _TEXT_OPERATORS,
    RuleField.BODY: frozenset({RuleOperator.CONTAINS, RuleOperator.NOT_CONTAINS, RuleOperator.REGEX}),
    RuleField.ATTACHMENT_NAME: _TEXT_OPERATORS,
    RuleField.HAS_ATTACHMENT: frozenset({RuleOperator.EQUALS}),
    RuleField.ACCOUNT_ID: frozenset({RuleOperator.EQUALS}),
    RuleField.AMOUNT: frozenset(
        {RuleOperator.EQUALS, RuleOperator.GT, RuleOperator.GTE, RuleOperator.LT, RuleOperator.LTE}
    ),
}


# ---------------------------------------------------------------------------
# 错误
# ---------------------------------------------------------------------------


class ErrorBody(ContractModel):
    code: ErrorCode
    message: str
    details: Optional[dict[str, Any]] = None


class ErrorResponse(ContractModel):
    error: ErrorBody


class ApiError(Exception):
    """路由内统一抛出；由异常处理器转成 ErrorResponse。"""

    def __init__(self, code: ErrorCode, message: str, details: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    @property
    def status_code(self) -> int:
        return ERROR_STATUS[self.code]

    def to_response(self) -> ErrorResponse:
        return ErrorResponse(error=ErrorBody(code=self.code, message=self.message, details=self.details))


# ---------------------------------------------------------------------------
# 系统与设置
# ---------------------------------------------------------------------------


class Health(ContractModel):
    status: Literal["ok"]
    version: str
    contract_version: str
    workspace: Workspace
    llm_configured: bool


class LLMSettings(ContractModel):
    base_url: Optional[str]
    model: Optional[str]
    api_key_set: bool
    configured: bool
    source: LLMConfigSource
    send_attachment_text: bool


class LLMSettingsUpdate(ContractModel):
    base_url: Optional[HttpUrlStr] = None
    model: Optional[str] = Field(default=None, max_length=200)
    api_key: Optional[SecretStr] = None  # None=保留原值，""=清除
    send_attachment_text: bool = False


class LLMModelsRequest(ContractModel):
    """获取可用模型：字段都省略时使用已保存的设置。"""

    base_url: Optional[HttpUrlStr] = None  # None = 使用已保存的 base_url
    api_key: Optional[SecretStr] = None  # None 或 "" = 使用已保存的 Key（仅当 base_url 未改动）


class LLMModel(ContractModel):
    id: str
    owned_by: Optional[str]


class LLMModelList(ContractModel):
    items: list[LLMModel]


class LLMTestRequest(ContractModel):
    """检测模型能否调用工具：字段都省略时使用已保存的设置。"""

    base_url: Optional[HttpUrlStr] = None  # None = 使用已保存的 base_url
    api_key: Optional[SecretStr] = None  # None 或 "" = 使用已保存的 Key（仅当 base_url 未改动）
    model: Optional[str] = Field(default=None, max_length=200)  # None = 使用已保存的模型


class LLMTestResult(ContractModel):
    model: str
    tool_calls_supported: bool
    latency_ms: int
    reply_excerpt: Optional[str]  # 模型没有调用工具时它回了什么（至多 200 字），供用户判断


# ---------------------------------------------------------------------------
# 账号
# ---------------------------------------------------------------------------


class AccountCreate(ContractModel):
    email: EmailAddressStr
    display_name: Optional[str] = Field(default=None, max_length=100)
    provider: AccountProvider
    auth_secret: SecretStr = Field(min_length=1)
    imap_host: Optional[str] = Field(default=None, max_length=253)
    imap_port: Optional[int] = Field(default=None, ge=1, le=65535)
    use_ssl: bool = True
    username: Optional[str] = Field(default=None, max_length=254)
    verify_connection: bool = True

    @model_validator(mode="after")
    def _host_required(self) -> AccountCreate:
        if self.provider in (AccountProvider.SCHOOL, AccountProvider.CUSTOM) and not self.imap_host:
            raise ValueError("provider 为 school/custom 时必须提供 imap_host")
        return self


class Account(ContractModel):
    id: ResourceId
    email: str
    display_name: str
    provider: AccountProvider
    imap_host: Optional[str]
    imap_port: Optional[int]
    use_ssl: bool
    username: str
    is_demo: bool
    created_at: AwareDatetime
    last_synced_at: Optional[AwareDatetime]
    sync_state: SyncState
    email_count: int = Field(ge=0)
    unread_count: int = Field(ge=0)


class AccountList(ContractModel):
    items: list[Account]


class SyncRequest(ContractModel):
    folder: str = Field(default="INBOX", min_length=1, max_length=200)
    limit: int = Field(default=50, ge=1, le=500)
    since: Optional[dt.date] = None


class SyncStatus(ContractModel):
    account_id: ResourceId
    state: SyncState
    fetched: int = Field(ge=0)
    new: int = Field(ge=0)
    started_at: Optional[AwareDatetime]
    finished_at: Optional[AwareDatetime]
    error: Optional[str]


# ---------------------------------------------------------------------------
# AI 抽取
# ---------------------------------------------------------------------------


class ActionLink(ContractModel):
    label: str = Field(min_length=1, max_length=100)
    url: ActionUrl


class Money(ContractModel):
    value: float = Field(ge=0, allow_inf_nan=False)
    currency: str = Field(default="CNY", pattern=r"^[A-Z]{3}$")


class AIExtraction(ContractModel):
    """AI 结构化抽取结果：7 个字段全部必填（可空字段显式给 null）。"""

    category: Category
    summary: SummaryLine
    urgency: Urgency
    ddl: Optional[AwareDatetime]
    action_links: list[ActionLink] = Field(max_length=10)
    amount: Optional[Money]
    needs_reply: bool


# ---------------------------------------------------------------------------
# 邮件
# ---------------------------------------------------------------------------


class EmailAddress(ContractModel):
    name: str
    address: str


class AttachmentMeta(ContractModel):
    id: ResourceId
    filename: str
    content_type: str
    size: int = Field(ge=0)


class EmailSummary(ContractModel):
    id: ResourceId
    account_id: ResourceId
    subject: str
    sender: EmailAddress
    date: AwareDatetime
    snippet: str = Field(max_length=200)
    is_read: bool
    has_attachments: bool
    ai_status: AIStatus
    ai: Optional[AIExtraction]

    @model_validator(mode="after")
    def _ai_matches_status(self) -> EmailSummary:
        if (self.ai_status == AIStatus.DONE) != (self.ai is not None):
            raise ValueError("ai_status 为 done 当且仅当 ai 非空")
        return self


class EmailDetail(EmailSummary):
    message_id: str
    folder: str
    to: list[EmailAddress]
    cc: list[EmailAddress]
    body_text: str
    body_html: Optional[str]
    attachments: list[AttachmentMeta]
    ai_source: Optional[AISource]
    ai_error: Optional[str]
    classified_at: Optional[AwareDatetime]
    matched_rule_ids: list[ResourceId]


class EmailListQuery(ContractModel):
    account_id: Optional[ResourceId] = None
    category: Optional[Category] = None
    urgency: Optional[Urgency] = None
    needs_reply: Optional[bool] = None
    is_read: Optional[bool] = None
    q: Optional[str] = Field(default=None, max_length=200)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=30, ge=1, le=100)


class EmailList(ContractModel):
    items: list[EmailSummary]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class EmailUpdate(ContractModel):
    is_read: Optional[bool] = None
    category: Optional[Category] = None
    urgency: Optional[Urgency] = None
    needs_reply: Optional[bool] = None

    @model_validator(mode="after")
    def _not_empty(self) -> EmailUpdate:
        if all(v is None for v in (self.is_read, self.category, self.urgency, self.needs_reply)):
            raise ValueError("至少提供一个要修改的字段")
        return self


class CategoryStatsQuery(ContractModel):
    account_id: Optional[ResourceId] = None


class CategoryStat(ContractModel):
    category: Category
    total: int = Field(ge=0)
    unread: int = Field(ge=0)
    high_urgency: int = Field(ge=0)


class CategoryStats(ContractModel):
    items: list[CategoryStat] = Field(min_length=5, max_length=5)
    total: int = Field(ge=0)
    unread: int = Field(ge=0)
    unclassified: int = Field(ge=0)


# ---------------------------------------------------------------------------
# AI 分类
# ---------------------------------------------------------------------------


class ClassifyOneRequest(ContractModel):
    force: bool = False


class ClassifyRequest(ContractModel):
    email_ids: Optional[list[ResourceId]] = Field(default=None, max_length=500)
    account_id: Optional[ResourceId] = None
    force: bool = False


class ClassifyFailure(ContractModel):
    email_id: ResourceId
    error: str


class ClassifyResponse(ContractModel):
    processed: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    approvals_created: int = Field(ge=0)
    failures: list[ClassifyFailure]


# ---------------------------------------------------------------------------
# 演示模式
# ---------------------------------------------------------------------------


class DemoStatus(ContractModel):
    workspace: Workspace
    imported_count: int = Field(ge=0)
    expected_count: int = Field(ge=0)
    data_dir: str


class DemoImportResponse(ContractModel):
    workspace: Workspace
    imported: int = Field(ge=0)
    skipped: int = Field(ge=0)
    account_ids: list[ResourceId]
    classification: Optional[ClassifyResponse]


class DemoResetResponse(ContractModel):
    workspace: Workspace
    deleted_emails: int = Field(ge=0)
    deleted_approvals: int = Field(ge=0)
    removed_paths: list[str]


# ---------------------------------------------------------------------------
# 回复草稿与发信
# ---------------------------------------------------------------------------


class DraftCreate(ContractModel):
    email_id: ResourceId  # 被回复的邮件
    body: str = Field(min_length=1, max_length=20000)
    subject: Optional[str] = Field(default=None, max_length=500)  # 缺省 “Re: 原主题”
    to: Optional[list[EmailAddressStr]] = Field(default=None, min_length=1, max_length=20)  # 缺省原发件人
    cc: list[EmailAddressStr] = Field(default_factory=list, max_length=20)


class DraftListQuery(ContractModel):
    sent: bool = False


class Draft(ContractModel):
    id: ResourceId
    account_id: str
    email_id: str
    to: list[str]
    cc: list[str]
    subject: str
    body: str
    created_at: AwareDatetime
    sent: bool
    path: str  # 本地 .eml 的绝对路径


class DraftList(ContractModel):
    items: list[Draft]


# ---------------------------------------------------------------------------
# 自然语言自定义规则
# ---------------------------------------------------------------------------


class RuleCondition(ContractModel):
    field: RuleField
    op: RuleOperator
    value: Union[StrictBool, StrictInt, StrictFloat, StrictStr]

    @model_validator(mode="after")
    def _check_combination(self) -> RuleCondition:
        if self.op not in RULE_FIELD_OPERATORS[self.field]:
            raise ValueError(f"字段 {self.field.value} 不支持运算符 {self.op.value}")
        if self.field == RuleField.HAS_ATTACHMENT:
            if not isinstance(self.value, bool):
                raise ValueError("has_attachment 的 value 必须是布尔值")
        elif self.field == RuleField.AMOUNT:
            if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
                raise ValueError("amount 的 value 必须是数字")
        elif not isinstance(self.value, str) or not self.value:
            raise ValueError(f"字段 {self.field.value} 的 value 必须是非空字符串")
        if self.op == RuleOperator.REGEX:
            try:
                re.compile(str(self.value))
            except re.error as exc:
                raise ValueError(f"无效的正则表达式: {exc}") from exc
        return self


class RuleConditionGroup(ContractModel):
    logic: ConditionLogic = ConditionLogic.ALL
    items: list[RuleCondition] = Field(min_length=1, max_length=10)


class RuleOverrides(ContractModel):
    category: Optional[Category] = None
    urgency: Optional[Urgency] = None
    needs_reply: Optional[bool] = None


class McpActionSuggestion(ContractModel):
    server: ServerName
    tool: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)


class ParsedRule(ContractModel):
    name: str = Field(min_length=1, max_length=60)
    conditions: RuleConditionGroup
    overrides: RuleOverrides = Field(default_factory=RuleOverrides)
    mcp_actions: list[McpActionSuggestion] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _has_effect(self) -> ParsedRule:
        o = self.overrides
        if not self.mcp_actions and o.category is None and o.urgency is None and o.needs_reply is None:
            raise ValueError("规则至少需要一项分类覆盖或一个 MCP 动作建议")
        return self


class RuleParseRequest(ContractModel):
    natural_text: NaturalText


class RuleParseResponse(ContractModel):
    natural_text: str
    parsed: ParsedRule
    source: ParseSource
    warnings: list[str]


class RuleCreate(ContractModel):
    natural_text: NaturalText
    parsed: Optional[ParsedRule] = None
    enabled: bool = True
    priority: int = Field(default=100, ge=0, le=1000)


class RuleUpdate(ContractModel):
    natural_text: Optional[NaturalText] = None
    parsed: Optional[ParsedRule] = None
    enabled: Optional[bool] = None
    priority: Optional[int] = Field(default=None, ge=0, le=1000)

    @model_validator(mode="after")
    def _not_empty(self) -> RuleUpdate:
        if all(v is None for v in (self.natural_text, self.parsed, self.enabled, self.priority)):
            raise ValueError("至少提供一个要修改的字段")
        return self


class Rule(ContractModel):
    id: ResourceId
    natural_text: str
    parsed: ParsedRule
    enabled: bool
    priority: int = Field(ge=0, le=1000)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class RuleList(ContractModel):
    items: list[Rule]


# ---------------------------------------------------------------------------
# 审批
# ---------------------------------------------------------------------------


class ToolResultPayload(ContractModel):
    text: str
    structured: Optional[dict[str, Any]]


class Approval(ContractModel):
    id: ResourceId
    status: ApprovalStatus
    origin: ApprovalOrigin
    server: ServerName
    tool: ToolName
    arguments: dict[str, Any]
    reason: str
    session_id: Optional[ResourceId]
    email_id: Optional[ResourceId]
    rule_id: Optional[ResourceId]
    result: Optional[ToolResultPayload]
    error: Optional[str]
    note: Optional[str]
    created_at: AwareDatetime
    decided_at: Optional[AwareDatetime]
    executed_at: Optional[AwareDatetime]


class ApprovalCreate(ContractModel):
    server: ServerName
    tool: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)
    email_id: Optional[ResourceId] = None


class ApprovalDecision(ContractModel):
    note: Optional[str] = Field(default=None, max_length=500)


class ApprovalListQuery(ContractModel):
    status: Optional[ApprovalStatus] = None
    session_id: Optional[ResourceId] = None
    email_id: Optional[ResourceId] = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=100)


class ApprovalList(ContractModel):
    items: list[Approval]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    pending_count: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Agent 对话（SSE）
# ---------------------------------------------------------------------------


class ChatContext(ContractModel):
    account_id: Optional[ResourceId] = None
    email_ids: list[ResourceId] = Field(default_factory=list, max_length=20)


class ChatRequest(ContractModel):
    session_id: Optional[ResourceId] = None
    message: str = Field(min_length=1, max_length=8000)
    context: ChatContext = Field(default_factory=ChatContext)


class _AgentEventBase(ContractModel):
    session_id: ResourceId
    seq: int = Field(ge=0)


class SessionEvent(_AgentEventBase):
    type: Literal["session"] = "session"
    message_id: ResourceId  # 本轮助手消息 ID


class ThinkingEvent(_AgentEventBase):
    type: Literal["thinking"] = "thinking"
    delta: str


class ToolCallEvent(_AgentEventBase):
    type: Literal["tool_call"] = "tool_call"
    call_id: str
    server: ServerName
    tool: ToolName
    arguments: dict[str, Any]
    requires_approval: bool


class ToolResultEvent(_AgentEventBase):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    ok: bool
    result: Optional[ToolResultPayload]
    error: Optional[str]


class ApprovalRequiredEvent(_AgentEventBase):
    type: Literal["approval_required"] = "approval_required"
    call_id: str
    approval: Approval


class TextEvent(_AgentEventBase):
    type: Literal["text"] = "text"
    delta: str


class ErrorEvent(_AgentEventBase):
    type: Literal["error"] = "error"
    error: ErrorBody


class DoneEvent(_AgentEventBase):
    type: Literal["done"] = "done"
    message_id: ResourceId
    finish_reason: FinishReason


AgentEvent = Annotated[
    Union[
        SessionEvent,
        ThinkingEvent,
        ToolCallEvent,
        ToolResultEvent,
        ApprovalRequiredEvent,
        TextEvent,
        ErrorEvent,
        DoneEvent,
    ],
    Field(discriminator="type"),
]


class ChatSession(ContractModel):
    id: ResourceId
    title: str
    created_at: AwareDatetime
    updated_at: AwareDatetime


class ChatSessionList(ContractModel):
    items: list[ChatSession]


class ChatMessage(ContractModel):
    id: ResourceId
    session_id: ResourceId
    role: ChatRole
    content: str
    events: list[AgentEvent]
    created_at: AwareDatetime


class ChatSessionDetail(ChatSession):
    messages: list[ChatMessage]


# ---------------------------------------------------------------------------
# MCP 配置
# ---------------------------------------------------------------------------


class _McpServerBase(ContractModel):
    enabled: bool = True
    description: str = ""
    auto_approve: list[ToolName] = Field(default_factory=list)
    timeout_seconds: int = Field(default=60, ge=1, le=600)


class StdioServerConfig(_McpServerBase):
    transport: Literal["stdio"]
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: Optional[str] = None


class HttpServerConfig(_McpServerBase):
    transport: Literal["http", "sse"]
    url: HttpUrlStr
    headers: dict[str, str] = Field(default_factory=dict)


McpServerConfig = Annotated[Union[StdioServerConfig, HttpServerConfig], Field(discriminator="transport")]


class McpConfig(ContractModel):
    version: Literal[1] = 1
    mcpServers: dict[ServerName, McpServerConfig]


class McpServerToggle(ContractModel):
    enabled: bool


class McpServerStatus(ContractModel):
    name: ServerName
    transport: McpTransport
    enabled: bool
    description: str
    state: McpServerState
    error: Optional[str]
    tool_count: int = Field(ge=0)


class McpServerList(ContractModel):
    items: list[McpServerStatus]


class McpTool(ContractModel):
    server: ServerName
    name: ToolName
    description: str
    input_schema: dict[str, Any]
    requires_approval: bool


class McpToolListQuery(ContractModel):
    server: Optional[ServerName] = None


class McpToolList(ContractModel):
    items: list[McpTool]
