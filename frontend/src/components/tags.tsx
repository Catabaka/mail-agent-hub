import { AlarmClock, Flame, Reply } from "lucide-react";
import type { Category, Urgency } from "../api/types";
import { cx } from "../lib/cx";
import { countdown, formatShort } from "../lib/format";
import type { CountdownTone } from "../lib/format";
import { useNow } from "../lib/useNow";

export const CATEGORY_STYLE: Record<Category, { dot: string; text: string; soft: string }> = {
  求职实习: { dot: "bg-cat-job", text: "text-cat-job", soft: "bg-cat-job-soft" },
  学业科研: { dot: "bg-cat-academic", text: "text-cat-academic", soft: "bg-cat-academic-soft" },
  账单发票: { dot: "bg-cat-billing", text: "text-cat-billing", soft: "bg-cat-billing-soft" },
  重要通知: { dot: "bg-cat-important", text: "text-cat-important", soft: "bg-cat-important-soft" },
  低优降噪: { dot: "bg-cat-low", text: "text-cat-low", soft: "bg-cat-low-soft" },
};

export function CategoryDot({ category, className }: { category: Category; className?: string }) {
  return <span className={cx("inline-block size-2 shrink-0 rounded-full", CATEGORY_STYLE[category].dot, className)} aria-hidden />;
}

export function CategoryTag({ category, className }: { category: Category; className?: string }) {
  const style = CATEGORY_STYLE[category];
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-px text-[11px] font-medium leading-[18px]", style.soft, style.text, className)}>
      <span className={cx("size-1.5 rounded-full", style.dot)} aria-hidden />
      {category}
    </span>
  );
}

const URGENCY_TEXT: Record<Urgency, string> = { high: "紧急", medium: "较急", low: "不急" };

export function UrgencyTag({ urgency, compact }: { urgency: Urgency; compact?: boolean }) {
  if (urgency === "low" && compact) return null;
  const style =
    urgency === "high" ? "bg-danger-soft text-danger" : urgency === "medium" ? "bg-warn-soft text-warn" : "bg-active text-ink-3";
  return (
    <span className={cx("inline-flex items-center gap-0.5 whitespace-nowrap rounded px-1.5 py-px text-[11px] font-medium leading-[18px]", style)} title={`紧急度：${URGENCY_TEXT[urgency]}`}>
      {urgency === "high" && <Flame className="size-3" aria-hidden />}
      {URGENCY_TEXT[urgency]}
    </span>
  );
}

const TONE_STYLE: Record<CountdownTone, string> = {
  overdue: "bg-danger-soft text-danger",
  urgent: "bg-danger-soft text-danger",
  soon: "bg-warn-soft text-warn",
  later: "bg-active text-ink-2",
};

export function DdlTag({ ddl, withDate }: { ddl: string; withDate?: boolean }) {
  const now = useNow();
  const result = countdown(ddl, now);
  if (!result.text) return null;
  return (
    <span
      className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-px text-[11px] font-medium leading-[18px] tabular", TONE_STYLE[result.tone])}
      title={`DDL：${formatShort(ddl)}`}
    >
      <AlarmClock className="size-3" aria-hidden />
      {withDate ? `${formatShort(ddl)} · ${result.text}` : result.text}
    </span>
  );
}

export function NeedsReplyTag() {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded bg-info-soft px-1.5 py-px text-[11px] font-medium leading-[18px] text-info" title="需要回复">
      <Reply className="size-3" aria-hidden />
      待回复
    </span>
  );
}
