// @vitest-environment happy-dom
// 不变式测试：报告「不变式目录」里每一条都在这里有对应用例。
// 状态竞态类不变式用可控的 fetch 替身复现：响应何时到达由测试决定，旧实现上这些用例都能找到反例。

import fc from "fast-check";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Approval, EmailSummary } from "../api/types";
import { EmailList } from "../components/EmailList";
import { useChat } from "../store/chat";
import { useData } from "../store/data";
import { resizeTo, useLayout } from "../store/layout";
import { DEFAULT_PREFS, sanitizePrefs } from "./layout";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// ---------- fetch 替身 ----------

type Handler = (url: URL, init: RequestInit) => Promise<Response> | Response | undefined;
let handlers: Handler[] = [];
const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response;
const route = (method: string, path: string, reply: (url: URL) => Promise<Response> | Response): Handler => (url, init) => ((init.method ?? "GET") === method && url.pathname === path ? reply(url) : undefined);

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

/** 可控的 SSE 流：测试逐帧推送、正常结束或网络中断。 */
function sseStream() {
  let ctl!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (ctl = c) });
  const encoder = new TextEncoder();
  return {
    response: { ok: true, status: 200, body } as unknown as Response,
    send: (...events: object[]) => ctl.enqueue(encoder.encode(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""))),
    close: () => ctl.close(),
    fail: () => ctl.error(new Error("connection reset")),
  };
}

/** 让已就绪的 Promise 链跑完（只用微任务，不依赖计时器）。 */
const settle = async (rounds = 50) => {
  for (let i = 0; i < rounds; i++) await Promise.resolve();
};

const approval = (id: string, status: Approval["status"]) => ({ id, status, origin: "agent", server: "mail_actions", tool: "save_draft", arguments: {}, created_at: "2026-12-01T00:00:00Z" }) as unknown as Approval;

const initialChat = useChat.getState();
const initialData = useData.getState();

beforeEach(() => {
  handlers = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const url = new URL(String(input), "http://localhost");
      for (const handler of handlers) {
        const response = handler(url, init);
        if (response) return response;
      }
      return json({ items: [], total: 0, page: 1, page_size: 50, pending_count: 0 });
    }),
  );
  useChat.setState(initialChat, true);
  useData.setState(initialData, true);
});

afterEach(() => vi.unstubAllGlobals());

// ---------- 对话流 ----------

describe("对话流的不变式", () => {
  it("I1 streaming ⇔ controller≠null；新对话之后，旧流晚到的事件与结束都不会写入新状态", async () => {
    const first = sseStream();
    const second = sseStream();
    const streams = [first, second];
    handlers.push(route("POST", "/api/agent/chat", () => streams.shift()!.response));

    const sending = useChat.getState().send("第一轮");
    await settle();
    expect(useChat.getState().streaming).toBe(true);

    useChat.getState().newSession();
    expect(useChat.getState()).toMatchObject({ streaming: false, controller: null, turns: [], sessionId: null });

    const sending2 = useChat.getState().send("第二轮");
    await settle();
    first.send({ type: "session", session_id: "old", message_id: "m" }, { type: "text", delta: "旧流" });
    first.close();
    await sending;
    // 旧流结束后：第二轮仍在流式输出，会话号没有被旧流改写
    const s = useChat.getState();
    expect(s.streaming).toBe(true);
    expect(s.controller).not.toBeNull();
    expect(s.sessionId).toBeNull();
    expect(s.turns.flatMap((t) => t.blocks)).toEqual([]);

    second.send({ type: "text", delta: "新流" }, { type: "done", message_id: "m2", finish_reason: "stop" });
    second.close();
    await sending2;
    const done = useChat.getState();
    expect(done.streaming).toBe(false);
    expect(done.controller).toBeNull();
    expect(done.turns.at(-1)).toMatchObject({ status: "done", finish: "stop", blocks: [{ kind: "text", text: "新流" }] });
  });

  it("I2 中途停止的回合状态是 aborted（旧实现显示为 done）", async () => {
    const stream = sseStream();
    handlers.push(route("POST", "/api/agent/chat", () => stream.response));
    const sending = useChat.getState().send("你好");
    await settle();
    stream.send({ type: "text", delta: "一半" });
    await settle();
    useChat.getState().stop();
    stream.close();
    await sending;
    expect(useChat.getState().turns.at(-1)).toMatchObject({ status: "aborted", blocks: [{ kind: "text", text: "一半" }] });
    expect(useChat.getState().streaming).toBe(false);
  });

  it("I3 网络中断时追加一个错误块，事件再多也不会 RangeError（旧实现对全部事件做 Math.max(...spread)）", async () => {
    const stream = sseStream();
    handlers.push(route("POST", "/api/agent/chat", () => stream.response));
    const sending = useChat.getState().send("长回复");
    await settle();
    for (let i = 0; i < 15; i++) stream.send(...Array.from({ length: 10_000 }, () => ({ type: "text", delta: "x" })));
    await settle();
    stream.fail();
    await sending;
    const turn = useChat.getState().turns.at(-1)!;
    expect(turn.blocks[0]).toMatchObject({ kind: "text" });
    expect((turn.blocks[0] as { text: string }).text.length).toBe(150_000);
    expect(turn.blocks.at(-1)).toMatchObject({ kind: "error", error: { code: "NETWORK_ERROR" } });
    expect(useChat.getState().streaming).toBe(false);
  }, 20_000);
});

