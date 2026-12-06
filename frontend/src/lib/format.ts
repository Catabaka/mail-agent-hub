import type { Money } from "../api/types";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function startOfDay(ms: number): number {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

/** 列表时间：今天 HH:mm；昨天；今年 M月D日；更早 YYYY/M/D。 */
export function formatListTime(iso: string, now: number = Date.now()): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const d = new Date(t);
  const diffDays = Math.round((startOfDay(now) - startOfDay(t)) / DAY);
  if (diffDays === 0) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (diffDays === 1) return "昨天";
  if (d.getFullYear() === new Date(now).getFullYear()) return `${d.getMonth() + 1}月${d.getDate()}日`;
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
}

/** 完整时间：2026年12月5日 09:12 */
export function formatFull(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const d = new Date(t);
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 短日期时间：12月5日 09:12 */
export function formatShort(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const d = new Date(t);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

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
  if (Number.isNaN(target)) return { text: "", tone: "later", ms: 0 };
  if (ms < 0) return { text: `已逾期 ${span(ms)}`, tone: "overdue", ms };
  const tone: CountdownTone = ms < DAY ? "urgent" : ms < 3 * DAY ? "soon" : "later";
  return { text: `还剩 ${span(ms)}`, tone, ms };
}

export function formatMoney(money: Money): string {
  const symbols: Record<string, string> = { CNY: "¥", USD: "$", EUR: "€", GBP: "£", JPY: "JP¥", HKD: "HK$" };
  const symbol = symbols[money.currency];
  const value = money.value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return symbol ? `${symbol}${value}` : `${value} ${money.currency}`;
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

export function hostOf(url: string): string {
  if (/^mailto:/i.test(url)) return url.replace(/^mailto:/i, "").split("?")[0] ?? url;
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

export function senderLabel(sender: { name: string; address: string }): string {
  return sender.name.trim() || sender.address;
}

export function initialOf(text: string): string {
  const trimmed = text.trim();
  return trimmed ? Array.from(trimmed)[0]!.toUpperCase() : "?";
}
