import { create } from "zustand";
import { ApiError, api, errorMessage, isAbort } from "../api/client";
import type {
  Account,
  AccountCreate,
  Approval,
  Category,
  CategoryStats,
  EmailDetail,
  EmailListQuery,
  EmailSummary,
  EmailUpdate,
  Health,
  LLMSettings,
  SyncStatus,
} from "../api/types";
import { report, toast, withBusy } from "./ui";

export type QuickView = "all" | "unread" | "urgent" | "reply";

export interface Filter {
  accountId: string | null;
  category: Category | null;
  view: QuickView;
  q: string;
}

export interface Automation {
  rulesEnabled: number;
  rulesTotal: number;
  mcpConnected: number;
  mcpTotal: number;
}

const EMPTY_FILTER: Filter = { accountId: null, category: null, view: "all", q: "" };
const PAGE_SIZE = 50;

interface DataState {
  health: Health | null;
  online: boolean | null;
  accounts: Account[];
  stats: CategoryStats | null;
  llm: LLMSettings | null;
  /** 最近一次「检测工具调用」的结果，只保存在内存里；key = `${base_url}|${model}` */
  toolCheck: { key: string; supported: boolean } | null;
  automation: Automation;
  filter: Filter;
  emails: EmailSummary[];
  total: number;
  page: number;
  listLoading: boolean;
  selectedId: string | null;
  detail: EmailDetail | null;
  detailLoading: boolean;
  detailError: string | null;
  approvals: Approval[];
  approvalsById: Record<string, Approval>;
  pendingCount: number;
  approvalBusy: Record<string, boolean>;
  /** 每有审批执行成功就 +1：用来让草稿等视图重新拉取 */
  approvalTick: number;
  /** 切换/重置工作区时 +1：用来清空对话等视图 */
  epoch: number;
  syncing: Record<string, SyncStatus>;

  init: () => Promise<void>;
  refreshHealth: () => Promise<void>;
  refreshAccounts: () => Promise<void>;
  refreshStats: () => Promise<void>;
  refreshEmails: (options?: { append?: boolean }) => Promise<void>;
  refreshApprovals: () => Promise<void>;
  refreshAutomation: () => Promise<void>;
  refreshLlm: () => Promise<void>;
  refreshAll: () => Promise<void>;
  setFilter: (patch: Partial<Filter>) => Promise<void>;
  selectEmail: (id: string | null) => Promise<void>;
  updateEmail: (id: string, patch: EmailUpdate) => Promise<void>;
  classifyOne: (id: string, force: boolean) => Promise<void>;
  classifyAll: (force: boolean) => Promise<void>;
  importDemo: () => Promise<void>;
  resetDemo: () => Promise<void>;
  exitDemo: () => Promise<void>;
  createAccount: (body: AccountCreate) => Promise<Account | null>;
  deleteAccount: (id: string) => Promise<void>;
  syncAccount: (id: string) => Promise<void>;
  upsertApproval: (approval: Approval) => void;
  decide: (id: string, decision: "approve" | "reject", note?: string) => Promise<Approval | null>;
}

let listSeq = 0;
let detailSeq = 0;

function toQuery(filter: Filter, page: number): EmailListQuery {
  return {
    account_id: filter.accountId ?? undefined,
    category: filter.category ?? undefined,
    urgency: filter.view === "urgent" ? "high" : undefined,
    needs_reply: filter.view === "reply" ? true : undefined,
    is_read: filter.view === "unread" ? false : undefined,
    q: filter.q.trim() || undefined,
    page,
    page_size: PAGE_SIZE,
  };
}

function patchItem(list: EmailSummary[], next: EmailSummary): EmailSummary[] {
  return list.map((item) => (item.id === next.id ? { ...item, ...pickSummary(next) } : item));
}

