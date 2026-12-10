import { create } from "zustand";
import { errorMessage, isAbort } from "../api/client";

export type DialogName = "mcp" | "rules" | "llm" | "account" | "onboarding";
export type RightTab = "chat" | "approvals";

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
  rightTab: RightTab;
  openDialog: (name: DialogName) => void;
  closeDialog: () => void;
  setRightTab: (tab: RightTab) => void;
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
  openDialog: (dialog) => set({ dialog }),
  closeDialog: () => set({ dialog: null }),
  setRightTab: (rightTab) => set({ rightTab }),
  pushToast: (kind, text) => {
    const id = toastId++;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { id, kind, text }] }));
    window.setTimeout(() => get().dismissToast(id), kind === "err" ? 8000 : 4200);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  setBusy: (key, value) => set((s) => ({ busy: without(s.busy, key, value || undefined) })),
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

/** 返回把 key 设成 value（undefined = 删除）后的新对象。 */
export function without<V>(record: Record<string, V>, key: string, value?: V): Record<string, V> {
  const next = { ...record };
  if (value === undefined) delete next[key];
  else next[key] = value;
  return next;
}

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

/** 运行一个带忙碌标记的异步动作；失败时提示并返回 undefined。 */
export async function withBusy<T>(key: string, task: () => Promise<T>, prefix?: string): Promise<T | undefined> {
  useUi.getState().setBusy(key, true);
  try {
    return await task();
  } catch (error) {
    report(error, prefix);
    return undefined;
  } finally {
    useUi.getState().setBusy(key, false);
  }
}

/** 选择器：某个全局忙碌标记是否在进行中。 */
export const useBusy = (key: string) => useUi((s) => s.busy[key] === true);
