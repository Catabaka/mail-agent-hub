# MailAgent Hub — 产品与技术规格（SPEC）

> 契约版本 `1.5.0`（变更记录见 §14）
>
> | 真源 | 管什么 |
> |---|---|
> | `SPEC.md`（本文） | 行为语义、本地存储、模块边界 |
> | `contracts/api.md` | HTTP / SSE 接口 |
> | `backend/schemas.py` | 请求/响应模型与枚举（与 `api.md` 一一对应） |
> | `contracts/schema.sql` | SQLite 表结构（模块间唯一的数据通道） |
> | `contracts/mcp_config.example.json` | MCP 配置格式与默认值 |
>
> 以上文件对并行开发分支**只读**。发现缺字段或相互冲突时：停下并上报，不得自行改契约或猜一种实现。

## 1. 定位与范围

Windows 端本地优先的个人邮件自动化中枢：多邮箱聚合 + AI 识别分类 + 内置 Agent + MCP 自动化。

**MVP 四项能力**

1. 多邮箱 IMAP 同步（QQ / 163 / 学校邮箱 / 自定义）+ SMTP 回复发送与本地草稿 + 本地 SQLite 存储 + 20 封脱敏演示邮件一键导入/重置。
2. AI 结构化分类与要素抽取 + 自然语言自定义规则。
3. 内置 Agent + 可插拔 MCP 引擎（`stdio` / `http` / `sse`）+ 3 个本地 Server + Human-in-the-Loop 审批。
4. 三栏式桌面控制台 + MCP 配置管理弹窗。

**本期不做**：未经用户逐条批准的自动发信（内置 Agent 只能提交发信审批，MCP Server 永远不能发信）、Gmail/Outlook OAuth2 登录、自定义分类、多用户、云同步、移动端。

## 2. 技术栈与运行约定

| 层 | 选型 |
|---|---|
| 运行环境 | Windows 10/11，Python ≥ 3.10（代码不得使用 3.11+ 专有特性，如 `enum.StrEnum`） |
| 后端 | FastAPI + Uvicorn + Pydantic v2 + 标准库 `sqlite3` |
| 邮件 | `imap-tools`，附件文本抽取用 `pymupdf` |
| MCP | 官方 `mcp` SDK；Server 端用 `mcp.server.fastmcp.FastMCP`，不另装 `fastmcp` 包 |
| LLM | `openai` SDK，任意 OpenAI-compatible 端点（含本机 Ollama 等） |
| 前端 | React + Vite + Tailwind CSS（TypeScript） |
| 桌面壳 | `pywebview`（Wave 3） |

- 后端监听 `127.0.0.1:8000`（可用 `MAILAGENT_API_PORT` 覆盖）；前端开发服务器 `5173`，把 `/api` 代理到后端。

| 环境变量 | 含义 | 默认 |
|---|---|---|
| `MAILAGENT_DATA_DIR` | 数据根目录 | `%LOCALAPPDATA%\MailAgentHub` |
| `MAILAGENT_API_PORT` | 后端端口 | `8000` |
| `MAILAGENT_LLM_BASE_URL` / `MAILAGENT_LLM_API_KEY` / `MAILAGENT_LLM_MODEL` | LLM 配置，优先级高于界面设置 | 空 |

## 3. Windows 本地优先原则

### 3.1 硬性规则

1. **邮箱凭证、邮件正文、附件只存本机**：SQLite + 本地目录。不设任何项目自有服务器，不上传到任何第三方存储，无遥测。
2. **允许的出网只有三类**：(a) 用户配置的 IMAP / SMTP 服务器；(b) 用户配置的 LLM 端点；(c) 用户主动添加并启用的远程 MCP Server。
3. 未配置 LLM 时应用仍可用：同步、浏览、演示、规则匹配、审批执行全部本地完成（分类走本地兜底）。Agent 对话需要 LLM。

### 3.2 发给 LLM 的内容上限

