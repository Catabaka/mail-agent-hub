import { useSyncExternalStore } from "react";
import { create } from "zustand";
import { COLLAPSED_BAR, DEFAULT_PREFS, LIMITS, fitWidths, resizeColumn, sanitizePrefs } from "../lib/layout";
import type { ColumnKey, Prefs } from "../lib/layout";

// 这是前端唯一使用 localStorage 的地方，只存分栏宽度与折叠状态（纯数字和布尔值）；
// 任何凭证、邮件内容都不得写进来（tests/test_frontend_contract.py 会检查）。
const STORAGE_KEY = "mailagent.layout.v1";
const ONBOARDING_KEY = "mailagent.onboarding.done.v1";

export function hasCompletedOnboarding(): boolean {
  try { return window.localStorage.getItem(ONBOARDING_KEY) === "1"; } catch { return false; }
}

export function completeOnboarding(): void {
  try { window.localStorage.setItem(ONBOARDING_KEY, "1"); } catch { /* unavailable storage */ }
}

export function shouldAutoOpenOnboarding(done: boolean, llmConfigured: boolean | null, workspace: "live" | "demo" | null, accountCount: number | null): boolean {
  return !done && (llmConfigured === false || (workspace === "live" && accountCount === 0));
}

function load(): Prefs {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? sanitizePrefs(JSON.parse(raw)) : DEFAULT_PREFS;
  } catch {
    return DEFAULT_PREFS; // 存储被禁用或内容损坏：用默认布局
  }
}

function save({ widths, collapsed }: Prefs): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ widths, collapsed }));
  } catch {
    /* 存不了就算了，本次会话内仍然有效 */
  }
}

interface LayoutState extends Prefs {
  dragging: boolean;
  /** 拖拽过程中实时更新（不落盘）；松手时调用 commit */
  setWidth: (key: ColumnKey, width: number) => void;
  commit: () => void;
  reset: (key: ColumnKey) => void;
  toggle: (side: "left" | "right") => void;
  setDragging: (dragging: boolean) => void;
}

export const useLayout = create<LayoutState>((set, get) => ({
  ...load(),
  dragging: false,
  setWidth: (key, width) => set((s) => ({ widths: { ...s.widths, [key]: width } })),
  commit: () => save(get()),
  reset: (key) => {
    set((s) => ({ widths: { ...s.widths, [key]: LIMITS[key].def } }));
    save(get());
  },
  toggle: (side) => {
    set((s) => ({ collapsed: { ...s.collapsed, [side]: !s.collapsed[side] } }));
    save(get());
  },
  setDragging: (dragging) => set({ dragging }),
}));

const subscribeViewport = (callback: () => void) => {
  window.addEventListener("resize", callback);
  return () => window.removeEventListener("resize", callback);
};

export const useViewportWidth = (): number => useSyncExternalStore(subscribeViewport, () => window.innerWidth, () => 1440);

export interface Columns {
  /** 各栏展开时的实际宽度（已按窗口宽度收缩） */
  widths: Record<ColumnKey, number>;
  collapsed: { left: boolean; right: boolean };
  /** 各栏当前占据的宽度：折叠的栏为 0，TopBar 另用 leftBar */
  shown: Record<ColumnKey, number>;
  leftBar: number;
  viewport: number;
}

export function useColumns(): Columns {
  const widths = useLayout((s) => s.widths);
  const collapsed = useLayout((s) => s.collapsed);
  const viewport = useViewportWidth();
  const fitted = fitWidths({ widths, collapsed }, viewport);
  return {
    widths: fitted,
    collapsed,
    shown: { left: collapsed.left ? 0 : fitted.left, list: fitted.list, right: collapsed.right ? 0 : fitted.right },
    leftBar: collapsed.left ? COLLAPSED_BAR : fitted.left,
    viewport,
  };
}

/** 拖拽 / 键盘调整时的目标宽度（含边界与给详情区留位）。 */
export function resizeTo(key: ColumnKey, wanted: number): number {
  const { widths, collapsed } = useLayout.getState();
  return resizeColumn(key, wanted, { widths, collapsed }, window.innerWidth);
}
