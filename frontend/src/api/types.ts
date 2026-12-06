// 与 backend/schemas.py（契约 1.4.0）一一对应的前端类型。
// 只放类型与枚举常量；改动前先对照 contracts/api.md。

export const CONTRACT_VERSION = "1.4.0";

export const CATEGORIES = ["求职实习", "学业科研", "账单发票", "重要通知", "低优降噪"] as const;
export type Category = (typeof CATEGORIES)[number];

export type Urgency = "high" | "medium" | "low";
export type Workspace = "live" | "demo";
export type AccountProvider = "qq" | "163" | "school" | "custom";
export type SyncState = "idle" | "running" | "succeeded" | "failed";
export type AIStatus = "pending" | "done" | "failed";
export type AISource = "llm" | "heuristic" | "fixture" | "manual";
export type ParseSource = "llm" | "heuristic";
export type LLMConfigSource = "env" | "file" | "none";
export type RuleField =
  | "from"
  | "to"
  | "subject"
  | "body"
  | "attachment_name"
  | "has_attachment"
  | "account_id"
  | "amount";
export type RuleOperator =
  | "contains"
  | "not_contains"
  | "equals"
  | "starts_with"
  | "ends_with"
  | "regex"
  | "gt"
  | "gte"
  | "lt"
  | "lte";
export type ConditionLogic = "all" | "any";
export type ChatRole = "user" | "assistant";
export type FinishReason = "stop" | "awaiting_approval" | "max_steps" | "error";
export type McpTransport = "stdio" | "http" | "sse";
export type McpServerState = "connected" | "connecting" | "disabled" | "error";
export type ApprovalStatus = "pending" | "approved" | "rejected" | "executed" | "failed";
export type ApprovalOrigin = "agent" | "rule" | "manual";

export type ErrorCode =
  | "VALIDATION_ERROR"
  | "FORBIDDEN_ORIGIN"
  | "NOT_FOUND"
  | "METHOD_NOT_ALLOWED"
  | "ACCOUNT_NOT_FOUND"
  | "ACCOUNT_ALREADY_EXISTS"
  | "IMAP_AUTH_FAILED"
  | "IMAP_CONNECTION_FAILED"
  | "SYNC_ALREADY_RUNNING"
  | "DEMO_ACCOUNT_NOT_SYNCABLE"
  | "WORKSPACE_IS_DEMO"
  | "DEMO_FIXTURES_MISSING"
  | "EMAIL_NOT_FOUND"
  | "EMAIL_NOT_CLASSIFIED"
  | "ATTACHMENT_NOT_FOUND"
  | "DRAFT_NOT_FOUND"
  | "DRAFT_ALREADY_SENT"
  | "MAIL_SEND_FAILED"
  | "RULE_NOT_FOUND"
  | "RULE_PARSE_FAILED"
  | "LLM_NOT_CONFIGURED"
  | "LLM_REQUEST_FAILED"
  | "SESSION_NOT_FOUND"
  | "MCP_CONFIG_INVALID"
  | "MCP_SERVER_NOT_FOUND"
  | "MCP_TOOL_NOT_FOUND"
  | "MCP_SERVER_UNAVAILABLE"
  | "APPROVAL_NOT_FOUND"
  | "APPROVAL_INVALID_STATE"
  | "INTERNAL_ERROR";

/** 前端自己产生的错误码（网络不通、响应不是契约格式等）。 */
export type ClientErrorCode = "NETWORK_ERROR" | "BAD_RESPONSE" | "ABORTED";

export interface ErrorBody {
  code: ErrorCode;
  message: string;
  details: Record<string, unknown> | null;
}

export interface ErrorResponse {
  error: ErrorBody;
}

// ---- 系统与设置 ----

export interface Health {
  status: "ok";
  version: string;
  contract_version: string;
  workspace: Workspace;
  llm_configured: boolean;
}

export interface LLMSettings {
  base_url: string | null;
  model: string | null;
  api_key_set: boolean;
  configured: boolean;
  source: LLMConfigSource;
  send_attachment_text: boolean;
}

export interface LLMSettingsUpdate {
  base_url?: string | null;
  model?: string | null;
  /** null/省略 = 保留原值；"" = 清除 */
  api_key?: string | null;
  send_attachment_text: boolean;
}

/** 字段都省略 = 用已保存的设置；api_key 省略/空串 = 沿用已保存的 Key（仅当 base_url 未改动）。 */
export interface LLMModelsRequest {
  base_url?: string | null;
  api_key?: string | null;
}

export interface LLMModel {
  id: string;
  owned_by: string | null;
}

export interface LLMModelList {
  items: LLMModel[];
}

/** 字段都省略 = 用已保存的设置；api_key 规则同 LLMModelsRequest。 */
export interface LLMTestRequest {
  base_url?: string | null;
  api_key?: string | null;
  model?: string | null;
}

