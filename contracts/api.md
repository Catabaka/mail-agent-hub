# MailAgent Hub — HTTP / SSE 接口契约

> 版本 `1.5.0`（变更记录见 `SPEC.md` §14）。模型定义见 `backend/schemas.py`，行为语义见 `SPEC.md`。
>
> 代码块标注 ```` ```json ModelName ```` 表示该示例必须能通过同名 Pydantic 模型校验。
> “归属”指实现该接口的模块（`mail` = `backend/mail/`，`agent` = `backend/agent/`，`main` = Wave 2 集成）。

## 0. 接口总表

| # | 方法与路径 | 请求模型 | 成功响应 | 归属 |
|---|---|---|---|---|
| 1 | `GET /api/health` | — | 200 `Health` | main |
| 2 | `GET /api/settings/llm` | — | 200 `LLMSettings` | agent |
| 3 | `PUT /api/settings/llm` | `LLMSettingsUpdate` | 200 `LLMSettings` | agent |
| 4 | `GET /api/accounts` | — | 200 `AccountList` | mail |
| 5 | `POST /api/accounts` | `AccountCreate` | 201 `Account` | mail |
| 6 | `GET /api/accounts/{account_id}` | — | 200 `Account` | mail |
| 7 | `DELETE /api/accounts/{account_id}` | — | 204 | mail |
| 8 | `POST /api/accounts/{account_id}/sync` | `SyncRequest`（可省略） | 202 `SyncStatus` | mail |
| 9 | `GET /api/accounts/{account_id}/sync` | — | 200 `SyncStatus` | mail |
| 10 | `GET /api/emails` | query `EmailListQuery` | 200 `EmailList` | mail |
| 11 | `GET /api/emails/{email_id}` | — | 200 `EmailDetail` | mail |
| 12 | `PATCH /api/emails/{email_id}` | `EmailUpdate` | 200 `EmailDetail` | mail |
| 13 | `GET /api/emails/{email_id}/attachments/{attachment_id}` | — | 200 二进制 | mail |
| 14 | `GET /api/categories` | query `CategoryStatsQuery` | 200 `CategoryStats` | mail |
| 15 | `GET /api/demo/status` | — | 200 `DemoStatus` | mail |
| 16 | `POST /api/demo/import` | — | 200 `DemoImportResponse` | mail |
| 17 | `POST /api/demo/reset` | — | 200 `DemoResetResponse` | mail |
| 18 | `POST /api/demo/exit` | — | 200 `DemoStatus` | mail |
| 19 | `POST /api/emails/{email_id}/classify` | `ClassifyOneRequest`（可省略） | 200 `EmailDetail` | agent |
| 20 | `POST /api/classify` | `ClassifyRequest`（可省略） | 200 `ClassifyResponse` | agent |
| 21 | `POST /api/rules/parse` | `RuleParseRequest` | 200 `RuleParseResponse` | agent |
| 22 | `GET /api/rules` | — | 200 `RuleList` | agent |
| 23 | `POST /api/rules` | `RuleCreate` | 201 `Rule` | agent |
| 24 | `GET /api/rules/{rule_id}` | — | 200 `Rule` | agent |
| 25 | `PATCH /api/rules/{rule_id}` | `RuleUpdate` | 200 `Rule` | agent |
| 26 | `DELETE /api/rules/{rule_id}` | — | 204 | agent |
| 27 | `POST /api/agent/chat` | `ChatRequest` | 200 SSE `AgentEvent` | agent |
| 28 | `GET /api/agent/sessions` | — | 200 `ChatSessionList` | agent |
| 29 | `GET /api/agent/sessions/{session_id}` | — | 200 `ChatSessionDetail` | agent |
| 30 | `DELETE /api/agent/sessions/{session_id}` | — | 204 | agent |
| 31 | `GET /api/mcp/config` | — | 200 `McpConfig` | agent |
| 32 | `PUT /api/mcp/config` | `McpConfig` | 200 `McpConfig` | agent |
| 33 | `GET /api/mcp/servers` | — | 200 `McpServerList` | agent |
| 34 | `PATCH /api/mcp/servers/{server_name}` | `McpServerToggle` | 200 `McpServerStatus` | agent |
| 35 | `GET /api/mcp/tools` | query `McpToolListQuery` | 200 `McpToolList` | agent |
| 36 | `GET /api/approvals` | query `ApprovalListQuery` | 200 `ApprovalList` | agent |
| 37 | `POST /api/approvals` | `ApprovalCreate` | 201 `Approval` | agent |
| 38 | `GET /api/approvals/{approval_id}` | — | 200 `Approval` | agent |
| 39 | `POST /api/approvals/{approval_id}/approve` | `ApprovalDecision`（可省略） | 200 `Approval` | agent |
| 40 | `POST /api/approvals/{approval_id}/reject` | `ApprovalDecision`（可省略） | 200 `Approval` | agent |
| 41 | `GET /api/drafts` | query `DraftListQuery` | 200 `DraftList` | mail |
| 42 | `POST /api/drafts` | `DraftCreate` | 201 `Draft` | mail |
| 43 | `GET /api/drafts/{draft_id}` | — | 200 `Draft` | mail |
| 44 | `DELETE /api/drafts/{draft_id}` | — | 204 | mail |
| 45 | `POST /api/drafts/{draft_id}/send` | — | 200 `Draft` | mail |
| 46 | `POST /api/settings/llm/models` | `LLMModelsRequest`（可省略） | 200 `LLMModelList` | agent |
| 47 | `POST /api/settings/llm/test` | `LLMTestRequest`（可省略） | 200 `LLMTestResult` | agent |
| 48 | `POST /api/approvals/{approval_id}/artifacts/open` | — | 204 | agent |

## 1. 通用约定

### 1.1 传输

- 基地址 `http://127.0.0.1:8000`，所有接口以 `/api` 开头。
- 请求与响应均为 `application/json; charset=utf-8`（附件下载与 SSE 除外）。
- 请求体禁止未知字段（返回 `VALIDATION_ERROR`）。标注“可省略”的请求体缺省时按模型默认值处理。
- 响应中的字段始终全部出现，无值时为 `null` 或空数组。

### 1.2 类型