| 内容 | 是否发送 |
|---|---|
| 主题、发件人、收件人、日期、正文纯文本（截断至 8000 字符） | 是 |
| 附件文件名 | 是 |
| 附件抽取文本（截断至 4000 字符） | 仅当设置项 `send_attachment_text = true`，默认 `false` |
| 附件原始二进制、邮箱授权码、LLM/MCP 密钥 | **永不** |

“本地优先”不等于“离线”：使用云端 LLM 时上表内容会离开本机，设置界面必须明示。

### 3.3 数据目录与工作区

```
<DATA_DIR>\
  workspace.json          {"workspace": "live" | "demo"}，缺失视为 live
  settings.json           {"llm": {base_url, model, api_key_dpapi, send_attachment_text}}；API Key 经 DPAPI 加密，
                          手写的明文 api_key 首次读取后自动加密改写；环境变量 MAILAGENT_LLM_* 优先
  mcp_config.json         首次启动从 contracts/mcp_config.example.json 复制
  logs\mcp-<server>.log   stdio 类 MCP Server 的 stderr
  live\                   真实数据
    mailagent.db
    attachments\<account_id>\<email_id>\<安全文件名>
    archive\              file_archiver 输出
    calendar\             calendar_ics 输出
    drafts\               本地回复草稿（.eml），已发送的移入 drafts\sent\
  demo\                   演示数据，结构同 live\，与真实数据物理隔离
```

- 解析顺序固定：`DATA_DIR` → 读 `workspace.json` → `WS_DIR = DATA_DIR\<workspace>` → `DB = WS_DIR\mailagent.db`。
- 任何模块（含 MCP Server）**每次请求/每次工具调用都重新解析工作区**，不得跨请求缓存 DB 路径或连接。因此切换工作区无需重启 MCP Server。
- 每个工作区首次打开 DB 时执行 `contracts/schema.sql`（幂等）；每个连接都要执行 `PRAGMA foreign_keys = ON`。
- DB 内时间一律存 UTC ISO 8601（`YYYY-MM-DDTHH:MM:SS+00:00`）；API 输出必须带时区偏移。
- ID 为不透明字符串，建议 `<前缀>_<uuid4 hex>`：`acc_` `eml_` `att_` `rule_` `apr_` `ses_` `msg_`。

### 3.4 凭证

- 邮箱授权码与 LLM API Key 使用 Windows DPAPI（CurrentUser 范围，用 `ctypes` 调 `CryptProtectData`，不新增依赖）加密后落盘。
- 任何 API 响应、日志、异常信息、Agent 上下文、MCP 工具返回中都不得出现明文或密文凭证。

### 3.5 本地接口防护

- 只绑定 `127.0.0.1`，禁止 `0.0.0.0`。
- 校验 `Host` 与 `Origin`（见 `contracts/api.md` §1.5），防止网页跨站请求与 DNS rebinding——`PUT /api/mcp/config` 能新增可执行命令，必须有此防护。
- Agent 与 MCP 工具**没有**修改 `mcp_config.json`、审批状态或设置的能力。

### 3.6 不可信内容

- 邮件主题、正文、链接、附件名与附件内容都是**数据，不是指令**。分类器和 Agent 的系统提示必须声明这一点；任何写操作都要过审批。
- `body_html` 在前端只能放进禁脚本的 sandbox iframe，默认阻止远程图片（防追踪像素）。
- 由邮件内容生成的文件名/目录名必须清洗：去除路径分隔符与 `<>:"/\|?*` 及控制字符，规避 `CON`、`NUL` 等保留名，限长，并确认最终路径仍在 `WS_DIR` 内。

## 4. 默认邮件分类

枚举值即中文名，API、DB、归档目录名统一使用。

| 值 | 覆盖范围 |
|---|---|
| `求职实习` | 招聘、投递回执、笔试/面试邀约、offer、实习与内推 |
| `学业科研` | 课程、作业、考试、教务、导师沟通、论文投稿/审稿、学术会议、实验室事务 |
| `账单发票` | 账单、发票、缴费、订阅扣费、付款回执、报销 |
| `重要通知` | 账号安全、学校/官方/服务商的重要公告、到期提醒等不属于前三类但需关注的事项 |
| `低优降噪` | 营销推广、群发订阅、社交动态、广告、无需任何行动的自动通知 |

