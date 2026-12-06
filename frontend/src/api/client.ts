// HTTP 客户端：覆盖 contracts/api.md v1.4.0 的 47 个接口。
// 约定：每个接口只通过 request / openStream / fileUrl 的“字面量方法 + 路径”调用，
// tests/test_frontend_contract.py 会逐条对照接口总表，漏接或多接都会失败。

import type {
  Account,
  AccountCreate,
  AccountList,
  Approval,
  ApprovalCreate,
  ApprovalDecision,
  ApprovalList,
  ApprovalListQuery,
  CategoryStats,
  ChatSessionDetail,
  ChatSessionList,
  ClassifyOneRequest,
  ClassifyRequest,
  ClassifyResponse,
  ClientErrorCode,
  DemoImportResponse,
  DemoResetResponse,
  DemoStatus,
  Draft,
  DraftCreate,
  DraftList,
  EmailDetail,
  EmailList,
  EmailListQuery,
  EmailUpdate,
  ErrorBody,
  ErrorCode,
  Health,
  LLMModelList,
  LLMModelsRequest,
  LLMSettings,
  LLMSettingsUpdate,
  LLMTestRequest,
  LLMTestResult,
  McpConfig,
  McpServerList,
  McpServerStatus,
  McpToolList,
  Rule,
  RuleCreate,
  RuleList,
  RuleParseRequest,
  RuleParseResponse,
  RuleUpdate,
  SyncRequest,
  SyncStatus,
} from "./types";

export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

type QueryValue = string | number | boolean | null | undefined;
type Query = Record<string, QueryValue>;

/** 后端基地址。默认同源（生产由 FastAPI 托管；开发由 Vite 代理）；留空即可。 */
const API_BASE = "";

export class ApiError extends Error {
  readonly code: ErrorCode | ClientErrorCode;
  readonly status: number;
  readonly details: Record<string, unknown> | null;

  constructor(code: ErrorCode | ClientErrorCode, message: string, status = 0, details: Record<string, unknown> | null = null) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export function isAbort(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof ApiError && error.code === "ABORTED")
  );
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}

function seg(value: string): string {
  return encodeURIComponent(value);
}

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

interface RequestOptions {
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // 非 JSON（例如被代理改写的错误页）
  }
  const error = (body as { error?: Partial<ErrorBody> } | null)?.error;
  if (error && typeof error.code === "string" && typeof error.message === "string") {
    return new ApiError(error.code as ErrorCode, error.message, response.status, error.details ?? null);
  }
  return new ApiError("BAD_RESPONSE", `服务返回了无法识别的响应（HTTP ${response.status}）`, response.status);
}

async function send(method: Method, path: string, options: RequestOptions, accept: string): Promise<Response> {
  const headers: Record<string, string> = { Accept: accept };
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetch(API_BASE + withQuery(path, options.query), {
      method,
      headers,
      body,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (isAbort(error)) throw new ApiError("ABORTED", "请求已取消");
    throw new ApiError("NETWORK_ERROR", "无法连接本地后端服务，请确认应用仍在运行");
  }
  if (!response.ok) throw await toApiError(response);
  return response;
}

async function request<T>(method: Method, path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(method, path, options, "application/json");
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError("BAD_RESPONSE", "服务返回的内容不是合法 JSON", response.status);
  }
}

/** 以流方式打开接口（SSE）；调用方自行读取 response.body。 */
export async function openStream(method: Method, path: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  return send(method, path, { body, signal }, "text/event-stream");
}

/** 返回可直接放进 <a href> 的下载地址（附件）。 */
function fileUrl(_method: "GET", path: string): string {
  return API_BASE + path;
}