- 时间：ISO 8601 且**必须带时区偏移**，如 `2026-12-05T10:00:00+08:00`。日期：`YYYY-MM-DD`。
- ID：不透明字符串，匹配 `^[A-Za-z0-9_-]{1,64}$`。
- 查询参数中的中文枚举值按 UTF-8 百分号编码。

### 1.3 分页

`page`（从 1 起）+ `page_size`；响应含 `total`（过滤后的总数）。

### 1.4 错误格式

所有非 2xx 响应（含 FastAPI 默认的 422、404、405）统一为：

```json ErrorResponse
{
  "error": {
    "code": "ACCOUNT_NOT_FOUND",
    "message": "账号不存在",
    "details": { "account_id": "acc_missing" }
  }
}
```

`message` 面向用户（中文）；`details` 为对象或 `null`，不得含凭证。`VALIDATION_ERROR` 的 `details` 为 `{"errors": [{"loc": [], "msg": "", "type": ""}]}`，且不得回显输入值。

| `code` | HTTP | 含义 |
|---|---|---|
| `VALIDATION_ERROR` | 422 | 请求参数或请求体不合法 |
| `FORBIDDEN_ORIGIN` | 403 | `Host` / `Origin` 校验失败 |
| `NOT_FOUND` | 404 | 路由不存在 |
| `METHOD_NOT_ALLOWED` | 405 | 方法不允许 |
| `ACCOUNT_NOT_FOUND` | 404 | 账号不存在 |
| `ACCOUNT_ALREADY_EXISTS` | 409 | 邮箱地址已添加 |
| `IMAP_AUTH_FAILED` | 400 | IMAP 登录失败（授权码错误等） |
| `IMAP_CONNECTION_FAILED` | 502 | 无法连接 IMAP 服务器 |
| `SYNC_ALREADY_RUNNING` | 409 | 该账号正在同步 |
| `DEMO_ACCOUNT_NOT_SYNCABLE` | 409 | 演示账号不可同步 |
| `WORKSPACE_IS_DEMO` | 409 | 演示工作区内不能添加账号 |
| `DEMO_FIXTURES_MISSING` | 500 | 演示邮件夹具缺失或损坏 |
| `EMAIL_NOT_FOUND` | 404 | 邮件不存在 |
| `EMAIL_NOT_CLASSIFIED` | 409 | 邮件尚无 AI 结果，无法手改 |
| `ATTACHMENT_NOT_FOUND` | 404 | 附件不存在或文件丢失 |
| `DRAFT_NOT_FOUND` | 404 | 草稿不存在 |
| `DRAFT_ALREADY_SENT` | 409 | 草稿已发送或正在发送 |
| `MAIL_SEND_FAILED` | 502 | SMTP 发送失败（认证、连接、拒收等；草稿保留） |
| `RULE_NOT_FOUND` | 404 | 规则不存在 |
| `RULE_PARSE_FAILED` | 422 | 无法把自然语言解析为规则 |
| `LLM_NOT_CONFIGURED` | 409 | 该操作需要 LLM 但未配置 |
| `LLM_REQUEST_FAILED` | 502 | LLM 端点调用失败 |
| `SESSION_NOT_FOUND` | 404 | 会话不存在 |
| `MCP_CONFIG_INVALID` | 422 | MCP 配置不合法 |
| `MCP_SERVER_NOT_FOUND` | 404 | MCP Server 未定义 |
| `MCP_TOOL_NOT_FOUND` | 404 | 工具不存在 |
| `MCP_SERVER_UNAVAILABLE` | 502 | MCP Server 未启用或连接失败 |
| `APPROVAL_NOT_FOUND` | 404 | 审批不存在 |
| `APPROVAL_INVALID_STATE` | 409 | 非法状态转换 |
| `ARTIFACT_NOT_FOUND` | 404 | 本地产物已丢失或不允许打开 |
| `ARTIFACT_OPEN_FAILED` | 500 | 系统无法打开本地产物 |
| `INTERNAL_ERROR` | 500 | 未预期错误 |

任何接口都可能返回 `VALIDATION_ERROR`、`FORBIDDEN_ORIGIN`、`INTERNAL_ERROR`，下文不再重复列出。

### 1.5 本地访问控制

- `Host` 的主机名必须是 `127.0.0.1` 或 `localhost`。
- 若请求带 `Origin`，必须是 `http://127.0.0.1:<port>`、`http://localhost:<port>`（`<port>` 为后端端口或 `5173`）之一，否则 `403 FORBIDDEN_ORIGIN`。
- 不开放通配 CORS。

## 2. 枚举

| 枚举 | 取值 |
|---|---|
| `Category` | `求职实习` `学业科研` `账单发票` `重要通知` `低优降噪` |
| `Urgency` | `high` `medium` `low` |
| `Workspace` | `live` `demo` |
| `AccountProvider` | `qq` `163` `school` `custom` |
| `SyncState` | `idle` `running` `succeeded` `failed` |
| `AIStatus` | `pending` `done` `failed` |
| `AISource` | `llm` `heuristic` `fixture` `manual` |
| `ParseSource` | `llm` `heuristic` |
| `LLMConfigSource` | `env` `file` `none` |
| `RuleField` | `from` `to` `subject` `body` `attachment_name` `has_attachment` `account_id` `amount` |
| `RuleOperator` | `contains` `not_contains` `equals` `starts_with` `ends_with` `regex` `gt` `gte` `lt` `lte` |
| `ConditionLogic` | `all` `any` |
| `ChatRole` | `user` `assistant` |
| `FinishReason` | `stop` `awaiting_approval` `max_steps` `error` |
| `McpTransport` | `stdio` `http` `sse` |
| `McpServerState` | `connected` `connecting` `disabled` `error` |
| `ApprovalStatus` | `pending` `approved` `rejected` `executed` `failed` |
| `ApprovalOrigin` | `agent` `rule` `manual` |

### 2.1 嵌套对象

这些模型只作为其他请求/响应的组成部分出现。