export interface LLMTestResult {
  model: string;
  tool_calls_supported: boolean;
  latency_ms: number;
  /** 模型没有调用工具时它回了什么（至多 200 字）；支持时为 null */
  reply_excerpt: string | null;
}

// ---- 账号 ----

export interface AccountCreate {
  email: string;
  display_name?: string | null;
  provider: AccountProvider;
  auth_secret: string;
  imap_host?: string | null;
  imap_port?: number | null;
  use_ssl: boolean;
  username?: string | null;
  verify_connection: boolean;
}

export interface Account {
  id: string;
  email: string;
  display_name: string;
  provider: AccountProvider;
  imap_host: string | null;
  imap_port: number | null;
  use_ssl: boolean;
  username: string;
  is_demo: boolean;
  created_at: string;
  last_synced_at: string | null;
  sync_state: SyncState;
  email_count: number;
  unread_count: number;
}

export interface AccountList {
  items: Account[];
}

export interface SyncRequest {
  folder?: string;
  limit?: number;
  since?: string | null;
}

export interface SyncStatus {
  account_id: string;
  state: SyncState;
  fetched: number;
  new: number;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

// ---- AI 抽取 ----

export interface ActionLink {
  label: string;
  url: string;
}

export interface Money {
  value: number;
  currency: string;
}

export interface AIExtraction {
  category: Category;
  summary: string;
  urgency: Urgency;
  ddl: string | null;
  action_links: ActionLink[];
  amount: Money | null;
  needs_reply: boolean;
}

// ---- 邮件 ----

export interface EmailAddress {
  name: string;
  address: string;
}

export interface AttachmentMeta {
  id: string;
  filename: string;
  content_type: string;
  size: number;
}

export interface EmailSummary {
  id: string;
  account_id: string;
  subject: string;
  sender: EmailAddress;
  date: string;
  snippet: string;
  is_read: boolean;
  has_attachments: boolean;
  ai_status: AIStatus;
  ai: AIExtraction | null;
}

export interface EmailDetail extends EmailSummary {
  message_id: string;
  folder: string;
  to: EmailAddress[];
  cc: EmailAddress[];
  body_text: string;
  body_html: string | null;
  attachments: AttachmentMeta[];
  ai_source: AISource | null;
  ai_error: string | null;
  classified_at: string | null;
  matched_rule_ids: string[];
}

export interface EmailListQuery {
  account_id?: string;
  category?: Category;
  urgency?: Urgency;
  needs_reply?: boolean;
  is_read?: boolean;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface EmailList {
  items: EmailSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface EmailUpdate {
  is_read?: boolean | null;
  category?: Category | null;
  urgency?: Urgency | null;
  needs_reply?: boolean | null;
}

export interface CategoryStat {
  category: Category;
  total: number;
  unread: number;
  high_urgency: number;
}

export interface CategoryStats {
  items: CategoryStat[];
  total: number;
  unread: number;
  unclassified: number;
}

// ---- AI 分类 ----

export interface ClassifyOneRequest {
  force?: boolean;
}

export interface ClassifyRequest {
  email_ids?: string[] | null;
  account_id?: string | null;
  force?: boolean;
}

export interface ClassifyFailure {
  email_id: string;
  error: string;
}

export interface ClassifyResponse {
  processed: number;
  succeeded: number;
  failed: number;
  skipped: number;
  approvals_created: number;
  failures: ClassifyFailure[];
}

// ---- 演示模式 ----

export interface DemoStatus {
  workspace: Workspace;
  imported_count: number;
  expected_count: number;
  data_dir: string;
}

export interface DemoImportResponse {
  workspace: Workspace;
  imported: number;
  skipped: number;
  account_ids: string[];
  classification: ClassifyResponse | null;
}

export interface DemoResetResponse {
  workspace: Workspace;
  deleted_emails: number;
  deleted_approvals: number;
  removed_paths: string[];
}

// ---- 草稿 ----

export interface DraftCreate {
  email_id: string;
  body: string;
  subject?: string | null;
  to?: string[] | null;
  cc?: string[];
}

export interface Draft {
  id: string;
  account_id: string;
  email_id: string;
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  created_at: string;
  sent: boolean;
  path: string;
}

export interface DraftList {
  items: Draft[];
}

// ---- 规则 ----

export type RuleValue = string | number | boolean;

export interface RuleCondition {
  field: RuleField;
  op: RuleOperator;
  value: RuleValue;
}

export interface RuleConditionGroup {
  logic: ConditionLogic;
  items: RuleCondition[];
}

export interface RuleOverrides {
  category: Category | null;
  urgency: Urgency | null;
  needs_reply: boolean | null;
}

export interface McpActionSuggestion {
  server: string;
  tool: string;
  arguments: Record<string, unknown>;
  reason: string;
}

export interface ParsedRule {
  name: string;
  conditions: RuleConditionGroup;
  overrides: RuleOverrides;
  mcp_actions: McpActionSuggestion[];
}

export interface RuleParseRequest {
  natural_text: string;
}

export interface RuleParseResponse {
  natural_text: string;
  parsed: ParsedRule;
  source: ParseSource;
  warnings: string[];
}

export interface RuleCreate {
  natural_text: string;
  parsed?: ParsedRule | null;
  enabled?: boolean;
  priority?: number;
}

export interface RuleUpdate {
  natural_text?: string | null;
  parsed?: ParsedRule | null;
  enabled?: boolean | null;
  priority?: number | null;
}

export interface Rule {
  id: string;
  natural_text: string;
  parsed: ParsedRule;
  enabled: boolean;
  priority: number;
  created_at: string;
  updated_at: string;
}

export interface RuleList {
  items: Rule[];
}

// ---- 审批 ----

export interface ToolResultPayload {
  text: string;
  structured: Record<string, unknown> | null;
}

export interface Approval {
  id: string;
  status: ApprovalStatus;
  origin: ApprovalOrigin;
  server: string;
  tool: string;
  arguments: Record<string, unknown>;
  reason: string;
  session_id: string | null;
  email_id: string | null;
  rule_id: string | null;
  result: ToolResultPayload | null;
  error: string | null;
  note: string | null;
  created_at: string;
  decided_at: string | null;
  executed_at: string | null;
}

export interface ApprovalCreate {
  server: string;
  tool: string;
  arguments?: Record<string, unknown>;
  reason?: string;
  email_id?: string | null;
}

export interface ApprovalDecision {
  note?: string | null;
}

export interface ApprovalListQuery {
  status?: ApprovalStatus;
  session_id?: string;
  email_id?: string;
  page?: number;
  page_size?: number;
}

export interface ApprovalList {
  items: Approval[];
  total: number;
  page: number;
  page_size: number;
  pending_count: number;
}

// ---- Agent 对话 ----

export interface ChatContext {
  account_id?: string | null;
  email_ids?: string[];
}

export interface ChatRequest {
  session_id?: string | null;
  message: string;
  context?: ChatContext;
}

interface AgentEventBase {
  session_id: string;
  seq: number;
}

export interface SessionEvent extends AgentEventBase {
  type: "session";
  message_id: string;
}
export interface ThinkingEvent extends AgentEventBase {
  type: "thinking";
  delta: string;
}
export interface ToolCallEvent extends AgentEventBase {
  type: "tool_call";
  call_id: string;
  server: string;
  tool: string;
  arguments: Record<string, unknown>;
  requires_approval: boolean;
}
export interface ToolResultEvent extends AgentEventBase {
  type: "tool_result";
  call_id: string;
  ok: boolean;
  result: ToolResultPayload | null;
  error: string | null;
}
export interface ApprovalRequiredEvent extends AgentEventBase {
  type: "approval_required";
  call_id: string;
  approval: Approval;
}
export interface TextEvent extends AgentEventBase {
  type: "text";
  delta: string;
}
export interface ErrorEvent extends AgentEventBase {
  type: "error";
  error: ErrorBody;
}
export interface DoneEvent extends AgentEventBase {
  type: "done";
  message_id: string;
  finish_reason: FinishReason;
}

export type AgentEvent =
  | SessionEvent
  | ThinkingEvent
  | ToolCallEvent
  | ToolResultEvent
  | ApprovalRequiredEvent
  | TextEvent
  | ErrorEvent
  | DoneEvent;

export const AGENT_EVENT_TYPES = [
  "session",
  "thinking",
  "tool_call",
  "tool_result",
  "approval_required",
  "text",
  "error",
  "done",
] as const;

export interface ChatSession {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatSessionList {
  items: ChatSession[];
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: ChatRole;
  content: string;
  events: AgentEvent[];
  created_at: string;
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[];
}

// ---- MCP 配置 ----

interface McpServerBase {
  enabled?: boolean;
  description?: string;
  auto_approve?: string[];
  timeout_seconds?: number;
}

export interface StdioServerConfig extends McpServerBase {
  transport: "stdio";
  command: string;
  args?: string[];
  env?: Record<string, string>;
  cwd?: string | null;
}

export interface HttpServerConfig extends McpServerBase {
  transport: "http" | "sse";
  url: string;
  headers?: Record<string, string>;
}

export type McpServerConfig = StdioServerConfig | HttpServerConfig;

export interface McpConfig {
  version: 1;
  mcpServers: Record<string, McpServerConfig>;
}

export interface McpServerStatus {
  name: string;
  transport: McpTransport;
  enabled: boolean;
  description: string;
  state: McpServerState;
  error: string | null;
  tool_count: number;
}

export interface McpServerList {
  items: McpServerStatus[];
}

export interface McpTool {
  server: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  requires_approval: boolean;
}

export interface McpToolList {
  items: McpTool[];
}