// ---------- 数据仓库的“最后一次请求说了算” ----------

describe("数据仓库的不变式", () => {
  it("I4 统计数字总属于当前账号：快速切换账号时，先发后到的旧响应被丢弃", async () => {
    const replies = new Map<string, ReturnType<typeof deferred<Response>>>();
    handlers.push(
      route("GET", "/api/categories", (url) => {
        const d = deferred<Response>();
        replies.set(url.searchParams.get("account_id") ?? "all", d);
        return d.promise;
      }),
    );
    const a = useData.getState().setFilter({ accountId: "acc_a" });
    const b = useData.getState().setFilter({ accountId: "acc_b" });
    replies.get("acc_b")!.resolve(json({ items: [], total: 2, unread: 0, account: "b" }));
    await settle();
    replies.get("acc_a")!.resolve(json({ items: [], total: 1, unread: 0, account: "a" }));
    await Promise.all([a, b]);
    expect(useData.getState().stats).toMatchObject({ account: "b" });
  });

  it("I5 刚做出的审批决定不会被之前发出的轮询结果改回“待审批”", async () => {
    const poll = deferred<Response>();
    handlers.push(route("GET", "/api/approvals", () => poll.promise));
    const polling = useData.getState().refreshApprovals();
    useData.getState().upsertApproval(approval("ap_1", "executed"));
    poll.resolve(json({ items: [approval("ap_1", "pending")], total: 1, pending_count: 1 }));
    await polling;
    expect(useData.getState().approvalsById.ap_1?.status).toBe("executed");
    expect(useData.getState().pendingCount).toBe(0);
  });

  it("I6 detail ≠ null ⇒ detail.id = selectedId：切换工作区后晚到的邮件详情被丢弃", async () => {
    const email = deferred<Response>();
    handlers.push(route("GET", "/api/emails/eml_1", () => email.promise), route("POST", "/api/demo/exit", () => json({ workspace: "live" })));
    const selecting = useData.getState().selectEmail("eml_1");
    await useData.getState().exitDemo();
    email.resolve(json({ id: "eml_1", is_read: true, subject: "旧详情" }));
    await selecting;
    const s = useData.getState();
    expect(s.selectedId).toBeNull();
    expect(s.detail).toBeNull();
  });

  it("I6' 任意顺序的选择 / 返回之下，detail 总与 selectedId 一致", async () => {
    await fc.assert(
      fc.asyncProperty(fc.array(fc.constantFrom("e1", "e2", "e3", null), { minLength: 1, maxLength: 6 }), fc.array(fc.nat(), { minLength: 6, maxLength: 6 }), async (picks, order) => {
        useData.setState(initialData, true);
        const pending: Array<{ id: string; d: ReturnType<typeof deferred<Response>> }> = [];
        handlers = [(url) => (url.pathname.startsWith("/api/emails/") ? ((d) => (pending.push({ id: url.pathname.split("/").pop()!, d }), d.promise))(deferred<Response>()) : undefined)];
        const runs = picks.map((id) => useData.getState().selectEmail(id));
        // 以任意顺序放行响应
        const queue = [...pending].sort((x, y) => (order[pending.indexOf(x)] ?? 0) - (order[pending.indexOf(y)] ?? 0));
        for (const { id, d } of queue) (d.resolve(json({ id, is_read: true })), await settle());
        await Promise.all(runs);
        const s = useData.getState();
        if (s.detail) expect(s.detail.id).toBe(s.selectedId);
        expect(s.selectedId).toBe(picks.at(-1));
        if (s.selectedId) expect(s.detail?.id).toBe(s.selectedId);
      }),
      { numRuns: 60 },
    );
  });
});