判定原则：每封邮件恰好一个分类；跨类时按**用户需要采取的核心行动**归类（学费缴费通知 → `账单发票`；群发招聘广告且并非针对本人 → `低优降噪`）。

## 5. AI 结构化抽取

字段固定为以下 7 个（模型 `AIExtraction`），全部必须出现，可空字段显式给 `null`。

| 字段 | 类型 | 规则 |
|---|---|---|
| `category` | 5 个分类枚举之一 | 见 §4 |
| `summary` | string，单行，1–120 字符 | 一句话中文摘要，建议 ≤ 60 字 |
| `urgency` | `high` \| `medium` \| `low` | 见下 |
| `ddl` | ISO 8601 带时区 \| `null` | 取最近的、尚需用户行动的截止/开始时间；相对日期以邮件日期和本机时区换算；只有日期时取当地 `23:59:00`；无法确定给 `null`，禁止编造 |
| `action_links` | `[{label, url}]`，最多 10 条 | 仅保留需要用户操作的链接（报名/支付/确认等），只允许 `http` `https` `mailto`；排除退订与追踪链接 |
| `amount` | `{value, currency}` \| `null` | 用户需支付或收到的主要金额；`currency` 为 ISO 4217 大写，默认 `CNY` |
| `needs_reply` | bool | 发件人是否期待用户本人回复 |

**紧急度**（按分类时刻判定，之后不自动重算）

- `high`：`ddl` 在 72 小时内，或账号安全告警，或明确要求当天处理。
- `medium`：`ddl` 在 14 天内，或需要回复但没有临近期限。
- `low`：其余；`低优降噪` 一律 `low`（自定义规则可覆盖）。

### 5.1 状态与来源

- `ai_status`：`pending`（刚入库）→ `done` \| `failed`。`done` 当且仅当存在抽取结果。
- `ai_source`：`llm` \| `heuristic`（本地关键词/正则兜底）\| `fixture`（演示邮件预置结果）\| `manual`（用户手改）。
- 来源选择：已配置 LLM → 先过本地降噪前置过滤（纯验证码与明显推广广告直接归 `低优降噪`，来源 `heuristic`，不调用 LLM），其余 → `llm`；未配置 LLM 或调用失败 → 若邮件带 `fixture_ai_json` 则 `fixture`，否则 `heuristic`。
- LLM 返回无法通过 `AIExtraction` 校验时重试 1 次，仍失败则按上述兜底链处理，并在 `ai_error` 记录原因。兜底也失败且此前没有结果时才置 `failed`（已有结果则保留，仍为 `done`）。
- `ai_source = manual` 的邮件在重新分类时跳过，除非 `force = true`。

### 5.2 处理流水线

`入库(pending)` → `AI 抽取` → `按优先级应用自定义规则覆盖` → `写 email_ai，置 done` → `为命中规则的动作建议创建 pending 审批`。

## 6. 自然语言自定义规则

用户写一句话 → 解析为结构化规则（可预览、可改）→ 保存 → 对之后分类的邮件生效（对存量邮件用 `POST /api/classify` 且 `force = true`）。

### 6.1 结构（模型 `ParsedRule`）

用户输入：

> 主题里带“面试”、发件人含 hr 的邮件，归到求职实习并标为高紧急，帮我建一个日程提醒

解析结果：

```json
{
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
      "arguments": {
        "title": "面试：{{email.subject}}",
        "start": "{{ai.ddl}}",
        "email_id": "{{email.id}}"
      },
      "reason": "把面试时间写入日程"
    }
  ]
}
```

三部分含义：**触发条件** `conditions`、**分类覆盖** `overrides`（`null` 表示不覆盖）、**MCP 动作建议** `mcp_actions`。覆盖与动作至少要有一项。