export const api = {
  // 系统与设置
  health: (signal?: AbortSignal) => request<Health>("GET", "/api/health", { signal }),
  getLlmSettings: () => request<LLMSettings>("GET", "/api/settings/llm"),
  putLlmSettings: (body: LLMSettingsUpdate) => request<LLMSettings>("PUT", "/api/settings/llm", { body }),
  listLlmModels: (body: LLMModelsRequest) => request<LLMModelList>("POST", "/api/settings/llm/models", { body }),
  testLlmToolCalling: (body: LLMTestRequest) => request<LLMTestResult>("POST", "/api/settings/llm/test", { body }),

  // 账号
  listAccounts: () => request<AccountList>("GET", "/api/accounts"),
  createAccount: (body: AccountCreate) => request<Account>("POST", "/api/accounts", { body }),
  getAccount: (accountId: string) => request<Account>("GET", `/api/accounts/${seg(accountId)}`),
  deleteAccount: (accountId: string) => request<void>("DELETE", `/api/accounts/${seg(accountId)}`),
  startSync: (accountId: string, body?: SyncRequest) =>
    request<SyncStatus>("POST", `/api/accounts/${seg(accountId)}/sync`, { body }),
  getSync: (accountId: string) => request<SyncStatus>("GET", `/api/accounts/${seg(accountId)}/sync`),

  // 邮件
  listEmails: (query: EmailListQuery = {}, signal?: AbortSignal) =>
    request<EmailList>("GET", "/api/emails", { query: { ...query }, signal }),
  getEmail: (emailId: string) => request<EmailDetail>("GET", `/api/emails/${seg(emailId)}`),
  updateEmail: (emailId: string, body: EmailUpdate) =>
    request<EmailDetail>("PATCH", `/api/emails/${seg(emailId)}`, { body }),
  attachmentUrl: (emailId: string, attachmentId: string) =>
    fileUrl("GET", `/api/emails/${seg(emailId)}/attachments/${seg(attachmentId)}`),
  getCategories: (accountId?: string) =>
    request<CategoryStats>("GET", "/api/categories", { query: { account_id: accountId } }),

  // 演示模式
  demoStatus: () => request<DemoStatus>("GET", "/api/demo/status"),
  demoImport: () => request<DemoImportResponse>("POST", "/api/demo/import"),
  demoReset: () => request<DemoResetResponse>("POST", "/api/demo/reset"),
  demoExit: () => request<DemoStatus>("POST", "/api/demo/exit"),

  // AI 分类与规则
  classifyOne: (emailId: string, body?: ClassifyOneRequest) =>
    request<EmailDetail>("POST", `/api/emails/${seg(emailId)}/classify`, { body }),
  classify: (body?: ClassifyRequest) => request<ClassifyResponse>("POST", "/api/classify", { body }),
  parseRule: (body: RuleParseRequest) => request<RuleParseResponse>("POST", "/api/rules/parse", { body }),
  listRules: () => request<RuleList>("GET", "/api/rules"),
  createRule: (body: RuleCreate) => request<Rule>("POST", "/api/rules", { body }),
  getRule: (ruleId: string) => request<Rule>("GET", `/api/rules/${seg(ruleId)}`),
  updateRule: (ruleId: string, body: RuleUpdate) => request<Rule>("PATCH", `/api/rules/${seg(ruleId)}`, { body }),
  deleteRule: (ruleId: string) => request<void>("DELETE", `/api/rules/${seg(ruleId)}`),

  // Agent 会话（对话本身走 SSE，见 sse.ts）
  listSessions: () => request<ChatSessionList>("GET", "/api/agent/sessions"),
  getSession: (sessionId: string) => request<ChatSessionDetail>("GET", `/api/agent/sessions/${seg(sessionId)}`),
  deleteSession: (sessionId: string) => request<void>("DELETE", `/api/agent/sessions/${seg(sessionId)}`),

  // MCP
  getMcpConfig: () => request<McpConfig>("GET", "/api/mcp/config"),
  putMcpConfig: (body: McpConfig) => request<McpConfig>("PUT", "/api/mcp/config", { body }),
  listMcpServers: () => request<McpServerList>("GET", "/api/mcp/servers"),
  toggleMcpServer: (serverName: string, enabled: boolean) =>
    request<McpServerStatus>("PATCH", `/api/mcp/servers/${seg(serverName)}`, { body: { enabled } }),
  listMcpTools: (server?: string) => request<McpToolList>("GET", "/api/mcp/tools", { query: { server } }),

  // 审批
  listApprovals: (query: ApprovalListQuery = {}, signal?: AbortSignal) =>
    request<ApprovalList>("GET", "/api/approvals", { query: { ...query }, signal }),
  createApproval: (body: ApprovalCreate) => request<Approval>("POST", "/api/approvals", { body }),
  getApproval: (approvalId: string) => request<Approval>("GET", `/api/approvals/${seg(approvalId)}`),
  approve: (approvalId: string, body?: ApprovalDecision) =>
    request<Approval>("POST", `/api/approvals/${seg(approvalId)}/approve`, { body }),
  reject: (approvalId: string, body?: ApprovalDecision) =>
    request<Approval>("POST", `/api/approvals/${seg(approvalId)}/reject`, { body }),

  // 草稿
  listDrafts: (sent = false) => request<DraftList>("GET", "/api/drafts", { query: { sent } }),
  createDraft: (body: DraftCreate) => request<Draft>("POST", "/api/drafts", { body }),
  getDraft: (draftId: string) => request<Draft>("GET", `/api/drafts/${seg(draftId)}`),
  deleteDraft: (draftId: string) => request<void>("DELETE", `/api/drafts/${seg(draftId)}`),
  sendDraft: (draftId: string) => request<Draft>("POST", `/api/drafts/${seg(draftId)}/send`),
};

export type Api = typeof api;
