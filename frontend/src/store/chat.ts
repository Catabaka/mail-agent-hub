import { create } from "zustand";
import { ApiError, api, isAbort } from "../api/client";
import { streamChat } from "../api/sse";
import type { ChatSession, ErrorBody, FinishReason } from "../api/types";
import { appendBlock, buildBlocks, finishReasonOf } from "../lib/chatBlocks";
import type { Block } from "../lib/chatBlocks";
import { useData } from "./data";
import { report } from "./ui";

/** 一轮对话。助手消息直接保存归并好的块（逐事件增量更新），不再保留原始事件数组。 */
export interface Turn {
  id: string;
  role: "user" | "assistant";
  text: string;
  blocks: Block[];
  finish: FinishReason | null;
  status: "streaming" | "done" | "aborted";
}

interface ChatState {
  turns: Turn[];
  sessionId: string | null;
  sessions: ChatSession[];
  streaming: boolean;
  loading: boolean;
  includeEmail: boolean;
  /** 当前这一轮流的控制器；不变式：streaming === (controller !== null) */
  controller: AbortController | null;
  setIncludeEmail: (value: boolean) => void;
  loadSessions: () => Promise<void>;
  newSession: () => void;
  openSession: (id: string) => Promise<void>;
  deleteSession: (id: string) => Promise<void>;
  send: (text: string, options?: { emailId?: string | null }) => Promise<void>;
  stop: () => void;
  reset: () => void;
}

let turnCounter = 0;

const localError = (error: unknown): ErrorBody =>
  error instanceof ApiError
    ? { code: error.code as ErrorBody["code"], message: error.message, details: error.details }
    : { code: "INTERNAL_ERROR", message: error instanceof Error ? error.message : String(error), details: null };

export const useChat = create<ChatState>((set, get) => {
  const patchTurn = (id: string, update: (turn: Turn) => Partial<Turn>) => set((s) => ({ turns: s.turns.map((t) => (t.id === id ? { ...t, ...update(t) } : t)) }));
  /** 中止当前流并清空对话；被中止的流随后不会再改动状态（见 send 里对 controller 的比对）。 */
  const clear = (extra: Partial<ChatState> = {}) => {
    get().controller?.abort();
    set({ turns: [], sessionId: null, streaming: false, controller: null, ...extra });
  };

  return {
    turns: [],
    sessionId: null,
    sessions: [],
    streaming: false,
    loading: false,
    includeEmail: true,
    controller: null,

    setIncludeEmail: (includeEmail) => set({ includeEmail }),

    loadSessions: async () => {
      try {
        set({ sessions: (await api.listSessions()).items });
      } catch (error) {
        report(error, "加载会话列表失败");
      }
    },

    newSession: () => clear(),

    openSession: async (id) => {
      if (get().streaming) return;
      set({ loading: true });
      try {
        const detail = await api.getSession(id);
        set({
          sessionId: detail.id,
          turns: detail.messages.map((m) => ({ id: m.id, role: m.role, text: m.role === "user" ? m.content : "", blocks: buildBlocks(m.events), finish: finishReasonOf(m.events), status: "done" as const })),
        });
        for (const message of detail.messages) for (const event of message.events) if (event.type === "approval_required") useData.getState().upsertApproval(event.approval);
        void useData.getState().refreshApprovals();
      } catch (error) {
        report(error, "打开会话失败");
      } finally {
        set({ loading: false });
      }
    },

    deleteSession: async (id) => {
      try {
        await api.deleteSession(id);
        if (get().sessionId === id) get().newSession();
        await get().loadSessions();
        void useData.getState().refreshApprovals();
      } catch (error) {
        report(error, "删除会话失败");
      }
    },

    send: async (text, options) => {
      const message = text.trim();
      if (!message || get().streaming) return;
      const data = useData.getState();
      const emailId = options?.emailId !== undefined ? options.emailId : get().includeEmail ? data.selectedId : null;
      const controller = new AbortController();
      const live = () => get().controller === controller; // 新对话 / 重置之后，这条旧流不再写任何状态
      const id = `a${++turnCounter}`;
      set((s) => ({
        turns: [...s.turns, { id: `u${++turnCounter}`, role: "user", text: message, blocks: [], finish: null, status: "done" }, { id, role: "assistant", text: "", blocks: [], finish: null, status: "streaming" }],
        streaming: true,
        controller,
      }));
      try {
        const request = { session_id: get().sessionId, message, context: { account_id: data.filter.accountId, email_ids: emailId ? [emailId] : [] } };
        await streamChat(
          request,
          (event) => {
            if (!live()) return;
            if (event.type === "session") set({ sessionId: event.session_id });
            if (event.type === "approval_required") useData.getState().upsertApproval(event.approval);
            patchTurn(id, (t) => ({ blocks: appendBlock(t.blocks, event), finish: event.type === "done" ? event.finish_reason : t.finish }));
          },
          controller.signal,
        );
        if (live()) patchTurn(id, () => ({ status: controller.signal.aborted ? "aborted" : "done" }));
      } catch (error) {
        if (live()) patchTurn(id, (t) => (isAbort(error) ? { status: "aborted" } : { status: "done", blocks: [...t.blocks, { kind: "error", error: localError(error) }] }));
      } finally {
        if (live()) set({ streaming: false, controller: null });
        void get().loadSessions();
        void useData.getState().refreshApprovals();
      }
    },

    stop: () => get().controller?.abort(),

    reset: () => {
      clear({ sessions: [] });
      void get().loadSessions();
    },
  };
});
