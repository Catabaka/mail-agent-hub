import { create } from "zustand";
import { ApiError, api, errorMessage, isAbort } from "../api/client";
import type { Account, AccountCreate, Approval, Category, CategoryStats, EmailDetail, EmailSummary, EmailUpdate, Health, LLMSettings, SyncStatus } from "../api/types";
import { report, toast, withBusy, without } from "./ui";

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

export const EMPTY_FILTER: Filter = { accountId: null, category: null, view: "all", q: "" };
const PAGE_SIZE = 50;

interface DataState {
  health: Health | null;
  online: boolean | null;
  accounts: Account[];
  accountsLoaded: boolean;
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
  /** 不变式：detail 为空，或 detail.id === selectedId */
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
  importDemo: () => Promise<boolean>;
  resetDemo: () => Promise<void>;
  exitDemo: () => Promise<boolean>;
  createAccount: (body: AccountCreate) => Promise<Account | null>;
  deleteAccount: (id: string) => Promise<void>;
  syncAccount: (id: string) => Promise<void>;
  upsertApproval: (approval: Approval) => void;
  decide: (id: string, decision: "approve" | "reject", note?: string) => Promise<Approval | null>;
}

/** “只认最后一次”的请求票据：发起时 take()，结果回来时 isLatest(ticket) 为假就丢弃，旧响应晚到也不会覆盖新状态。 */
function tickets() {
  let n = 0;
  return { take: () => ++n, isLatest: (ticket: number) => ticket === n };
}
const listTicket = tickets();
const detailTicket = tickets();
const statsTicket = tickets();
// 本地写入审批（决定、SSE 推送）也会 take()：在那之前发出的列表请求一律作废，避免把刚批准的动作又显示成待审批
const approvalsTicket = tickets();

const toQuery = (f: Filter, page: number) => ({
  account_id: f.accountId ?? undefined,
  category: f.category ?? undefined,
  urgency: f.view === "urgent" ? ("high" as const) : undefined,
  needs_reply: f.view === "reply" ? true : undefined,
  is_read: f.view === "unread" ? false : undefined,
  q: f.q.trim() || undefined,
  page,
  page_size: PAGE_SIZE,
});

/** 用新结果更新列表里的那一项（只取摘要字段）。 */
const patchItem = (list: EmailSummary[], e: EmailSummary): EmailSummary[] =>
  list.map((item) =>
    item.id === e.id
      ? { ...item, id: e.id, account_id: e.account_id, subject: e.subject, sender: e.sender, date: e.date, snippet: e.snippet, is_read: e.is_read, has_attachments: e.has_attachments, ai_status: e.ai_status, ai: e.ai }
      : item,
  );

async function attempt(label: string, task: () => Promise<void>): Promise<void> {
  try {
    await task();
  } catch (error) {
    report(error, label);
  }
}

const countPending = (approvals: Approval[]) => approvals.filter((a) => a.status === "pending").length;