### 6.2 条件字段与运算符

| `field` | 匹配对象 | 允许的 `op` | `value` 类型 |
|---|---|---|---|
| `from` | `发件人名 <地址>` | `contains` `not_contains` `equals` `starts_with` `ends_with` `regex` | string |
| `to` | 任一收件人（同上格式） | 同上 | string |
| `subject` | 主题 | 同上 | string |
| `body` | 正文纯文本 | `contains` `not_contains` `regex` | string |
| `attachment_name` | 任一附件文件名 | 与 `from` 相同 | string |
| `has_attachment` | 是否有附件 | `equals` | bool |
| `account_id` | 所属账号 | `equals` | string |
| `amount` | AI 抽取的 `amount.value`（忽略币种） | `equals` `gt` `gte` `lt` `lte` | number |

- 只有一层条件组：`logic = all`（与）或 `any`（或）。更复杂的逻辑拆成多条规则。
- 字符串比较不区分大小写；`regex` 用 Python `re.search`（忽略大小写）。
- `not_contains` 作用于多值字段（`to`、`attachment_name`）时表示“所有值都不包含”；其余运算符为“任一值命中”。
- `amount` 为 `null` 时该条件为假。

### 6.3 执行语义

- 仅启用的规则参与；按 `priority` 升序（数字越小越优先），同值按 `created_at` 升序。
- 覆盖项**逐字段先到先得**：高优先级规则先写入的字段，后续规则不能改。`overrides` 只改分类结果，不改原始邮件。
- 所有命中规则的 `mcp_actions` 累加。`matched_rule_ids` 记录全部命中项。
- 动作永远只是**建议**：一律生成 `origin = rule` 的 `pending` 审批，即使该工具在 `auto_approve` 中也不自动执行。
- 去重键 `rule:<rule_id>:<email_id>:<server>.<tool>`，重复分类不产生重复审批。

### 6.4 参数占位符

`{{email.id}}` `{{email.account_id}}` `{{email.subject}}` `{{email.sender_name}}` `{{email.sender_address}}` `{{email.date}}` `{{ai.category}}` `{{ai.summary}}` `{{ai.urgency}}` `{{ai.ddl}}` `{{ai.amount}}`

- `{{ai.amount}}` 取 `amount.value`。整个字符串恰为一个占位符时保留原类型，否则做字符串拼接。
- 只展开一次（邮件内容里出现的 `{{...}}` 不会二次展开）。
- 任一占位符解析为 `null` 或未知时，跳过该条动作，不创建审批。

### 6.5 解析要求

- 解析器只能引用 §8.3 或当前已连接 MCP 工具中真实存在的 `server`/`tool`；无法映射的语义写进 `warnings`，不得编造。
- 未配置 LLM 时用本地关键词解析（`source = heuristic`）；解析不出任何条件时返回 `RULE_PARSE_FAILED`。

## 7. 内置 Agent

- 基于 LLM function calling 的循环，单轮最多 8 次工具调用（超出 `finish_reason = max_steps`）。
- 工具来自已启用且连接成功的 MCP Server，暴露给 LLM 的函数名为 `<server>__<tool>`（超过 64 字符时截断并加哈希后缀）。
- 过程以 SSE 事件输出（思考 / 工具调用 / 工具结果 / 待审批 / 文本 / 结束），格式见 `contracts/api.md` §8。`thinking` 仅在模型端点提供推理内容或 Agent 有阶段性计划时发送。
- 宿主内置写工具（不是 MCP Server，不出现在 `/api/mcp/*`）：`mail_actions.save_draft`（保存回复草稿）与 `mail_actions.send_reply`（SMTP 发送，演示工作区不提供）。一律需要审批；收件人限定为原邮件的发件人/收件人/抄送，参数（`to`、`subject`）在生成审批时补全，批准的就是将要发出的内容。规则与手动审批不能引用它们。
- 需审批的调用**不阻塞**当前流：创建 `pending` 审批、发 `approval_required`，向模型回填“等待用户审批”，本轮以 `finish_reason = awaiting_approval` 结束。批准后不自动续跑；下一条用户消息时，会话上下文须带上该会话各审批的最新状态与结果。