| 模型 | 字段 | 约束 |
|---|---|---|
| `ErrorBody` | `code` `message` `details` | 见 §1.4 |
| `ActionLink` | `label` `url` | `label` 1–100；`url` 仅 `http` `https` `mailto` |
| `Money` | `value` `currency` | `value` ≥ 0；`currency` 三位大写字母 |
| `AIExtraction` | `category` `summary` `urgency` `ddl` `action_links` `amount` `needs_reply` | 7 个字段全部必填；见 `SPEC.md` §5 |
| `EmailAddress` | `name` `address` | `name` 可为空串 |
| `AttachmentMeta` | `id` `filename` `content_type` `size` | `size` 为字节数 |
| `EmailSummary` | `id` `account_id` `subject` `sender` `date` `snippet` `is_read` `has_attachments` `ai_status` `ai` | `snippet` ≤ 200；`ai_status = done` 当且仅当 `ai` 非 `null` |
| `CategoryStat` | `category` `total` `unread` `high_urgency` | |
| `ClassifyFailure` | `email_id` `error` | |
| `ParsedRule` | `name` `conditions` `overrides` `mcp_actions` | `name` 1–60；覆盖与动作至少一项；动作 ≤ 5 |
| `RuleConditionGroup` | `logic` `items` | 条件 1–10 个 |
| `RuleCondition` | `field` `op` `value` | 组合限制见 `SPEC.md` §6.2 |
| `RuleOverrides` | `category` `urgency` `needs_reply` | `null` = 不覆盖 |
| `McpActionSuggestion` | `server` `tool` `arguments` `reason` | `arguments` 支持占位符（`SPEC.md` §6.4） |
| `ToolResultPayload` | `text` `structured` | 工具返回文本；能解析为 JSON 对象时放入 `structured` |
| `ChatContext` | `account_id` `email_ids` | `email_ids` ≤ 20 |
| `ChatSession` | `id` `title` `created_at` `updated_at` | |
| `ChatMessage` | `id` `session_id` `role` `content` `events` `created_at` | |
| `StdioServerConfig` | `transport` `enabled` `description` `command` `args` `env` `cwd` `auto_approve` `timeout_seconds` | `transport = stdio`；`timeout_seconds` 1–600 |
| `HttpServerConfig` | `transport` `enabled` `description` `url` `headers` `auto_approve` `timeout_seconds` | `transport = http` 或 `sse` |
| `McpTool` | `server` `name` `description` `input_schema` `requires_approval` | |

## 3. 系统与设置

### `GET /api/health`

```json Health
{
  "status": "ok",
  "version": "0.1.0",
  "contract_version": "1.5.0",
  "workspace": "live",
  "llm_configured": false
}
```

### `GET /api/settings/llm`

API Key 永不回传，只给 `api_key_set`。`configured` 为真当且仅当 `base_url`、`model`、API Key 三者齐备。任一字段来自环境变量时 `source = env`。

```json LLMSettings
{
  "base_url": "https://llm.example.com/v1",
  "model": "example-model",
  "api_key_set": true,
  "configured": true,
  "source": "file",
  "send_attachment_text": false
}
```

### `PUT /api/settings/llm`

整体替换；例外：`api_key` 为 `null` 或省略表示保留原值，空字符串表示清除。环境变量仍优先生效。响应 `LLMSettings`。

配置来源：环境变量 `MAILAGENT_LLM_BASE_URL`、`MAILAGENT_LLM_API_KEY`、`MAILAGENT_LLM_MODEL`（可选 `MAILAGENT_LLM_TIMEOUT` 秒）逐项优先于配置文件 `<DATA_DIR>\settings.json`。文件里的 `api_key_dpapi` 是 DPAPI 密文；手写在文件里的明文 `api_key` 会在首次读取后自动加密改写。

```json LLMSettingsUpdate
{
  "base_url": "http://127.0.0.1:11434/v1",
  "model": "qwen2.5:7b",
  "api_key": "ollama",
  "send_attachment_text": false
}
```

### `POST /api/settings/llm/models`

获取服务商提供的可用模型，供界面让用户挑选而不必手敲模型 ID。**不保存任何设置。** 后端以 `GET {base_url}/models` 查询（兼容 OpenAI 协议的 `{"data": [...]}`，也接受 `models` 键或纯数组），不跟随重定向，超时 15 秒。

- `base_url` 省略则用已保存的；`api_key` 省略或为空串则沿用已保存的 Key，**但仅当 `base_url` 与已保存的一致**——地址已改而没有重新填 Key 时返回 `LLM_NOT_CONFIGURED`，避免把旧服务商的 Key 发给新地址。
- 回环地址（本机 Ollama 等）可不带 Key；其他地址必须有 Key。
- 返回按 `id` 不区分大小写排序、去重，最多 1000 项；服务端返回空列表时 `items` 为空数组。
- 错误：`LLM_NOT_CONFIGURED`（缺 Base URL / Key，或地址变更后未重填 Key）；`LLM_REQUEST_FAILED`（连接失败、超时、鉴权失败、服务商没有 `/models` 接口、返回格式无法识别）。错误消息不含 Key。

```json LLMModelsRequest
{
  "base_url": "https://llm.example.com/v1",
  "api_key": "sk-typed-in-the-dialog"
}
```

```json LLMModelList
{
  "items": [
    { "id": "example-model", "owned_by": "example" },
    { "id": "example-model-mini", "owned_by": null }
  ]
}
```

### `POST /api/settings/llm/test`

检测模型**会不会发起工具调用**。Agent 读邮件、用 MCP 工具都靠 tool call；有些中转端点或模型会忽略 `tools`、只当聊天回复，此时 Agent 会说“没有工具”。**不保存任何设置。**

后端用一个假工具（`mail_tools__search_emails`）向 `{base_url}/chat/completions` 发一次最小的流式请求：先带 `tool_choice: "required"`，端点返回 400 时退回不带 `tool_choice` 再试一次；一看到工具调用就中止。模型已说了约 400 字仍没调用，也中止并判定不支持。超时 40 秒。

- `base_url` / `api_key` 的解析规则与 `POST /api/settings/llm/models` 相同（Key 只在 `base_url` 未改动时沿用已保存的）；`model` 省略则用已保存的模型。
- `tool_calls_supported = false` 时 `reply_excerpt` 是模型实际回复的开头（至多 200 字），供用户判断原因；为 `true` 时为 `null`。
- 能收到模型的回复才算检测成功（HTTP 200）；连不上、超时、鉴权失败、模型不存在等返回 `LLM_REQUEST_FAILED`；缺 Base URL / Key / 模型名返回 `LLM_NOT_CONFIGURED`。错误消息不含 Key。