export const useData = create<DataState>((set, get) => {
  /** 拿到某封邮件的最新详情后：同步详情（若仍选中）与列表项。 */
  const applyDetail = (detail: EmailDetail) => set((s) => ({ detail: s.selectedId === detail.id ? detail : s.detail, emails: patchItem(s.emails, detail) }));
  /** 切换 / 重置工作区：清空过滤与选择，并让对话等视图重置。 */
  const switchWorkspace = (extra: Partial<DataState> = {}) => {
    void get().selectEmail(null);
    set((s) => ({ filter: EMPTY_FILTER, epoch: s.epoch + 1, ...extra }));
    return get().refreshAll();
  };

  return {
    health: null,
    online: null,
    accounts: [],
    accountsLoaded: false,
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
        set({ health: await api.health(), online: true });
      } catch {
        set({ online: false });
      }
    },

    refreshAccounts: () =>
      attempt("加载账号失败", async () => {
        const { items } = await api.listAccounts();
        set({ accounts: items, accountsLoaded: true });
        for (const account of items) if (account.sync_state === "running" && !get().syncing[account.id]) void get().syncAccount(account.id);
      }),

    refreshStats: () =>
      attempt("加载分类统计失败", async () => {
        const ticket = statsTicket.take();
        const stats = await api.getCategories(get().filter.accountId ?? undefined);
        if (statsTicket.isLatest(ticket)) set({ stats });
      }),

    refreshEmails: async (options) => {
      const ticket = listTicket.take();
      const append = options?.append === true;
      set({ listLoading: true });
      try {
        const result = await api.listEmails(toQuery(get().filter, append ? get().page + 1 : 1));
        if (listTicket.isLatest(ticket)) set((s) => ({ emails: append ? [...s.emails, ...result.items] : result.items, total: result.total, page: result.page, listLoading: false }));
      } catch (error) {
        if (!listTicket.isLatest(ticket)) return;
        set({ listLoading: false });
        report(error, "加载邮件列表失败");
      }
    },

    refreshApprovals: async () => {
      const ticket = approvalsTicket.take();
      try {
        const result = await api.listApprovals({ page_size: 100 });
        if (!approvalsTicket.isLatest(ticket)) return;
        set((s) => ({ approvals: result.items, approvalsById: { ...s.approvalsById, ...Object.fromEntries(result.items.map((a) => [a.id, a])) }, pendingCount: result.pending_count }));
      } catch (error) {
        if (!isAbort(error)) console.warn("加载审批失败", errorMessage(error));
      }
    },

    refreshAutomation: async () => {
      const [rules, servers] = await Promise.allSettled([api.listRules(), api.listMcpServers()]);
      set(({ automation: a }) => ({
        automation: {
          rulesEnabled: rules.status === "fulfilled" ? rules.value.items.filter((r) => r.enabled).length : a.rulesEnabled,
          rulesTotal: rules.status === "fulfilled" ? rules.value.items.length : a.rulesTotal,
          mcpConnected: servers.status === "fulfilled" ? servers.value.items.filter((x) => x.state === "connected").length : a.mcpConnected,
          mcpTotal: servers.status === "fulfilled" ? servers.value.items.length : a.mcpTotal,
        },
      }));
    },

    refreshLlm: () => attempt("加载模型配置失败", async () => set({ llm: await api.getLlmSettings() })),

    refreshAll: async () => {
      const s = get();
      await Promise.allSettled([s.refreshHealth(), s.refreshAccounts(), s.refreshStats(), s.refreshEmails(), s.refreshApprovals(), s.refreshAutomation(), s.refreshLlm()]);
    },

    setFilter: async (patch) => {
      const before = get().filter;
      set({ filter: { ...before, ...patch } });
      await Promise.all([get().refreshEmails(), get().filter.accountId !== before.accountId && get().refreshStats()]);
    },

    selectEmail: async (id) => {
      const ticket = detailTicket.take();
      if (id === null) return set({ selectedId: null, detail: null, detailError: null, detailLoading: false });
      set((s) => ({ selectedId: id, detailLoading: true, detailError: null, detail: s.detail?.id === id ? s.detail : null }));
      try {
        let detail = await api.getEmail(id);
        if (!detailTicket.isLatest(ticket)) return;
        if (!detail.is_read) {
          try {
            detail = await api.updateEmail(id, { is_read: true });
            void get().refreshStats();
            void get().refreshAccounts();
          } catch {
            // 标记已读失败不影响阅读
          }
        }
        if (detailTicket.isLatest(ticket)) set((s) => ({ detail, detailLoading: false, emails: patchItem(s.emails, detail) }));
      } catch (error) {
        if (detailTicket.isLatest(ticket)) set({ detailLoading: false, detailError: errorMessage(error), detail: null });
      }
    },

    updateEmail: async (id, patch) => {
      try {
        applyDetail(await api.updateEmail(id, patch));
        void get().refreshStats();
        void get().refreshAccounts();
      } catch (error) {
        report(error);
      }
    },

    classifyOne: async (id, force) => {
      await withBusy(`classify:${id}`, async () => {
        applyDetail(await api.classifyOne(id, { force }));
        void get().refreshStats();
        void get().refreshApprovals();
        toast.ok("已重新分类");
      });
    },

    classifyAll: async (force) => {
      await withBusy("classify", async () => {
        const r = await api.classify({ account_id: get().filter.accountId, force });
        const parts = [`成功 ${r.succeeded}`, r.failed && `失败 ${r.failed}`, r.skipped && `跳过 ${r.skipped}`].filter(Boolean);
        let text = r.processed + r.skipped === 0 ? "没有需要分类的邮件" : `AI 分类完成：${parts.join("，")}`;
        if (r.approvals_created) text += `；生成 ${r.approvals_created} 个待审批动作`;
        if (r.failed) toast.err(`${text}（${r.failures[0]?.error ?? "详见后端日志"}）`);
        else toast.ok(text);
        const s = get();
        await Promise.allSettled([s.refreshStats(), s.refreshEmails(), s.refreshApprovals(), s.refreshAccounts()]);
        const selected = get().selectedId;
        if (selected) void get().selectEmail(selected);
      });
    },

    importDemo: async () => {
      return (await withBusy("import", async () => {
        const { imported, classification: cls } = await api.demoImport();
        await switchWorkspace();
        toast.ok(imported > 0 ? `已导入 ${imported} 封演示邮件${cls ? `，AI 分类 ${cls.succeeded} 封` : ""}` : "演示邮件已在工作区中（跳过重复导入）");
        return true;
      })) === true;
    },

    resetDemo: async () => {
      await withBusy("reset", async () => {
        const reset = await api.demoReset();
        // 若当前在真实工作区，重置不会切换；这里切到演示工作区，保证界面立刻展示重置后的状态
        if (get().health?.workspace !== "demo") await api.demoImport();
        approvalsTicket.take();
        await switchWorkspace({ approvals: [], approvalsById: {}, pendingCount: 0 });
        toast.ok(`演示数据已重置：清空 ${reset.deleted_emails} 封邮件、${reset.deleted_approvals} 条审批，并重新导入`);
      });
    },

    exitDemo: async () => {
      return (await withBusy("exit-demo", async () => {
        await api.demoExit();
        await switchWorkspace();
        toast.info("已回到真实邮箱工作区");
        return true;
      })) === true;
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
      const track = (status: SyncStatus) => set((s) => ({ syncing: { ...s.syncing, [id]: status } }));
      try {
        let status = await api.startSync(id).catch((error: unknown) => {
          if (error instanceof ApiError && error.code === "SYNC_ALREADY_RUNNING") return api.getSync(id);
          throw error;
        });
        track(status);
        for (const deadline = Date.now() + 5 * 60_000; status.state === "running" && Date.now() < deadline; track(status)) {
          await new Promise((resolve) => window.setTimeout(resolve, 1500));
          status = await api.getSync(id);
        }
        if (status.state === "failed") toast.err(`同步失败：${status.error ?? "未知错误"}`);
        else toast.ok(status.new > 0 ? `同步完成：新增 ${status.new} 封邮件，正在 AI 分类` : "同步完成：没有新邮件");
        const s = get();
        await Promise.allSettled([s.refreshAccounts(), s.refreshStats(), s.refreshEmails()]);
        if (status.new > 0) window.setTimeout(() => void Promise.allSettled([s.refreshEmails(), s.refreshStats(), s.refreshApprovals()]), 2500);
      } catch (error) {
        report(error, "同步失败");
      } finally {
        set((s) => ({ syncing: without(s.syncing, id) }));
      }
    },

    upsertApproval: (approval) => {
      approvalsTicket.take();
      set((s) => {
        const exists = s.approvals.some((a) => a.id === approval.id);
        const approvals = exists ? s.approvals.map((a) => (a.id === approval.id ? approval : a)) : [approval, ...s.approvals];
        return { approvals, approvalsById: { ...s.approvalsById, [approval.id]: approval }, pendingCount: countPending(approvals) };
      });
    },

    decide: async (id, decision, note) => {
      if (get().approvalBusy[id]) return null;
      set((s) => ({ approvalBusy: { ...s.approvalBusy, [id]: true } }));
      try {
        const body = note ? { note } : undefined;
        const result = await (decision === "approve" ? api.approve(id, body) : api.reject(id, body));
        get().upsertApproval(result);
        if (result.status === "executed") {
          toast.ok(`已执行：${result.server}.${result.tool}`);
          set((s) => ({ approvalTick: s.approvalTick + 1 }));
        } else if (result.status === "failed") toast.err(`执行失败：${result.error ?? "未知错误"}`);
        else if (result.status === "rejected") toast.info("已拒绝该动作");
        return result;
      } catch (error) {
        report(error);
        return null;
      } finally {
        set((s) => ({ approvalBusy: without(s.approvalBusy, id) }));
        void get().refreshApprovals();
      }
    },
  };
});
