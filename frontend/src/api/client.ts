// HTTP 客户端：覆盖 contracts/api.md v1.5.0 的 48 个接口。
// 约定：每个接口只通过 request / openStream / fileUrl 的“字面量方法 + 路径”调用，
// tests/test_frontend_contract.py 会逐条对照接口总表，漏接或多接都会失败。
// 一律使用相对路径 /api：生产由 FastAPI 同源托管，开发由 Vite 代理。

import type * as T from "./types";

export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
type Query = Record<string, string | number | boolean | null | undefined>;

export class ApiError extends Error {
  constructor(
    readonly code: T.ErrorCode | T.ClientErrorCode,
    message: string,
    readonly status = 0,
    readonly details: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const isAbort = (error: unknown): boolean =>
  (error instanceof DOMException && error.name === "AbortError") || (error instanceof ApiError && error.code === "ABORTED");

export const errorMessage = (error: unknown): string => (error instanceof Error ? error.message : String(error));

const seg = encodeURIComponent;

function withQuery(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

interface RequestOptions {
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
}

async function send(method: Method, path: string, { query, body, signal }: RequestOptions, accept: string): Promise<Response> {
  const headers: Record<string, string> = { Accept: accept };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(withQuery(path, query), { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal, cache: "no-store" });
  } catch (error) {
    if (isAbort(error)) throw new ApiError("ABORTED", "请求已取消");
    throw new ApiError("NETWORK_ERROR", "无法连接本地后端服务，请确认应用仍在运行");
  }
  if (response.ok) return response;
  const error = ((await response.json().catch(() => null)) as { error?: Partial<T.ErrorBody> } | null)?.error; // 非 JSON（例如被代理改写的错误页）时为空
  if (typeof error?.code === "string" && typeof error.message === "string") throw new ApiError(error.code, error.message, response.status, error.details ?? null);
  throw new ApiError("BAD_RESPONSE", `服务返回了无法识别的响应（HTTP ${response.status}）`, response.status);
}

async function request<R>(method: Method, path: string, options: RequestOptions = {}): Promise<R> {
  const response = await send(method, path, options, "application/json");
  if (response.status === 204) return undefined as R;
  try {
    return (await response.json()) as R;
  } catch {
    throw new ApiError("BAD_RESPONSE", "服务返回的内容不是合法 JSON", response.status);
  }
}

/** 以流方式打开接口（SSE）；调用方自行读取 response.body。 */
export const openStream = (method: Method, path: string, body: unknown, signal?: AbortSignal) => send(method, path, { body, signal }, "text/event-stream");

/** 返回可直接放进 <a href> 的下载地址（附件）。 */
const fileUrl = (_method: "GET", path: string): string => path;

export const api = {
  // 系统与设置
  health: (signal?: AbortSignal) => request<T.Health>("GET", "/api/health", { signal }),
  getLlmSettings: () => request<T.LLMSettings>("GET", "/api/settings/llm"),
  putLlmSettings: (body: T.LLMSettingsUpdate) => request<T.LLMSettings>("PUT", "/api/settings/llm", { body }),
  listLlmModels: (body: T.LLMModelsRequest) => request<T.LLMModelList>("POST", "/api/settings/llm/models", { body }),
  testLlmToolCalling: (body: T.LLMTestRequest) => request<T.LLMTestResult>("POST", "/api/settings/llm/test", { body }),

  // 账号
  listAccounts: () => request<T.AccountList>("GET", "/api/accounts"),
  createAccount: (body: T.AccountCreate) => request<T.Account>("POST", "/api/accounts", { body }),
  getAccount: (accountId: string) => request<T.Account>("GET", `/api/accounts/${seg(accountId)}`),
  deleteAccount: (accountId: string) => request<void>("DELETE", `/api/accounts/${seg(accountId)}`),
  startSync: (accountId: string, body?: T.SyncRequest) => request<T.SyncStatus>("POST", `/api/accounts/${seg(accountId)}/sync`, { body }),
  getSync: (accountId: string) => request<T.SyncStatus>("GET", `/api/accounts/${seg(accountId)}/sync`),

  // 邮件
  listEmails: (query: T.EmailListQuery = {}, signal?: AbortSignal) => request<T.EmailList>("GET", "/api/emails", { query: { ...query }, signal }),
  getEmail: (emailId: string) => request<T.EmailDetail>("GET", `/api/emails/${seg(emailId)}`),
  updateEmail: (emailId: string, body: T.EmailUpdate) => request<T.EmailDetail>("PATCH", `/api/emails/${seg(emailId)}`, { body }),
  attachmentUrl: (emailId: string, attachmentId: string) => fileUrl("GET", `/api/emails/${seg(emailId)}/attachments/${seg(attachmentId)}`),
  getCategories: (accountId?: string) => request<T.CategoryStats>("GET", "/api/categories", { query: { account_id: accountId } }),

  // 演示模式
  demoStatus: () => request<T.DemoStatus>("GET", "/api/demo/status"),
  demoImport: () => request<T.DemoImportResponse>("POST", "/api/demo/import"),
  demoReset: () => request<T.DemoResetResponse>("POST", "/api/demo/reset"),
  demoExit: () => request<T.DemoStatus>("POST", "/api/demo/exit"),

  // AI 分类与规则
  classifyOne: (emailId: string, body?: T.ClassifyOneRequest) => request<T.EmailDetail>("POST", `/api/emails/${seg(emailId)}/classify`, { body }),
  classify: (body?: T.ClassifyRequest) => request<T.ClassifyResponse>("POST", "/api/classify", { body }),
  parseRule: (body: T.RuleParseRequest) => request<T.RuleParseResponse>("POST", "/api/rules/parse", { body }),
  listRules: () => request<T.RuleList>("GET", "/api/rules"),
  createRule: (body: T.RuleCreate) => request<T.Rule>("POST", "/api/rules", { body }),
  getRule: (ruleId: string) => request<T.Rule>("GET", `/api/rules/${seg(ruleId)}`),
  updateRule: (ruleId: string, body: T.RuleUpdate) => request<T.Rule>("PATCH", `/api/rules/${seg(ruleId)}`, { body }),
  deleteRule: (ruleId: string) => request<void>("DELETE", `/api/rules/${seg(ruleId)}`),

  // Agent 会话（对话本身走 SSE，见 sse.ts）
  listSessions: () => request<T.ChatSessionList>("GET", "/api/agent/sessions"),
  getSession: (sessionId: string) => request<T.ChatSessionDetail>("GET", `/api/agent/sessions/${seg(sessionId)}`),
  deleteSession: (sessionId: string) => request<void>("DELETE", `/api/agent/sessions/${seg(sessionId)}`),

  // MCP
  getMcpConfig: () => request<T.McpConfig>("GET", "/api/mcp/config"),
  putMcpConfig: (body: T.McpConfig) => request<T.McpConfig>("PUT", "/api/mcp/config", { body }),
  listMcpServers: () => request<T.McpServerList>("GET", "/api/mcp/servers"),
  toggleMcpServer: (serverName: string, enabled: boolean) => request<T.McpServerStatus>("PATCH", `/api/mcp/servers/${seg(serverName)}`, { body: { enabled } }),
  listMcpTools: (server?: string) => request<T.McpToolList>("GET", "/api/mcp/tools", { query: { server } }),

  // 审批
  listApprovals: (query: T.ApprovalListQuery = {}, signal?: AbortSignal) => request<T.ApprovalList>("GET", "/api/approvals", { query: { ...query }, signal }),
  createApproval: (body: T.ApprovalCreate) => request<T.Approval>("POST", "/api/approvals", { body }),
  getApproval: (approvalId: string) => request<T.Approval>("GET", `/api/approvals/${seg(approvalId)}`),
  approve: (approvalId: string, body?: T.ApprovalDecision) => request<T.Approval>("POST", `/api/approvals/${seg(approvalId)}/approve`, { body }),
  reject: (approvalId: string, body?: T.ApprovalDecision) => request<T.Approval>("POST", `/api/approvals/${seg(approvalId)}/reject`, { body }),
  openApprovalArtifact: (approvalId: string) => request<void>("POST", `/api/approvals/${seg(approvalId)}/artifacts/open`),

  // 草稿
  listDrafts: (sent = false) => request<T.DraftList>("GET", "/api/drafts", { query: { sent } }),
  createDraft: (body: T.DraftCreate) => request<T.Draft>("POST", "/api/drafts", { body }),
  getDraft: (draftId: string) => request<T.Draft>("GET", `/api/drafts/${seg(draftId)}`),
  deleteDraft: (draftId: string) => request<void>("DELETE", `/api/drafts/${seg(draftId)}`),
  sendDraft: (draftId: string) => request<T.Draft>("POST", `/api/drafts/${seg(draftId)}/send`),
};