```json LLMTestRequest
{
  "base_url": "https://llm.example.com/v1",
  "api_key": "sk-typed-in-the-dialog",
  "model": "example-model"
}
```

```json LLMTestResult
{
  "model": "example-model",
  "tool_calls_supported": false,
  "latency_ms": 1840,
  "reply_excerpt": "我暂时无法读取你的邮箱，请先开启扩展程序……"
}
```

## 4. 账号管理

当前接口只作用于当前工作区。

### `GET /api/accounts`

```json AccountList
{
  "items": [
    {
      "id": "acc_01",
      "email": "your_account@qq.com",
      "display_name": "我的 QQ 邮箱",
      "provider": "qq",
      "imap_host": "imap.qq.com",
      "imap_port": 993,
      "use_ssl": true,
      "username": "your_account@qq.com",
      "is_demo": false,
      "created_at": "2026-12-05T10:00:00+08:00",
      "last_synced_at": null,
      "sync_state": "idle",
      "email_count": 0,
      "unread_count": 0
    }
  ]
}
```

### `POST /api/accounts`

`provider` 预设（`imap_host`/`imap_port` 省略时套用）：

| provider | host | port | 备注 |
|---|---|---|---|
| `qq` | `imap.qq.com` | 993 | 使用授权码 |
| `163` | `imap.163.com` | 993 | 使用授权码；登录后须发送 IMAP `ID` 命令，否则报 `Unsafe Login` |
| `school` / `custom` | 必填 | 默认 993 | |

`username` 缺省等于 `email`；`display_name` 缺省等于 `email`。`verify_connection = true` 时先试登录，失败则不落库。响应 `201 Account`。

错误：`ACCOUNT_ALREADY_EXISTS`、`IMAP_AUTH_FAILED`、`IMAP_CONNECTION_FAILED`、`WORKSPACE_IS_DEMO`。

```json AccountCreate
{
  "email": "your_account@qq.com",
  "display_name": "我的 QQ 邮箱",
  "provider": "qq",
  "auth_secret": "<IMAP 授权码>",
  "imap_host": null,
  "imap_port": null,
  "use_ssl": true,
  "username": null,
  "verify_connection": true
}
```

### `GET /api/accounts/{account_id}`

错误：`ACCOUNT_NOT_FOUND`。

```json Account
{
  "id": "acc_01",
  "email": "your_account@qq.com",
  "display_name": "我的 QQ 邮箱",
  "provider": "qq",
  "imap_host": "imap.qq.com",
  "imap_port": 993,
  "use_ssl": true,
  "username": "your_account@qq.com",
  "is_demo": false,
  "created_at": "2026-12-05T10:00:00+08:00",
  "last_synced_at": "2026-12-05T10:05:00+08:00",
  "sync_state": "succeeded",
  "email_count": 42,
  "unread_count": 7
}
```

### `DELETE /api/accounts/{account_id}`

删除账号及其本地邮件、附件文件、AI 结果与凭证；已归档文件与日程保留。**不删除服务器上的邮件。** 响应 `204`。错误：`ACCOUNT_NOT_FOUND`、`SYNC_ALREADY_RUNNING`。

### `POST /api/accounts/{account_id}/sync`

后台异步同步，立即返回 `202 SyncStatus`。只读拉取：不得改变服务器端已读状态、不删除、不移动。`since = null` 时取最新 `limit` 封；按 `Message-ID` 去重。同步完成后对新邮件触发分类。

错误：`ACCOUNT_NOT_FOUND`、`SYNC_ALREADY_RUNNING`、`DEMO_ACCOUNT_NOT_SYNCABLE`。连接/认证失败体现在后续的 `SyncStatus.state = failed`。

```json SyncRequest
{
  "folder": "INBOX",
  "limit": 50,
  "since": "2026-11-01"
}
```

### `GET /api/accounts/{account_id}/sync`

最近一次同步状态；从未同步时 `state = idle`。前端轮询间隔建议 1–2 秒。错误：`ACCOUNT_NOT_FOUND`。

```json SyncStatus
{
  "account_id": "acc_01",
  "state": "running",
  "fetched": 12,
  "new": 5,
  "started_at": "2026-12-05T10:04:30+08:00",
  "finished_at": null,
  "error": null
}
```

## 5. 邮件

### `GET /api/emails`

按 `date` 倒序。过滤条件之间为“与”。按 `category` / `urgency` / `needs_reply` 过滤时，未分类邮件不匹配。

| 查询参数（`EmailListQuery`） | 类型 | 默认 |
|---|---|---|
| `account_id` | string | — |
| `category` | `Category` | — |
| `urgency` | `Urgency` | — |
| `needs_reply` | bool | — |
| `is_read` | bool | — |
| `q` | string ≤ 200，匹配主题/发件人/正文 | — |
| `page` | int ≥ 1 | 1 |
| `page_size` | int 1–100 | 30 |

```json EmailList
{
  "items": [
    {
      "id": "eml_01",
      "account_id": "acc_01",
      "subject": "【星河科技】后端实习一面邀请",
      "sender": { "name": "星河科技 HR", "address": "hr@xinghe.example" },
      "date": "2026-12-05T09:12:00+08:00",
      "snippet": "同学你好，诚邀你参加后端开发实习岗位的第一轮面试……",
      "is_read": false,
      "has_attachments": true,
      "ai_status": "done",
      "ai": {
        "category": "求职实习",
        "summary": "星河科技邀请参加后端实习一面，需回复确认时间。",
        "urgency": "high",
        "ddl": "2026-12-07T14:00:00+08:00",
        "action_links": [{ "label": "确认面试时间", "url": "https://hr.example/confirm" }],
        "amount": null,
        "needs_reply": true
      }
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 30
}
```

### `GET /api/emails/{email_id}`

读取不改变 `is_read`（由前端显式 `PATCH`）。错误：`EMAIL_NOT_FOUND`。