function pickSummary(e: EmailSummary): EmailSummary {
  return {
    id: e.id,
    account_id: e.account_id,
    subject: e.subject,
    sender: e.sender,
    date: e.date,
    snippet: e.snippet,
    is_read: e.is_read,
    has_attachments: e.has_attachments,
    ai_status: e.ai_status,
    ai: e.ai,
  };
}

export const useData = create<DataState>((set, get) => ({
  health: null,
  online: null,
  accounts: [],
  stats: null,
  llm: null,
  toolCheck: null,
  automation: { rulesEnabled: 0, rulesTotal: 0, mcpConnected: 0, mcpTotal: 0 },
  filter: EMPTY_FILTER,
  emails: [],
  total: 0,
  page: 1,
  listLoading: false,
  selectedId: null,
  detail: null,
  detailLoading: false,
  detailError: null,
  approvals: [],
  approvalsById: {},
  pendingCount: 0,
  approvalBusy: {},
  approvalTick: 0,
  epoch: 0,
  syncing: {},

  init: async () => {
    await get().refreshHealth();
    if (get().online) await get().refreshAll();
  },

  refreshHealth: async () => {
    try {
      const health = await api.health();
      set({ health, online: true });
    } catch {
      set({ online: false });
    }
  },

  refreshAccounts: async () => {
    try {
      const { items } = await api.listAccounts();
      set({ accounts: items });
      for (const account of items) {
        if (account.sync_state === "running" && !get().syncing[account.id]) void get().syncAccount(account.id);
      }
    } catch (error) {
      report(error, "加载账号失败");
    }
  },

  refreshStats: async () => {
    try {
      set({ stats: await api.getCategories(get().filter.accountId ?? undefined) });
    } catch (error) {
      report(error, "加载分类统计失败");
    }
  },

  refreshEmails: async (options) => {
    const seq = ++listSeq;
    const append = options?.append === true;
    const page = append ? get().page + 1 : 1;
    set({ listLoading: true });
    try {
      const result = await api.listEmails(toQuery(get().filter, page));
      if (seq !== listSeq) return;
      set((s) => ({
        emails: append ? [...s.emails, ...result.items] : result.items,
        total: result.total,
        page: result.page,
        listLoading: false,
      }));
    } catch (error) {
      if (seq !== listSeq) return;
      set({ listLoading: false });
      report(error, "加载邮件列表失败");
    }
  },

  refreshApprovals: async () => {
    try {
      const result = await api.listApprovals({ page_size: 100 });
      set((s) => {
        const approvalsById = { ...s.approvalsById };
        for (const item of result.items) approvalsById[item.id] = item;
        return { approvals: result.items, approvalsById, pendingCount: result.pending_count };
      });
    } catch (error) {
      if (!isAbort(error)) console.warn("加载审批失败", errorMessage(error));
    }
  },

  refreshAutomation: async () => {
    const [rules, servers] = await Promise.allSettled([api.listRules(), api.listMcpServers()]);
    set((s) => ({
      automation: {
        rulesEnabled: rules.status === "fulfilled" ? rules.value.items.filter((r) => r.enabled).length : s.automation.rulesEnabled,
        rulesTotal: rules.status === "fulfilled" ? rules.value.items.length : s.automation.rulesTotal,
        mcpConnected: servers.status === "fulfilled" ? servers.value.items.filter((x) => x.state === "connected").length : s.automation.mcpConnected,
        mcpTotal: servers.status === "fulfilled" ? servers.value.items.length : s.automation.mcpTotal,
      },
    }));
  },

  refreshLlm: async () => {
    try {
      set({ llm: await api.getLlmSettings() });
    } catch (error) {
      report(error, "加载模型配置失败");
    }
  },

  refreshAll: async () => {
    await Promise.allSettled([
      get().refreshHealth(),
      get().refreshAccounts(),
      get().refreshStats(),
      get().refreshEmails(),
      get().refreshApprovals(),
      get().refreshAutomation(),
      get().refreshLlm(),
    ]);
  },

  setFilter: async (patch) => {
    const before = get().filter;
    const next = { ...before, ...patch };
    set({ filter: next });
    const jobs: Promise<void>[] = [get().refreshEmails()];
    if (next.accountId !== before.accountId) jobs.push(get().refreshStats());
    await Promise.all(jobs);
  },

  selectEmail: async (id) => {
    const seq = ++detailSeq;
    if (id === null) {
      set({ selectedId: null, detail: null, detailError: null, detailLoading: false });
      return;
    }
    set({ selectedId: id, detailLoading: true, detailError: null, detail: get().detail?.id === id ? get().detail : null });
    try {
      let detail = await api.getEmail(id);
      if (seq !== detailSeq) return;
      if (!detail.is_read) {
        try {
          detail = await api.updateEmail(id, { is_read: true });
          void get().refreshStats();
          void get().refreshAccounts();
        } catch {
          // 标记已读失败不影响阅读
        }
      }
      if (seq !== detailSeq) return;
      set((s) => ({ detail, detailLoading: false, emails: patchItem(s.emails, detail) }));
    } catch (error) {
      if (seq !== detailSeq) return;
      set({ detailLoading: false, detailError: errorMessage(error), detail: null });
    }
  },

  updateEmail: async (id, patch) => {
    try {
      const detail = await api.updateEmail(id, patch);
      set((s) => ({ detail: s.selectedId === id ? detail : s.detail, emails: patchItem(s.emails, detail) }));
      void get().refreshStats();
      void get().refreshAccounts();
    } catch (error) {
      report(error);
    }
  },

  classifyOne: async (id, force) => {
    await withBusy(`classify:${id}`, async () => {
      const detail = await api.classifyOne(id, { force });
      set((s) => ({ detail: s.selectedId === id ? detail : s.detail, emails: patchItem(s.emails, detail) }));
      void get().refreshStats();
      void get().refreshApprovals();
      toast.ok("已重新分类");
    });
  },

  classifyAll: async (force) => {
    await withBusy("classify", async () => {
      const result = await api.classify({ account_id: get().filter.accountId, force });
      const parts = [`成功 ${result.succeeded}`];
      if (result.failed) parts.push(`失败 ${result.failed}`);
      if (result.skipped) parts.push(`跳过 ${result.skipped}`);
      let text = result.processed + result.skipped === 0 ? "没有需要分类的邮件" : `AI 分类完成：${parts.join("，")}`;
      if (result.approvals_created) text += `；生成 ${result.approvals_created} 个待审批动作`;
      if (result.failed) toast.err(`${text}（${result.failures[0]?.error ?? "详见后端日志"}）`);
      else toast.ok(text);
      await Promise.allSettled([get().refreshStats(), get().refreshEmails(), get().refreshApprovals(), get().refreshAccounts()]);
      const selected = get().selectedId;
      if (selected) void get().selectEmail(selected);
    });
  },

  importDemo: async () => {
    await withBusy("import", async () => {
      const result = await api.demoImport();
      set((s) => ({ filter: EMPTY_FILTER, epoch: s.epoch + 1, selectedId: null, detail: null }));
      await get().refreshAll();
      const cls = result.classification;
      toast.ok(
        result.imported > 0
          ? `已导入 ${result.imported} 封演示邮件${cls ? `，AI 分类 ${cls.succeeded} 封` : ""}`
          : "演示邮件已在工作区中（跳过重复导入）",
      );
    });
  },

  resetDemo: async () => {
    await withBusy("reset", async () => {
      const reset = await api.demoReset();
      // 若当前在真实工作区，重置不会切换；这里切到演示工作区，保证界面立刻展示重置后的状态
      if (get().health?.workspace !== "demo") await api.demoImport();
      set((s) => ({ filter: EMPTY_FILTER, epoch: s.epoch + 1, selectedId: null, detail: null, approvals: [], approvalsById: {}, pendingCount: 0 }));
      await get().refreshAll();
      toast.ok(`演示数据已重置：清空 ${reset.deleted_emails} 封邮件、${reset.deleted_approvals} 条审批，并重新导入`);
    });
  },

  exitDemo: async () => {
    await withBusy("exit-demo", async () => {
      await api.demoExit();
      set((s) => ({ filter: EMPTY_FILTER, epoch: s.epoch + 1, selectedId: null, detail: null }));
      await get().refreshAll();
      toast.info("已回到真实邮箱工作区");
    });
  },

  createAccount: async (body) => {
    const account = await withBusy("account-create", () => api.createAccount(body));
    if (!account) return null;
    toast.ok(`已添加 ${account.email}，开始同步最新邮件`);
    await get().refreshAccounts();
    void get().syncAccount(account.id);
    return account;
  },

  deleteAccount: async (id) => {
    await withBusy(`account-delete:${id}`, async () => {
      await api.deleteAccount(id);
      if (get().filter.accountId === id) set((s) => ({ filter: { ...s.filter, accountId: null } }));
      toast.ok("账号及其本地邮件已删除（服务器上的邮件不受影响）");
      await get().refreshAll();
    });
  },

  syncAccount: async (id) => {
    if (get().syncing[id]) return;
    try {
      let status = await api.startSync(id).catch(async (error: unknown) => {
        if (error instanceof ApiError && error.code === "SYNC_ALREADY_RUNNING") return api.getSync(id);
        throw error;
      });
      set((s) => ({ syncing: { ...s.syncing, [id]: status } }));
      const deadline = Date.now() + 5 * 60_000;
      while (status.state === "running" && Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, 1500));
        status = await api.getSync(id);
        set((s) => ({ syncing: { ...s.syncing, [id]: status } }));
      }
      if (status.state === "failed") toast.err(`同步失败：${status.error ?? "未知错误"}`);
      else toast.ok(status.new > 0 ? `同步完成：新增 ${status.new} 封邮件，正在 AI 分类` : "同步完成：没有新邮件");
      await Promise.allSettled([get().refreshAccounts(), get().refreshStats(), get().refreshEmails()]);
      if (status.new > 0) window.setTimeout(() => void Promise.allSettled([get().refreshEmails(), get().refreshStats(), get().refreshApprovals()]), 2500);
    } catch (error) {
      report(error, "同步失败");
    } finally {
      set((s) => {
        const syncing = { ...s.syncing };
        delete syncing[id];
        return { syncing };
      });
    }
  },

  upsertApproval: (approval) =>
    set((s) => {
      const exists = s.approvals.some((a) => a.id === approval.id);
      const approvals = exists ? s.approvals.map((a) => (a.id === approval.id ? approval : a)) : [approval, ...s.approvals];
      return {
        approvals,
        approvalsById: { ...s.approvalsById, [approval.id]: approval },
        pendingCount: approvals.filter((a) => a.status === "pending").length,
      };
    }),

  decide: async (id, decision, note) => {
    if (get().approvalBusy[id]) return null;
    set((s) => ({ approvalBusy: { ...s.approvalBusy, [id]: true } }));
    try {
      const body = note ? { note } : undefined;
      const result = decision === "approve" ? await api.approve(id, body) : await api.reject(id, body);
      get().upsertApproval(result);
      if (result.status === "executed") {
        toast.ok(`已执行：${result.server}.${result.tool}`);
        set((s) => ({ approvalTick: s.approvalTick + 1 }));
      } else if (result.status === "failed") {
        toast.err(`执行失败：${result.error ?? "未知错误"}`);
      } else if (result.status === "rejected") {
        toast.info("已拒绝该动作");
      }
      void get().refreshApprovals();
      return result;
    } catch (error) {
      report(error);
      void get().refreshApprovals();
      return null;
    } finally {
      set((s) => {
        const approvalBusy = { ...s.approvalBusy };
        delete approvalBusy[id];
        return { approvalBusy };
      });
    }
  },
}));
