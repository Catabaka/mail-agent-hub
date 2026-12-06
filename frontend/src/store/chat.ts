import { create } from "zustand";
import { ApiError, api, isAbort } from "../api/client";
import { streamChat } from "../api/sse";
import type { AgentEvent, ChatSession, ErrorBody } from "../api/types";
import { useData } from "./data";
import { report } from "./ui";

export interface Turn {
  id: string;
  role: "user" | "assistant";
  text: string;
  events: AgentEvent[];
  status: "streaming" | "done" | "aborted";
}

interface ChatState {
  turns: Turn[];
  sessionId: string | null;
  sessions: ChatSession[];
  streaming: boolean;
  loading: boolean;
  includeEmail: boolean;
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

function localError(error: unknown): ErrorBody {
  if (error instanceof ApiError) return { code: error.code as ErrorBody["code"], message: error.message, details: error.details };
  return { code: "INTERNAL_ERROR", message: error instanceof Error ? error.message : String(error), details: null };
}

export const useChat = create<ChatState>((set, get) => {
  function patchTurn(id: string, update: (turn: Turn) => Turn): void {
    set((s) => ({ turns: s.turns.map((t) => (t.id === id ? update(t) : t)) }));
  }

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

    newSession: () => {
      get().controller?.abort();
      set({ turns: [], sessionId: null, streaming: false, controller: null });
    },

    openSession: async (id) => {
      if (get().streaming) return;
      set({ loading: true });
      try {
        const detail = await api.getSession(id);
        set({
          sessionId: detail.id,
          turns: detail.messages.map((m) => ({ id: m.id, role: m.role, text: m.role === "user" ? m.content : "", events: m.events, status: "done" as const })),
        });
        for (const message of detail.messages) {
          for (const event of message.events) if (event.type === "approval_required") useData.getState().upsertApproval(event.approval);
        }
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
      const userTurn: Turn = { id: `u${++turnCounter}`, role: "user", text: message, events: [], status: "done" };
      const assistantTurn: Turn = { id: `a${++turnCounter}`, role: "assistant", text: "", events: [], status: "streaming" };
      set((s) => ({ turns: [...s.turns, userTurn, assistantTurn], streaming: true, controller }));

      const push = (event: AgentEvent) => patchTurn(assistantTurn.id, (t) => ({ ...t, events: [...t.events, event] }));
      try {
        await streamChat(
          {
            session_id: get().sessionId,
            message,
            context: { account_id: data.filter.accountId, email_ids: emailId ? [emailId] : [] },
          },
          {
            onEvent: (event) => {
              if (event.type === "session") set({ sessionId: event.session_id });
              if (event.type === "approval_required") useData.getState().upsertApproval(event.approval);
              push(event);
            },
          },
          controller.signal,
        );
        patchTurn(assistantTurn.id, (t) => ({ ...t, status: "done" }));
      } catch (error) {
        if (isAbort(error)) {
          patchTurn(assistantTurn.id, (t) => ({ ...t, status: "aborted" }));
        } else {
          const seq = Math.max(-1, ...get().turns.flatMap((t) => (t.id === assistantTurn.id ? t.events.map((e) => e.seq) : []))) + 1;
          push({ type: "error", session_id: get().sessionId ?? "", seq, error: localError(error) });
          patchTurn(assistantTurn.id, (t) => ({ ...t, status: "done" }));
        }
      } finally {
        set({ streaming: false, controller: null });
        void get().loadSessions();
        void useData.getState().refreshApprovals();
      }
    },

    stop: () => {
      get().controller?.abort();
    },

    reset: () => {
      get().controller?.abort();
      set({ turns: [], sessionId: null, sessions: [], streaming: false, controller: null });
      void get().loadSessions();
    },
  };
});
