// 分栏宽度的纯逻辑：默认值、边界、窗口放不下时的收缩、偏好的校验。
// 不碰浏览器存储 / DOM，方便单元测试；持久化在 store/layout.ts。

export type ColumnKey = "left" | "list" | "right";

export const LIMITS: Record<ColumnKey, { min: number; max: number; def: number }> = {
  left: { min: 180, max: 360, def: 224 },
  list: { min: 260, max: 560, def: 340 },
  right: { min: 300, max: 720, def: 380 },
};

/** 邮件详情区（中间唯一自适应的一栏）至少保留的宽度：再挤就收缩两侧栏。 */
export const DETAIL_MIN = 420;
export const COLLAPSED_BAR = 52;
export const KEYBOARD_STEP = 16;

export interface Prefs {
  widths: Record<ColumnKey, number>;
  collapsed: { left: boolean; right: boolean };
}

export const DEFAULT_PREFS: Prefs = {
  widths: { left: LIMITS.left.def, list: LIMITS.list.def, right: LIMITS.right.def },
  collapsed: { left: false, right: false },
};

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), Math.max(min, max));

export function clampToLimits(key: ColumnKey, width: number): number {
  const { min, max } = LIMITS[key];
  return Math.round(clamp(Number.isFinite(width) ? width : LIMITS[key].def, min, max));
}

/** 读取到的偏好可能来自旧版本或被手工改坏：逐项校验，坏的回默认值。 */
export function sanitizePrefs(raw: unknown): Prefs {
  const value = (typeof raw === "object" && raw !== null ? raw : {}) as { widths?: Record<string, unknown>; collapsed?: Record<string, unknown> };
  const widths = { ...DEFAULT_PREFS.widths };
  for (const key of Object.keys(widths) as ColumnKey[]) {
    const candidate = value.widths?.[key];
    if (typeof candidate === "number" && Number.isFinite(candidate)) widths[key] = clampToLimits(key, candidate);
  }
  return {
    widths,
    collapsed: { left: value.collapsed?.left === true, right: value.collapsed?.right === true },
  };
}

function activeKeys(collapsed: Prefs["collapsed"]): ColumnKey[] {
  return (["left", "list", "right"] as const).filter((key) => key === "list" || !collapsed[key as "left" | "right"]);
}

/** 窗口放不下时依次收缩 邮件列表 → 右栏 → 左栏（不低于各自的下限），保证详情区有位置。 */
export function fitWidths(prefs: Prefs, viewport: number): Record<ColumnKey, number> {
  const widths = { left: clampToLimits("left", prefs.widths.left), list: clampToLimits("list", prefs.widths.list), right: clampToLimits("right", prefs.widths.right) };
  const active = activeKeys(prefs.collapsed);
  let overflow = active.reduce((sum, key) => sum + widths[key], 0) + DETAIL_MIN - viewport;
  for (const key of ["list", "right", "left"] as const) {
    if (overflow <= 0) break;
    if (!active.includes(key)) continue;
    const cut = Math.min(overflow, widths[key] - LIMITS[key].min);
    widths[key] -= cut;
    overflow -= cut;
  }
  return widths;
}

/** 拖拽某一栏时它最多能有多宽：自身上限，以及给详情区和其他栏留出位置之后剩下的。 */
export function maxWidthFor(key: ColumnKey, prefs: Prefs, viewport: number): number {
  const fitted = fitWidths(prefs, viewport);
  const others = activeKeys(prefs.collapsed)
    .filter((other) => other !== key)
    .reduce((sum, other) => sum + fitted[other], 0);
  return Math.max(LIMITS[key].min, Math.min(LIMITS[key].max, viewport - DETAIL_MIN - others));
}

export function resizeColumn(key: ColumnKey, wanted: number, prefs: Prefs, viewport: number): number {
  return Math.round(clamp(wanted, LIMITS[key].min, maxWidthFor(key, prefs, viewport)));
}