// ---------- 本地持久化 ----------

describe("本地持久化的不变式", () => {
  it("I7 localStorage 只保存分栏数字和布尔值；读回时多余字段（例如误写入的凭证）被丢弃", () => {
    resizeTo("list", 400);
    useLayout.getState().commit();
    useLayout.getState().toggle("left");
    const stored = Object.keys(window.localStorage).map((k) => window.localStorage.getItem(k) ?? "");
    expect(stored).toHaveLength(1);
    const value = JSON.parse(stored[0]!) as Record<string, Record<string, unknown>>;
    expect(Object.keys(value).sort()).toEqual(["collapsed", "widths"]);
    for (const group of Object.values(value)) for (const v of Object.values(group)) expect(["number", "boolean"]).toContain(typeof v);
    expect(stored[0]).not.toMatch(/api_?key|token|password|secret|@/i);
    expect(Object.keys(sanitizePrefs({ ...DEFAULT_PREFS, api_key: "sk-x", widths: { ...DEFAULT_PREFS.widths, secret: 1 } })).sort()).toEqual(["collapsed", "widths"]);
  });
});

// ---------- 渲染开销 ----------

describe("渲染开销的不变式", () => {
  it("I8 邮件列表无论多少行都只注册一个计时器（旧实现每个 DDL 徽章一个）", async () => {
    const now = Date.now();
    const emails = Array.from({ length: 200 }, (_, i) => ({
      id: `eml_${i}`, account_id: "acc", subject: `主题 ${i}`, sender: { name: `发件人 ${i}`, address: `a${i}@x.com` },
      date: new Date(now - i * 3_600_000).toISOString(), snippet: "摘要", is_read: false, has_attachments: false, ai_status: "done",
      ai: { category: "求职实习", summary: "", urgency: "high", ddl: new Date(now + i * 3_600_000).toISOString(), action_links: [], amount: null, needs_reply: true },
    })) as unknown as EmailSummary[];
    const spy = vi.spyOn(window, "setInterval");
    useData.setState({ emails, total: emails.length, listLoading: false });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => root.render(createElement(EmailList)));
    expect(host.querySelectorAll("[data-email-id], li, button").length).toBeGreaterThan(100);
    expect(spy.mock.calls.length).toBeLessThanOrEqual(1);
    await act(async () => root.unmount());
    spy.mockRestore();
  });

  it("I10 即使浏览器 scrollTo 返回 Promise（Chromium/WebView2），切换分类/过滤与卸载邮件列表也不会崩溃", async () => {
    const origScrollTo = Element.prototype.scrollTo;
    Element.prototype.scrollTo = vi.fn(() => Promise.resolve()) as unknown as typeof Element.prototype.scrollTo;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(createElement(EmailList)));
      for (const category of ["重要通知", "低优降噪", "求职实习", null] as const) {
        await act(async () => {
          useData.setState((s) => ({ filter: { ...s.filter, category } }));
        });
      }
      await act(async () => root.unmount());
    } finally {
      Element.prototype.scrollTo = origScrollTo;
      host.remove();
    }
  });
});