```json EmailDetail
{
  "id": "eml_02",
  "account_id": "acc_01",
  "subject": "12 月云服务账单已出",
  "sender": { "name": "示例云", "address": "billing@cloud.example" },
  "date": "2026-12-04T18:00:00+08:00",
  "snippet": "您本月账单金额为 ¥128.50……",
  "is_read": true,
  "has_attachments": true,
  "ai_status": "done",
  "ai": {
    "category": "账单发票",
    "summary": "示例云 12 月账单 128.50 元，需在期限前支付。",
    "urgency": "medium",
    "ddl": "2026-12-15T23:59:00+08:00",
    "action_links": [{ "label": "去支付", "url": "https://cloud.example/pay" }],
    "amount": { "value": 128.5, "currency": "CNY" },
    "needs_reply": false
  },
  "message_id": "<20261204.1800@cloud.example>",
  "folder": "INBOX",
  "to": [{ "name": "", "address": "your_account@qq.com" }],
  "cc": [],
  "body_text": "您本月账单金额为 ¥128.50，请于 12 月 15 日前支付。",
  "body_html": null,
  "attachments": [
    { "id": "att_01", "filename": "invoice-202612.pdf", "content_type": "application/pdf", "size": 48213 }
  ],
  "ai_source": "llm",
  "ai_error": null,
  "classified_at": "2026-12-04T18:00:20+08:00",
  "matched_rule_ids": []
}
```

### `PATCH /api/emails/{email_id}`

字段为 `null` 或省略表示不改，至少提供一项。修改 `category` / `urgency` / `needs_reply` 会把 `ai_source` 置为 `manual`。`is_read` 只改本地。响应 `EmailDetail`。

错误：`EMAIL_NOT_FOUND`、`EMAIL_NOT_CLASSIFIED`。

```json EmailUpdate
{
  "is_read": true,
  "category": "学业科研",
  "urgency": null,
  "needs_reply": null
}
```

### `GET /api/emails/{email_id}/attachments/{attachment_id}`

返回附件原始字节。响应头：`Content-Type`（存储值）、`Content-Disposition: attachment; filename*=UTF-8''<编码文件名>`、`X-Content-Type-Options: nosniff`。一律作为下载，不内联渲染。

错误：`EMAIL_NOT_FOUND`、`ATTACHMENT_NOT_FOUND`（含附件不属于该邮件）。

### `GET /api/categories`

左栏计数。查询参数（`CategoryStatsQuery`）：`account_id`（可选）。`items` 固定 5 项并按 §2 顺序；`total` 含未分类邮件。

```json CategoryStats
{
  "items": [
    { "category": "求职实习", "total": 4, "unread": 2, "high_urgency": 2 },
    { "category": "学业科研", "total": 4, "unread": 1, "high_urgency": 1 },
    { "category": "账单发票", "total": 4, "unread": 1, "high_urgency": 0 },
    { "category": "重要通知", "total": 4, "unread": 2, "high_urgency": 1 },
    { "category": "低优降噪", "total": 4, "unread": 3, "high_urgency": 0 }
  ],
  "total": 20,
  "unread": 9,
  "unclassified": 0
}
```

## 6. 演示模式

语义见 `SPEC.md` §10。`data_dir` 与 `removed_paths` 便于用户确认数据位置，`removed_paths` 相对 `data_dir`。

### `GET /api/demo/status`

`imported_count` 是演示工作区现有邮件数（无论当前在哪个工作区）。

```json DemoStatus
{
  "workspace": "live",
  "imported_count": 0,
  "expected_count": 20,
  "data_dir": "C:\\Users\\you\\AppData\\Local\\MailAgentHub"
}
```

### `POST /api/demo/import`

切换到 `demo` 工作区并导入 20 封 `.eml`；已存在的跳过。同步执行，分类完成后返回。`classification` 在分类流水线未接入时为 `null`。错误：`DEMO_FIXTURES_MISSING`。

```json DemoImportResponse
{
  "workspace": "demo",
  "imported": 20,
  "skipped": 0,
  "account_ids": ["acc_demo_qq", "acc_demo_163", "acc_demo_school"],
  "classification": {
    "processed": 20,
    "succeeded": 20,
    "failed": 0,
    "skipped": 0,
    "approvals_created": 0,
    "failures": []
  }
}
```

### `POST /api/demo/reset`

清空演示数据库、附件、归档、日程与草稿目录后重新导入 20 封演示邮件；不触碰 `live`，不切换工作区。幂等（重复调用结果一致）。`deleted_*` 为清空前的数量。错误：`DEMO_FIXTURES_MISSING`（此时不删除任何数据）。

```json DemoResetResponse
{
  "workspace": "demo",
  "deleted_emails": 20,
  "deleted_approvals": 3,
  "removed_paths": ["demo\\mailagent.db", "demo\\attachments", "demo\\archive", "demo\\calendar", "demo\\drafts"]
}
```

### `POST /api/demo/exit`

切回 `live`，返回 `DemoStatus`。幂等。

## 7. AI 分类与自然语言规则

### `POST /api/emails/{email_id}/classify`

同步重新分类单封邮件，返回 `EmailDetail`。`force = false` 时已 `done` 的邮件原样返回。错误：`EMAIL_NOT_FOUND`、`LLM_REQUEST_FAILED`（仅当兜底链也失败）。

```json ClassifyOneRequest
{ "force": true }
```

### `POST /api/classify`

`email_ids = null` 表示范围内全部邮件（可用 `account_id` 限定，账号不存在返回 `ACCOUNT_NOT_FOUND`）。`force = false` 时跳过已 `done` 的邮件；`force = true` 时重新分类（含 `manual`）。不存在的 ID 记入 `failures`。

```json ClassifyRequest
{
  "email_ids": null,
  "account_id": null,
  "force": false
}
```

```json ClassifyResponse
{
  "processed": 20,
  "succeeded": 19,
  "failed": 1,
  "skipped": 0,
  "approvals_created": 3,
  "failures": [{ "email_id": "eml_07", "error": "正文解码失败" }]
}
```

`processed = succeeded + failed`，`skipped` 不计入。

### `POST /api/rules/parse`

只解析预览，不保存。错误：`RULE_PARSE_FAILED`。

```json RuleParseRequest
{ "natural_text": "主题里带“面试”、发件人含 hr 的邮件，归到求职实习并标为高紧急，帮我建一个日程提醒" }
```

