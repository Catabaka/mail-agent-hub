import type { Money } from "../api/types";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const pad = (n: number) => String(n).padStart(2, "0");

export const cx = (...parts: Array<string | false | null | undefined>): string => parts.filter(Boolean).join(" ");

/** 徽章底色 / 字色，全站共用。 */
export const TONE = {
  neutral: "bg-active text-ink-2",
  muted: "bg-active text-ink-3",
  danger: "bg-danger-soft text-danger",
  warn: "bg-warn-soft text-warn",
  ok: "bg-ok-soft text-ok",
  info: "bg-info-soft text-info",
} as const;
export type Tone = keyof typeof TONE;

// 外部链接：桌面端经 pywebview 的 js_api 交给系统浏览器；网页端用 noopener 新标签页。只放行 http/https/mailto。
const SAFE_URL = /^(?:https?:\/\/|mailto:)\S+$/i;
export const isSafeExternalUrl = (url: string): boolean => SAFE_URL.test(url);

export function openExternal(url: string): void {
  if (!isSafeExternalUrl(url)) return;
  const open = (window as { pywebview?: { api?: { open_external?: (url: string) => unknown } } }).pywebview?.api?.open_external;
  if (typeof open === "function") void Promise.resolve(open(url)).catch(() => undefined);
  else window.open(url, "_blank", "noopener,noreferrer");
}

export function startOfDay(ms: number): number {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

// 列表里成百上千次调用共用同一个 now：今天 / 昨天的边界只算一次（按本地日历，夏令时安全）。
let bounds = { now: NaN, today: 0, tomorrow: 0, yesterday: 0, year: 0 };

/** 列表时间：今天 HH:mm；昨天；今年 M月D日；更早 YYYY/M/D。 */
export function formatListTime(iso: string, now: number = Date.now()): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  if (bounds.now !== now) {
    const today = startOfDay(now);
    bounds = { now, today, tomorrow: startOfDay(today + DAY + 2 * HOUR), yesterday: startOfDay(today - 1), year: new Date(now).getFullYear() };
  }
  const d = new Date(t);
  if (t >= bounds.today && t < bounds.tomorrow) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (t >= bounds.yesterday && t < bounds.today) return "昨天";
  if (d.getFullYear() === bounds.year) return `${d.getMonth() + 1}月${d.getDate()}日`;
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
}

function dateTime(iso: string | null | undefined, withYear: boolean): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const d = new Date(t);
  return `${withYear ? `${d.getFullYear()}年` : ""}${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
/** 完整时间：2026年12月5日 09:12 */
export const formatFull = (iso: string | null | undefined) => dateTime(iso, true);
/** 短日期时间：12月5日 09:12 */
export const formatShort = (iso: string | null | undefined) => dateTime(iso, false);

export type CountdownTone = "overdue" | "urgent" | "soon" | "later";
export interface Countdown {
  text: string;
  tone: CountdownTone;
  ms: number;
}

function span(ms: number): string {
  const abs = Math.abs(ms);
  if (abs < HOUR) return `${Math.max(1, Math.floor(abs / MINUTE))} 分钟`;
  if (abs < DAY) return `${Math.floor(abs / HOUR)} 小时`;
  const days = Math.floor(abs / DAY);
  const hours = Math.floor((abs % DAY) / HOUR);
  return days < 3 && hours > 0 ? `${days} 天 ${hours} 小时` : `${days} 天`;
}

/** DDL 倒计时：已逾期（红）/ 24 小时内（红）/ 3 天内（琥珀）/ 更远（灰）。 */
export function countdown(iso: string, now: number = Date.now()): Countdown {
  const target = Date.parse(iso);
  const ms = target - now;
  if (Number.isNaN(ms)) return { text: "", tone: "later", ms: 0 };
  if (ms < 0) return { text: `已逾期 ${span(ms)}`, tone: "overdue", ms };
  return { text: `还剩 ${span(ms)}`, tone: ms < DAY ? "urgent" : ms < 3 * DAY ? "soon" : "later", ms };
}

export const COUNTDOWN_TONE: Record<CountdownTone, Tone> = { overdue: "danger", urgent: "danger", soon: "warn", later: "neutral" };

const SYMBOLS: Record<string, string> = { CNY: "¥", USD: "$", EUR: "€", GBP: "£", JPY: "JP¥", HKD: "HK$" };
export function formatMoney(money: Money): string {
  const value = money.value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const symbol = SYMBOLS[money.currency];
  return symbol ? `${symbol}${value}` : `${value} ${money.currency}`;
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  return size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`;
}

export function hostOf(url: string): string {
  if (/^mailto:/i.test(url)) return url.replace(/^mailto:/i, "").split("?")[0] ?? url;
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

export const senderLabel = (sender: { name: string; address: string }): string => sender.name.trim() || sender.address;

export function initialOf(text: string): string {
  const trimmed = text.trim();
  return trimmed ? Array.from(trimmed)[0]!.toUpperCase() : "?";
}