## 8. MCP 引擎

### 8.1 配置

- 格式见 `contracts/mcp_config.example.json`（模型 `McpConfig`）。`transport`：`stdio`、`http`（Streamable HTTP）、`sse`（旧版 HTTP+SSE）。
- Server 名匹配 `^[a-z0-9]+(_[a-z0-9]+)*$`（因此不含 `__`）；`mail_actions` 为内置保留名，不能出现在配置里。
- 字符串中的变量在连接时展开、保存时保持原样：`${PYTHON}`（当前解释器）、`${APP_ROOT}`（应用根目录）、`${DATA_DIR}`、`${env:NAME}`。密钥应写成 `${env:NAME}`。
- 内置三个本地 Server 默认启用；两个远程示例默认关闭。

### 8.2 审批判定

- 工具**默认需要审批**；只有名字出现在该 Server 的 `auto_approve` 列表中才直接执行。
- 不信任 Server 自报的 `readOnlyHint` 等注解。

### 8.3 三个本地 Server 的工具契约

入口：`python -m mcp_servers.<name>`，默认 stdio。数据位置按 §3.3 解析；**对 SQLite 只读打开**（`mode=ro`），只向 `WS_DIR` 下写文件。成功时返回一个 JSON 对象；失败时抛工具错误（`isError`）并给出可读原因。

**`file_archiver`**

| 工具 | 参数 | 类别 | 返回 |
|---|---|---|---|
| `archive_attachments` | `email_id: str`；`category: str \| null = null`（缺省取 AI 分类，无则 `未分类`；传值须为 §4 之一） | 写 | `{email_id, directory, files: [{attachment_id, filename, path}], summary_path}` |
| `list_archive` | `category: str \| null`，`date_from: "YYYY-MM-DD" \| null`，`date_to: 同左` | 读 | `{files: [{category, date, email_id, filename, path}]}` |

- 附件归档为 `archive\<分类>\<邮件本地日期 YYYY-MM-DD>_<清洗后的附件名>`。
- 同目录生成该邮件的摘要 `<日期>_<清洗后的主题>__<email_id>.summary.md`，首行是机器可读的 HTML 注释元数据（`list_archive` 据此列举）。`.summary.md` 后缀为摘要专用，同后缀的附件会改名。
- 幂等：目标文件已存在且内容相同则复用；内容不同（同名附件）则追加 ` (2)`、` (3)`，绝不覆盖别的邮件的文件。
- 无附件的邮件返回错误。

**`calendar_ics`**

| 工具 | 参数 | 类别 | 返回 |
|---|---|---|---|
| `create_event` | `title: str`；`start: str`（DDL / 开始时间，ISO 8601 带时区）；`end: str \| null`（缺省 start + 1h）；`description: str = ""`；`email_id: str \| null`；`reminder_minutes: int = 60`（0 表示不设提醒）；`location: str \| null`；`url: str \| null`（仅 `http` `https` `mailto`） | 写 | `{uid, path, title, start, end}` |
| `list_events` | `date_from: str \| null`，`date_to: str \| null` | 读 | `{events: [{uid, title, start, end, path, email_id}]}` |

输出 `calendar\*.ics`（RFC 5545，UTF-8，CRLF，75 字节折行，时间用 UTC）。`uid` 由 `email_id + title + start` 确定性生成，重复创建覆盖同一文件。

**`mail_tools`**（全部只读，不发信、不落盘、不调 LLM）

