import { create } from "zustand";
import { isAbort, errorMessage } from "../api/client";

export type DialogName = "mcp" | "rules" | "llm" | "account";

export interface Toast {
  id: number;
  kind: "ok" | "err" | "info";
  text: string;
}

export interface ConfirmRequest {
  title: string;
  body: string;
  confirmLabel: string;
  danger?: boolean;
  resolve: (ok: boolean) => void;
}

interface UiState {
  dialog: DialogName | null;
  toasts: Toast[];
  busy: Record<string, boolean>;
  confirmRequest: ConfirmRequest | null;
  rightTab: "chat" | "approvals";
  openDialog: (name: DialogName) => void;
  closeDialog: () => void;
  setRightTab: (tab: "chat" | "approvals") => void;
  pushToast: (kind: Toast["kind"], text: string) => void;
  dismissToast: (id: number) => void;
  setBusy: (key: string, value: boolean) => void;
  ask: (options: Omit<ConfirmRequest, "resolve">) => Promise<boolean>;
  answerConfirm: (ok: boolean) => void;
}

let toastId = 1;

export const useUi = create<UiState>((set, get) => ({
  dialog: null,
  toasts: [],
  busy: {},
  confirmRequest: null,
  rightTab: "chat",
  openDialog: (name) => set({ dialog: name }),
  closeDialog: () => set({ dialog: null }),
  setRightTab: (rightTab) => set({ rightTab }),
  pushToast: (kind, text) => {
    const id = toastId++;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { id, kind, text }] }));
    window.setTimeout(() => get().dismissToast(id), kind === "err" ? 8000 : 4200);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  setBusy: (key, value) =>
    set((s) => {
      const busy = { ...s.busy };
      if (value) busy[key] = true;
      else delete busy[key];
      return { busy };
    }),
  ask: (options) =>
    new Promise<boolean>((resolve) => {
      get().confirmRequest?.resolve(false);
      set({ confirmRequest: { ...options, resolve } });
    }),
  answerConfirm: (ok) => {
    const request = get().confirmRequest;
    set({ confirmRequest: null });
    request?.resolve(ok);
  },
}));

export const toast = {
  ok: (text: string) => useUi.getState().pushToast("ok", text),
  err: (text: string) => useUi.getState().pushToast("err", text),
  info: (text: string) => useUi.getState().pushToast("info", text),
};

/** 把异常转成错误提示（用户主动取消的不提示）。 */
export function report(error: unknown, prefix?: string): void {
  if (isAbort(error)) return;
  const text = errorMessage(error);
  toast.err(prefix ? `${prefix}：${text}` : text);
}

/** 运行一个带忙碌标记的异步动作。 */
export async function withBusy<T>(key: string, task: () => Promise<T>): Promise<T | undefined> {
  const { setBusy } = useUi.getState();
  setBusy(key, true);
  try {
    return await task();
  } catch (error) {
    report(error);
    return undefined;
  } finally {
    setBusy(key, false);
  }
}