```json RuleParseResponse
{
  "natural_text": "主题里带“面试”、发件人含 hr 的邮件，归到求职实习并标为高紧急，帮我建一个日程提醒",
  "parsed": {
    "name": "面试邀约置顶并建日程",
    "conditions": {
      "logic": "all",
      "items": [
        { "field": "subject", "op": "contains", "value": "面试" },
        { "field": "from", "op": "contains", "value": "hr" }
      ]
    },
    "overrides": { "category": "求职实习", "urgency": "high", "needs_reply": null },
    "mcp_actions": [
      {
        "server": "calendar_ics",
        "tool": "create_event",
        "arguments": { "title": "面试：{{email.subject}}", "start": "{{ai.ddl}}", "email_id": "{{email.id}}" },
        "reason": "把面试时间写入日程"
      }
    ]
  },
  "source": "llm",
  "warnings": []
}
```

### `GET /api/rules`

按执行顺序返回。

```json RuleList
{
  "items": [
    {
      "id": "rule_01",
      "natural_text": "金额超过 500 的账单标为高紧急",
      "parsed": {
        "name": "大额账单",
        "conditions": { "logic": "all", "items": [{ "field": "amount", "op": "gt", "value": 500 }] },
        "overrides": { "category": "账单发票", "urgency": "high", "needs_reply": null },
        "mcp_actions": []
      },
      "enabled": true,
      "priority": 100,
      "created_at": "2026-12-05T10:00:00+08:00",
      "updated_at": "2026-12-05T10:00:00+08:00"
    }
  ]
}
```

### `POST /api/rules`

`parsed = null` 时服务端解析 `natural_text`；前端可提交预览后编辑过的 `parsed`。响应 `201 Rule`。错误：`RULE_PARSE_FAILED`。规则的 `mcp_actions` 不能引用内置的草稿/发信工具（`server = mail_actions`），否则 `VALIDATION_ERROR`（`PATCH` 同）。

```json RuleCreate
{
  "natural_text": "带附件的课程邮件帮我归档",
  "parsed": {
    "name": "课程附件归档",
    "conditions": {
      "logic": "all",
      "items": [
        { "field": "subject", "op": "contains", "value": "课程" },
        { "field": "has_attachment", "op": "equals", "value": true }
      ]
    },
    "overrides": { "category": "学业科研", "urgency": null, "needs_reply": null },
    "mcp_actions": [
      {
        "server": "file_archiver",
        "tool": "archive_attachments",
        "arguments": { "email_id": "{{email.id}}" },
        "reason": "归档课程附件"
      }
    ]
  },
  "enabled": true,
  "priority": 100
}
```

### `GET /api/rules/{rule_id}`

错误：`RULE_NOT_FOUND`。

```json Rule
{
  "id": "rule_02",
  "natural_text": "来自 promo.example 的邮件都当噪音",
  "parsed": {
    "name": "推广降噪",
    "conditions": { "logic": "any", "items": [{ "field": "from", "op": "contains", "value": "promo.example" }] },
    "overrides": { "category": "低优降噪", "urgency": "low", "needs_reply": false },
    "mcp_actions": []
  },
  "enabled": true,
  "priority": 50,
  "created_at": "2026-12-05T10:00:00+08:00",
  "updated_at": "2026-12-05T10:00:00+08:00"
}
```

### `PATCH /api/rules/{rule_id}`

至少提供一项。只给 `natural_text` 而不给 `parsed` 时重新解析。响应 `Rule`。错误：`RULE_NOT_FOUND`、`RULE_PARSE_FAILED`。

```json RuleUpdate
{
  "natural_text": null,
  "parsed": null,
  "enabled": false,
  "priority": null
}
```

### `DELETE /api/rules/{rule_id}`

响应 `204`；已产生的审批保留。错误：`RULE_NOT_FOUND`。

## 8. 内置 Agent 对话

### `POST /api/agent/chat`

`session_id = null` 时新建会话。`context` 把当前选中的账号/邮件交给 Agent。

开始流之前的错误按普通 JSON 返回：`SESSION_NOT_FOUND`、`EMAIL_NOT_FOUND`、`ACCOUNT_NOT_FOUND`、`LLM_NOT_CONFIGURED`。

Agent 可用的工具 = 已连接 MCP Server 的工具 + 宿主内置的写工具 `mail_actions.save_draft`（保存回复草稿）与 `mail_actions.send_reply`（发送回复，演示工作区不提供）。内置工具一律需要审批；收件人只能是原邮件的发件人/收件人/抄送，批准前参数已补全（`to`、`subject`），用户批准的就是将要发出的内容。`mail_actions` 不是 MCP Server：不出现在 `/api/mcp/*`，不能被规则或 `POST /api/approvals` 引用。

```json ChatRequest
{
  "session_id": null,
  "message": "帮我给这封面试邀请建个日程",
  "context": { "account_id": null, "email_ids": ["eml_01"] }
}
```

响应：`200`，`Content-Type: text/event-stream; charset=utf-8`，`Cache-Control: no-cache`。前端须用 `fetch` + `ReadableStream`（`EventSource` 不支持 POST）。

帧格式：

```text
event: <type>
data: <单行 JSON，内含同名 type 字段>

```

顺序规则：

1. 第一帧固定为 `session`，最后一帧固定为 `done`。
2. `seq` 从 0 起逐帧加 1。
3. 流中出错：发 `error`，随后 `done`（`finish_reason = error`）。
4. 直接执行的工具：`tool_call`（`requires_approval = false`）→ `tool_result`。
5. 需审批的工具：`tool_call`（`requires_approval = true`）→ `approval_required`，本流内**没有**对应的 `tool_result`。
6. `thinking`、`text` 为增量片段，按到达顺序拼接。
7. 空闲时每 15 秒发注释帧 `: ping`。客户端断开即取消生成，已创建的审批保留。

事件示例（`AgentEvent` 为按 `type` 区分的联合类型）：

```json SessionEvent
{ "type": "session", "session_id": "ses_01", "seq": 0, "message_id": "msg_02" }
```

```json ThinkingEvent
{ "type": "thinking", "session_id": "ses_01", "seq": 1, "delta": "先读取邮件内容，确认面试时间。" }
```

```json ToolCallEvent
{
  "type": "tool_call",
  "session_id": "ses_01",
  "seq": 2,
  "call_id": "call_01",
  "server": "mail_tools",
  "tool": "get_email",
  "arguments": { "email_id": "eml_01" },
  "requires_approval": false
}
```