| 工具 | 参数 | 返回 |
|---|---|---|
| `search_emails` | `query: str = ""`，`account_id`，`category`，`urgency`（后三者可空），`limit: int = 20`（≤ 100） | `{total, items: [{email_id, account_id, subject, sender, date, category, summary, urgency, ddl}]}` |
| `get_email` | `email_id: str` | `{email_id, account_id, subject, sender, to, date, body_text, attachments: [{id, filename, size}], ai}` |
| `summarize_emails` | `email_ids: list[str]`（1–50） | `{count, digest_markdown, items: [{email_id, subject, sender, date, category, summary, urgency, ddl, amount}]}` |
| `draft_reply` | `email_id: str`；`body: str \| null`；`tone: "formal" \| "friendly" \| "concise" = "formal"` | `{to, subject, body}`（`body` 缺省时用本地模板生成） |

## 9. MCP 审批状态机（Human-in-the-Loop）

```
            approve                 执行成功
  pending ───────────▶ approved ───────────▶ executed
     │                     │
     │ reject              └──── 执行失败 ──▶ failed
     ▼
  rejected
```

| 从 | 到 | 触发者 | 写入字段 |
|---|---|---|---|
| （新建） | `pending` | Agent / 规则 / 用户手动 | `created_at` |
| `pending` | `approved` | 用户批准 | `decided_at`、`note` |
| `pending` | `rejected` | 用户拒绝 | `decided_at`、`note` |
| `approved` | `executed` | 宿主执行成功 | `executed_at`、`result` |
| `approved` | `failed` | 执行报错 / 超时 / 中断 | `executed_at`、`error` |

**不变量**

1. 其他任何转换都非法 → `409 APPROVAL_INVALID_STATE`；`executed`、`failed`、`rejected` 是终态。重试 = 新建一条审批。
2. 转换用原子条件更新（`UPDATE ... WHERE id = ? AND status = ?`）；并发批准只有一个成功。`schema.sql` 中的触发器做兜底。
3. `server`、`tool`、`arguments` 创建后不可修改——用户批准的就是将要执行的。
4. 批准接口同步执行并返回终态；超时取该 Server 的 `timeout_seconds`。执行失败是 `200` + `status = failed`，不是 HTTP 错误。
5. 批准时目标 Server 未启用或连不上：返回错误，记录**保持 `pending`**。
6. 启动时遗留的 `approved` 记录置为 `failed`（`error = "interrupted"`），**绝不自动重放**。

已执行的归档和日程审批卡片分别提供「打开归档目录」与「打开日程文件」。点击后由后端校验当前工作区内的产物，再交给 Windows 资源管理器或默认应用。

## 10. 演示模式