```json ToolResultEvent
{
  "type": "tool_result",
  "session_id": "ses_01",
  "seq": 3,
  "call_id": "call_01",
  "ok": true,
  "result": { "text": "{\"email_id\": \"eml_01\"}", "structured": { "email_id": "eml_01" } },
  "error": null
}
```

```json ApprovalRequiredEvent
{
  "type": "approval_required",
  "session_id": "ses_01",
  "seq": 5,
  "call_id": "call_02",
  "approval": {
    "id": "apr_01",
    "status": "pending",
    "origin": "agent",
    "server": "calendar_ics",
    "tool": "create_event",
    "arguments": { "title": "星河科技一面", "start": "2026-12-07T14:00:00+08:00", "email_id": "eml_01" },
    "reason": "把面试时间写入日程",
    "session_id": "ses_01",
    "email_id": "eml_01",
    "rule_id": null,
    "result": null,
    "error": null,
    "note": null,
    "created_at": "2026-12-05T10:10:00+08:00",
    "decided_at": null,
    "executed_at": null
  }
}
```

```json TextEvent
{ "type": "text", "session_id": "ses_01", "seq": 6, "delta": "日程已准备好，请在右侧审批卡片中批准。" }
```

```json ErrorEvent
{
  "type": "error",
  "session_id": "ses_01",
  "seq": 6,
  "error": { "code": "LLM_REQUEST_FAILED", "message": "LLM 请求超时", "details": null }
}
```

```json DoneEvent
{ "type": "done", "session_id": "ses_01", "seq": 7, "message_id": "msg_02", "finish_reason": "awaiting_approval" }
```

### `GET /api/agent/sessions`

按 `updated_at` 倒序。

```json ChatSessionList
{
  "items": [
    {
      "id": "ses_01",
      "title": "帮我给这封面试邀请建个日程",
      "created_at": "2026-12-05T10:09:00+08:00",
      "updated_at": "2026-12-05T10:10:00+08:00"
    }
  ]
}
```

### `GET /api/agent/sessions/{session_id}`

`events` 仅助手消息非空；持久化时可把相邻的 `thinking` / `text` 增量合并。错误：`SESSION_NOT_FOUND`。

```json ChatSessionDetail
{
  "id": "ses_01",
  "title": "帮我给这封面试邀请建个日程",
  "created_at": "2026-12-05T10:09:00+08:00",
  "updated_at": "2026-12-05T10:10:00+08:00",
  "messages": [
    {
      "id": "msg_01",
      "session_id": "ses_01",
      "role": "user",
      "content": "帮我给这封面试邀请建个日程",
      "events": [],
      "created_at": "2026-12-05T10:09:00+08:00"
    },
    {
      "id": "msg_02",
      "session_id": "ses_01",
      "role": "assistant",
      "content": "日程已准备好，请在右侧审批卡片中批准。",
      "events": [
        { "type": "text", "session_id": "ses_01", "seq": 6, "delta": "日程已准备好，请在右侧审批卡片中批准。" }
      ],
      "created_at": "2026-12-05T10:10:00+08:00"
    }
  ]
}
```

### `DELETE /api/agent/sessions/{session_id}`

删除会话与消息；审批记录保留（`session_id` 置 `null`）。响应 `204`。错误：`SESSION_NOT_FOUND`。

## 9. MCP Server 配置

配置全局生效（不分工作区）。Server 名 `mail_actions` 为内置保留名，出现在配置里返回 `MCP_CONFIG_INVALID`。

### `GET /api/mcp/config`

返回磁盘原文结构，变量占位符不展开。

```json McpConfig
{
  "version": 1,
  "mcpServers": {
    "file_archiver": {
      "transport": "stdio",
      "enabled": true,
      "description": "归档邮件附件",
      "command": "${PYTHON}",
      "args": ["-m", "mcp_servers.file_archiver"],
      "env": { "MAILAGENT_DATA_DIR": "${DATA_DIR}" },
      "cwd": "${APP_ROOT}",
      "auto_approve": ["list_archive"],
      "timeout_seconds": 60
    },
    "remote_example": {
      "transport": "http",
      "enabled": false,
      "description": "远程示例",
      "url": "http://127.0.0.1:8765/mcp",
      "headers": { "Authorization": "Bearer ${env:EXAMPLE_MCP_TOKEN}" },
      "auto_approve": [],
      "timeout_seconds": 60
    }
  }
}
```

### `PUT /api/mcp/config`

整体替换（请求与响应均为 `McpConfig`）：校验通过后原子写盘并按新配置重连。校验失败时原文件不变。错误：`MCP_CONFIG_INVALID`（结构不符时 `details.errors` 给出位置；本接口不返回 `VALIDATION_ERROR`）。

### `GET /api/mcp/servers`

```json McpServerList
{
  "items": [
    {
      "name": "calendar_ics",
      "transport": "stdio",
      "enabled": true,
      "description": "根据 DDL 生成 .ics 日程",
      "state": "connected",
      "error": null,
      "tool_count": 2
    }
  ]
}
```

### `PATCH /api/mcp/servers/{server_name}`

开关单个 Server，写回配置文件，返回切换后的 `McpServerStatus`。连接失败不是 HTTP 错误（`state = error`）。错误：`MCP_SERVER_NOT_FOUND`。

```json McpServerToggle
{ "enabled": false }
```

```json McpServerStatus
{
  "name": "calendar_ics",
  "transport": "stdio",
  "enabled": false,
  "description": "根据 DDL 生成 .ics 日程",
  "state": "disabled",
  "error": null,
  "tool_count": 0
}
```

### `GET /api/mcp/tools`

只列已连接 Server 的工具。查询参数（`McpToolListQuery`）：`server`（可选）。错误：`MCP_SERVER_NOT_FOUND`。

```json McpToolList
{
  "items": [
    {
      "server": "calendar_ics",
      "name": "create_event",
      "description": "根据 DDL 生成 .ics 日程文件",
      "input_schema": {
        "type": "object",
        "properties": { "title": { "type": "string" }, "start": { "type": "string" } },
        "required": ["title", "start"]
      },
      "requires_approval": true
    }
  ]
}
```

## 10. 审批动作流

状态机见 `SPEC.md` §9：`pending → approved → executed | failed`，`pending → rejected`。审批记录属于当前工作区。

### `GET /api/approvals`

按 `created_at` 倒序。`pending_count` 为当前工作区全部待审批数，不受过滤影响。