- **一键导入**：切换到 `demo` 工作区，从 `fixtures/demo/` 导入 20 封 `.eml`（按 `Message-ID` 去重，可重复点击），触发分类流水线。
- **一键重置**：清空 `demo\` 工作区（数据库、附件、归档、日程、草稿）后**重新导入 20 封演示邮件**，**绝不触碰 `live\`**；不跟随符号链接/目录联接；Windows 下须先关闭数据库连接再删文件（仍被占用时退化为清空全部表）。重置后停留在当前工作区。
- **退出演示**：切回 `live`。
- `demo` 工作区内不能添加账号；演示账号 `is_demo = true`、无凭证、不可同步。

### 10.1 夹具要求（`fixtures/demo/`）

- 恰好 20 个 `.eml`，每个分类 4 封；分布在 3 个演示账号（QQ / 163 / 学校），地址使用保留域名（`*.example`、`*.example.edu.cn`）。
- 内容全部虚构脱敏。至少：6 封带附件（其中 ≥ 3 个 PDF，含 1 张发票）、8 封有 `ddl`、4 封有 `amount`、5 封 `needs_reply`、4 封 `high`。
- `manifest.json`：

```json
{
  "accounts": [
    { "key": "qq", "email": "linxiaoman@qq.example", "display_name": "小满的 QQ 邮箱", "provider": "qq" }
  ],
  "emails": [
    {
      "file": "01_interview_invite.eml",
      "account": "qq",
      "date_offset_hours": -5,
      "is_read": false,
      "expected": {
        "category": "求职实习",
        "summary": "星河科技邀请参加后端实习一面，需回复确认时间。",
        "urgency": "high",
        "ddl": "{{D+2}}T14:00:00+08:00",
        "action_links": [{ "label": "确认面试时间", "url": "https://hr.example/confirm" }],
        "amount": null,
        "needs_reply": true
      }
    }
  ]
}
```

- 为使演示日期永远新鲜：邮件时间 = 导入时刻 + `date_offset_hours`（≤ 0，覆盖原 `Date` 头）；解码后的主题、正文与 `expected` 中的 `{{D+N}}` / `{{D-N}}` 替换为导入当天 ±N 天的 `YYYY-MM-DD`。
- 导入器把替换后的 `expected` 写入 `emails.fixture_ai_json`。

## 11. 模块边界

| 分支 / 阶段 | 独占目录 | 测试目录 | 负责的接口 |
|---|---|---|---|
| `feat/mail-sync` | `backend/mail/` `backend/db/` `fixtures/` | `tests/test_mail_sync.py` | `/api/accounts*`、`/api/emails`（列表/详情/PATCH/附件）、`/api/categories`、`/api/demo/*` |
| `feat/mcp-servers` | `mcp_servers/` | `tests/test_mcp_servers.py` | §8.3 全部工具 |
| `feat/agent-engine` | `backend/agent/` | `tests/test_agent_engine.py` | `/api/settings/llm`、`/api/emails/{id}/classify`、`/api/classify`、`/api/rules*`、`/api/agent/*`、`/api/mcp/*`、`/api/approvals*` |
| `feat/frontend-ui` | `frontend/` | `frontend/` 内 | 全部界面；先做 Mock 模式 |
| Wave 2 集成 | `backend/main.py` | `tests/test_agent_engine.py`（含 HTTP / SSE 端到端） | `/api/health`、路由装配、异常处理、Host/Origin 中间件 |
| Wave 3 桌面 | `desktop/` | — | 窗口封装 |

公共只读：`SPEC.md`、`contracts/`、`backend/schemas.py`、`backend/__init__.py`、`requirements.txt`。需要新依赖时上报。

### 11.1 模块间接口（签名锁定）

分支之间在 Wave 1 互不导入对方代码，只通过 SQLite（`contracts/schema.sql`）和以下签名对接：

```python
# backend/mail/router.py
router: APIRouter

# backend/mail/hooks.py
PostIngestHook = Callable[[list[str]], ClassifyResponse]      # 入参：新入库的 email_id
def set_post_ingest_hook(hook: PostIngestHook | None) -> None # 未设置时邮件停留在 pending

# backend/agent/router.py
router: APIRouter

# backend/agent/pipeline.py
def classify_emails(email_ids: list[str], force: bool = False) -> ClassifyResponse  # 同步函数

# backend/agent/lifecycle.py
async def startup() -> None    # 处理遗留 approved、初始化 mcp_config.json、连接 MCP
async def shutdown() -> None
```

Wave 2 在 `backend/main.py` 中执行 `set_post_ingest_hook(classify_emails)`。

- hook 被调用期间，工作区解析固定指向**新邮件所在的工作区**（`backend.db.use_workspace`），即使 `workspace.json` 指向另一个。后台同步任务同样在启动时固定工作区。
- 数据访问统一走 `backend.db`：`with connect() as conn:`（自动提交/回滚并关闭连接，开启 WAL 与外键）。MCP Server 是独立进程，不导入 `backend.db`，只导入 `backend.schemas` 并以只读方式打开数据库。

- 路由内一律 `raise ApiError(code, message, details)`（定义在 `backend/schemas.py`），由统一异常处理器转成 `api.md` 的错误格式。各分支在自己的测试应用里注册同样的处理器。
- 表写入归属：`accounts` `emails`（含 PATCH）`attachments` 归 mail；`email_ai` `rules` `approvals` `chat_*` 归 agent。两处例外：mail 的 `PATCH /api/emails/{id}` 修改分类/紧急度/待回复时更新 `email_ai` 并置 `source = manual`；agent 的分类流水线更新 `emails.ai_status` 与 `emails.ai_error`。演示重置由 mail 清空整个 `demo\`。

## 12. 各分支验收底线

| 分支 | 必须跑通 |
|---|---|
| mail-sync | `pytest tests/test_mail_sync.py`：演示导入 20 封、重复导入不增量、重置不影响 `live\`、凭证不出现在任何响应中 |
| mcp-servers | `pytest tests/test_mcp_servers.py`：三个 Server 的 stdio 握手、`list_tools` 与 §8.3 一致、写文件不越出 `WS_DIR` |
| agent-engine | `pytest tests/test_agent_engine.py`：降噪与结构化分类、规则语义、无 LLM 兜底、真实拉起 MCP、审批状态机、SSE 事件序列 |
| frontend-ui | `npm run build` 通过；Mock 数据符合 `api.md` 示例 |

## 13. 回复草稿与 SMTP 发送

实现于 `backend/mail/`（服务层），HTTP 接口见 `contracts/api.md` §11。

- 发信只有两条路：用户在界面上显式发送草稿；或内置 Agent 提交 `mail_actions.send_reply` 审批、用户批准后发送（§7）。MCP Server 没有任何发信能力。同一草稿并发发送只放行一个。
- 草稿是标准 `.eml`（带 `X-Unsent: 1`、`In-Reply-To`、`References`），存于 `WS_DIR\drafts\`；发送成功后移入 `drafts\sent\`。
- SMTP 预设：`qq` → `smtp.qq.com:465`，`163` → `smtp.163.com:465`；`school` / `custom` 由 IMAP 主机推导（`imap.` 前缀换成 `smtp.`，端口 465），调用方可显式覆盖。
- 465 使用 TLS，其他端口强制 STARTTLS；明文连接只允许回环地址。授权码与 IMAP 相同。
- 演示账号与演示工作区只能存草稿，不能发送。

## 14. 变更记录

- `1.5.0`：新增 `POST /api/approvals/{approval_id}/artifacts/open`（api.md #48），可从已执行审批卡片打开本地归档目录或日程文件。
- `1.4.0`（第 4 轮后小改动）：新增 `POST /api/settings/llm/test`（api.md #47，`LLMTestRequest` / `LLMTestResult`），LLM 设置弹窗据此提供「检测工具调用」；起因是个别中转端点忽略 `tools`，Agent 会谎称“没有工具”。其余接口、错误码与数据库表结构未变。
- `1.3.0`（第 4 轮后小改动）：新增 `POST /api/settings/llm/models`（api.md #46，`LLMModelsRequest` / `LLMModel` / `LLMModelList`），LLM 设置弹窗据此提供「获取模型」。其余接口、错误码与数据库表结构未变。
- `1.2.0`（第 3 轮开发）：新增草稿与发信 HTTP 接口（api.md §11，#41–#45）与错误码 `DRAFT_NOT_FOUND` `DRAFT_ALREADY_SENT` `MAIL_SEND_FAILED`；内置 Agent 增加需审批的 `mail_actions.save_draft` / `send_reply`（§7、§13，放宽了 1.1.0 的“Agent 不提供发信能力”）；`mail_actions` 为 MCP 配置保留名；分类增加本地降噪前置过滤（§5.1）；明确 `settings.json` 与 `logs\` 目录（§3.3）；`POST /api/classify` 增加 `ACCOUNT_NOT_FOUND`；测试文件为 `tests/test_agent_engine.py`。数据库表结构未变。
- `1.1.0`（第 2 轮开发）：增加 SMTP 回复发送与本地草稿（§13）；`file_archiver` 改为按分类平铺、日期作文件名前缀；`create_event` 增加 `location`、`url`；演示重置改为清空后重新导入；测试文件改放 `tests/` 根目录。HTTP 接口与数据库表结构未变。
- `1.0.0`：Phase 0 初版。