| 查询参数（`ApprovalListQuery`） | 类型 | 默认 |
|---|---|---|
| `status` | `ApprovalStatus` | — |
| `session_id` | string | — |
| `email_id` | string | — |
| `page` | int ≥ 1 | 1 |
| `page_size` | int 1–100 | 50 |

```json ApprovalList
{
  "items": [
    {
      "id": "apr_02",
      "status": "executed",
      "origin": "rule",
      "server": "file_archiver",
      "tool": "archive_attachments",
      "arguments": { "email_id": "eml_02" },
      "reason": "归档账单附件",
      "session_id": null,
      "email_id": "eml_02",
      "rule_id": "rule_03",
      "result": { "text": "已归档 1 个附件", "structured": null },
      "error": null,
      "note": null,
      "created_at": "2026-12-05T10:00:00+08:00",
      "decided_at": "2026-12-05T10:01:00+08:00",
      "executed_at": "2026-12-05T10:01:02+08:00"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 50,
  "pending_count": 0
}
```

### `POST /api/approvals`

用户在界面上手动发起动作（如邮件卡片的“生成日程”）。一律创建 `pending`（`origin = manual`），响应 `201 Approval`。错误：`MCP_SERVER_NOT_FOUND`、`MCP_TOOL_NOT_FOUND`、`MCP_SERVER_UNAVAILABLE`、`EMAIL_NOT_FOUND`。

```json ApprovalCreate
{
  "server": "file_archiver",
  "tool": "archive_attachments",
  "arguments": { "email_id": "eml_02" },
  "reason": "手动归档",
  "email_id": "eml_02"
}
```

### `GET /api/approvals/{approval_id}`

错误：`APPROVAL_NOT_FOUND`。

```json Approval
{
  "id": "apr_03",
  "status": "failed",
  "origin": "manual",
  "server": "file_archiver",
  "tool": "archive_attachments",
  "arguments": { "email_id": "eml_09" },
  "reason": "手动归档",
  "session_id": null,
  "email_id": "eml_09",
  "rule_id": null,
  "result": null,
  "error": "该邮件没有附件",
  "note": null,
  "created_at": "2026-12-05T10:20:00+08:00",
  "decided_at": "2026-12-05T10:20:05+08:00",
  "executed_at": "2026-12-05T10:20:06+08:00"
}
```

### `POST /api/approvals/{approval_id}/approve`

`pending → approved`，随即同步执行，返回终态 `Approval`（`executed` 或 `failed`）。

错误：`APPROVAL_NOT_FOUND`、`APPROVAL_INVALID_STATE`（非 `pending`）、`MCP_SERVER_NOT_FOUND` / `MCP_SERVER_UNAVAILABLE`（记录保持 `pending`）。

```json ApprovalDecision
{ "note": "时间确认无误" }
```

### `POST /api/approvals/{approval_id}/reject`

`pending → rejected`，不执行任何工具。请求体 `ApprovalDecision`（`note` 记录拒绝原因），返回 `Approval`。错误：`APPROVAL_NOT_FOUND`、`APPROVAL_INVALID_STATE`。

`server = mail_actions`（内置草稿/发信工具）的审批只会由内置 Agent 生成，其参数在生成时已校验；其他来源的同类记录批准后一律 `failed`。


### `POST /api/approvals/{approval_id}/artifacts/open`

无请求体。读取当前工作区的已执行审批结果，由 Windows 资源管理器打开 `file_archiver.archive_attachments` 返回的归档目录，或由默认应用打开 `calendar_ics.create_event` 返回的 `.ics` 文件。服务端只接受对应工作区 `archive` 或 `calendar` 的直接子项，拒绝重解析点和备用数据流。成功返回 204，不改变审批记录。

可能返回 `APPROVAL_NOT_FOUND`、`APPROVAL_INVALID_STATE`、`ARTIFACT_NOT_FOUND`、`ARTIFACT_OPEN_FAILED`。

## 11. 回复草稿与发信

语义见 `SPEC.md` §13。草稿是工作区 `drafts\` 下的 `.eml` 文件；发信只由用户在界面显式发起（或批准内置 Agent 的发信审批）。

### `GET /api/drafts`

按创建时间倒序。查询参数（`DraftListQuery`）：`sent`（默认 `false`；`true` 列出已发送）。

```json DraftList
{
  "items": [
    {
      "id": "drf_0123456789abcdef0123456789abcdef",
      "account_id": "acc_01",
      "email_id": "eml_01",
      "to": ["hr@example.com"],
      "cc": [],
      "subject": "Re: 面试邀请",
      "body": "您好，周一 14:00 可以参加。",
      "created_at": "2026-12-05T10:00:00+08:00",
      "sent": false,
      "path": "C:\\Users\\me\\AppData\\Local\\MailAgentHub\\live\\drafts\\drf_0123456789abcdef0123456789abcdef.eml"
    }
  ]
}
```

### `POST /api/drafts`

基于一封已入库的邮件保存回复草稿，响应 `201 Draft`。`to` 缺省为原发件人，`subject` 缺省为 `Re: 原主题`。错误：`EMAIL_NOT_FOUND`；正文为空白或地址含非法字符时 `VALIDATION_ERROR`。

```json DraftCreate
{
  "email_id": "eml_01",
  "body": "您好，周一 14:00 可以参加。",
  "subject": null,
  "to": null,
  "cc": []
}
```

### `GET /api/drafts/{draft_id}`

响应 `Draft`（示例见上，字段同 `DraftList` 的元素）。错误：`DRAFT_NOT_FOUND`。

### `DELETE /api/drafts/{draft_id}`

响应 `204`。错误：`DRAFT_NOT_FOUND`。

### `POST /api/drafts/{draft_id}/send`

用该邮件所属账号的授权码经 SMTP 发送，成功后草稿移入 `drafts\sent\`，返回 `sent = true` 的 `Draft`。发送失败时草稿保留。同一草稿并发发送只有一个会执行。

错误：`DRAFT_NOT_FOUND`、`DRAFT_ALREADY_SENT`（已发送或正在发送）、`WORKSPACE_IS_DEMO`（演示工作区只能存草稿）、`MAIL_SEND_FAILED`（认证失败、连接失败、账号没有凭证等；`message` 不含授权码）。
