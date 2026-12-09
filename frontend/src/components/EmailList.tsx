import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { BellOff, Download, Inbox, Paperclip } from "lucide-react";
import type { EmailSummary } from "../api/types";
import { cx, formatListTime, senderLabel, startOfDay } from "../lib/format";
import { EMPTY_FILTER, useData } from "../store/data";
import type { QuickView } from "../store/data";
import { useBusy } from "../store/ui";
import { Badge, Button, CategoryTag, Chevron, DdlTag, EmptyState, NeedsReplyTag, Segmented, Spinner, UrgencyTag, useClock } from "./ui";

const VIEWS: Array<{ value: QuickView; label: string; title: string }> = [
  { value: "all", label: "全部", title: "全部邮件" },
  { value: "unread", label: "未读", title: "只看未读" },
  { value: "urgent", label: "紧急", title: "只看紧急度为高的邮件" },
  { value: "reply", label: "待回复", title: "只看需要回复的邮件" },
];

const selectEmail = (id: string) => void useData.getState().selectEmail(id);

/** 一行邮件。列表时间只取决于“今天是哪天”，所以 today 只在跨天时变化；行组件按引用比较，选中切换只重渲染两行。 */
const EmailItem = memo(function EmailItem({ email, selected, today }: { email: EmailSummary; selected: boolean; today: number }) {
  const ai = email.ai;
  return (
    <button type="button" data-email-id={email.id} onClick={() => selectEmail(email.id)} aria-current={selected ? "true" : undefined}
      className={cx("relative block w-full border-b border-line px-3.5 py-2.5 text-left transition-colors", selected ? "bg-active" : "hover:bg-hover")}>
      {selected && <span className="absolute inset-y-0 left-0 w-0.5 bg-accent" aria-hidden />}
      <div className="flex items-center gap-2">
        <span className={cx("size-1.5 shrink-0 rounded-full", email.is_read ? "bg-transparent" : "bg-accent")} title={email.is_read ? "" : "未读"} />
        <span className={cx("min-w-0 flex-1 truncate text-[13px]", email.is_read ? "text-ink-2" : "font-semibold text-ink")}>{senderLabel(email.sender)}</span>
        {email.has_attachments && <Paperclip className="size-3 shrink-0 text-ink-3" aria-label="有附件" />}
        <span className="shrink-0 text-[11px] tabular text-ink-3">{formatListTime(email.date, today)}</span>
      </div>
      <div className={cx("mt-0.5 truncate pl-3.5 text-[13px]", email.is_read ? "text-ink-2" : "font-medium text-ink")}>{email.subject || "（无主题）"}</div>
      <div className="mt-0.5 line-clamp-2 pl-3.5 text-xs leading-snug text-ink-3">{ai?.summary ?? email.snippet}</div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1 pl-3.5">
        {ai ? (
          <>
            <CategoryTag category={ai.category} />
            <UrgencyTag urgency={ai.urgency} compact />
            {ai.ddl && <DdlTag ddl={ai.ddl} />}
            {ai.needs_reply && <NeedsReplyTag />}
          </>
        ) : (
          <Badge tone={email.ai_status === "failed" ? "danger" : "muted"}>{email.ai_status === "failed" ? "分类失败" : "待分类"}</Badge>
        )}
      </div>
    </button>
  );
});

function Skeleton() {
  return (
    <div className="space-y-px" aria-hidden>
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="border-b border-line px-3.5 py-3">
          <div className="h-3 w-1/3 rounded bg-active ma-pulse" />
          <div className="mt-2 h-3 w-4/5 rounded bg-active ma-pulse" />
          <div className="mt-2 h-3 w-2/3 rounded bg-hover ma-pulse" />
        </div>
      ))}
    </div>
  );
}

export function EmailList() {
  const emails = useData((s) => s.emails);
  const total = useData((s) => s.total);
  const loading = useData((s) => s.listLoading);
  const filter = useData((s) => s.filter);
  const selectedId = useData((s) => s.selectedId);
  const accountName = useData((s) => s.accounts.find((a) => a.id === s.filter.accountId)?.display_name);
  const { setFilter, refreshEmails, importDemo } = useData.getState();
  const importing = useBusy("import");
  const today = useClock(startOfDay);
  const [noiseOpen, setNoiseOpen] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  // 低优降噪默认折叠到列表底部（正在看这个分类时除外）
  const { main, noise } = useMemo(() => {
    if (filter.category === "低优降噪") return { main: emails, noise: [] };
    const noise = emails.filter((e) => e.ai?.category === "低优降噪");
    return { main: noise.length ? emails.filter((e) => e.ai?.category !== "低优降噪") : emails, noise };
  }, [emails, filter.category]);
  const showNoise = noiseOpen || noise.some((e) => e.id === selectedId);

  // 过滤条件变化后回到列表顶部（必须用语句块：Chromium/WebView2 的 scrollTo 会返回 Promise，不能被当成 effect 清理函数）
  useEffect(() => {
    listRef.current?.scrollTo({ top: 0 });
  }, [filter.accountId, filter.category, filter.view, filter.q]);

  const onKeyDown = (event: KeyboardEvent) => {
    if ((event.key !== "ArrowDown" && event.key !== "ArrowUp") || (event.target as HTMLElement).closest("input, textarea")) return;
    event.preventDefault();
    const visible = showNoise ? [...main, ...noise] : main;
    const index = visible.findIndex((e) => e.id === selectedId);
    const next = visible[event.key === "ArrowDown" ? Math.min(index + 1, visible.length - 1) : Math.max(index - 1, 0)];
    if (!next) return;
    selectEmail(next.id);
    listRef.current?.querySelector(`[data-email-id="${CSS.escape(next.id)}"]`)?.scrollIntoView({ block: "nearest" });
  };

  const filtered = filter.category !== null || filter.view !== "all" || filter.q.trim() !== "" || filter.accountId !== null;
  const rows = (list: EmailSummary[]) => list.map((email) => <EmailItem key={email.id} email={email} selected={email.id === selectedId} today={today} />);

  return (
    <section className="flex min-h-0 w-full flex-col border-r border-line bg-surface" aria-label="邮件列表">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-line px-3.5">
        <div className="min-w-0">
          <span className="truncate text-[13px] font-semibold text-ink">{filter.category ?? accountName ?? "全部邮件"}</span>
          <span className="ml-1.5 text-xs tabular text-ink-3">{total}</span>
        </div>
        <Segmented value={filter.view} options={VIEWS} onChange={(view) => void setFilter({ view })} />
      </div>

      <div ref={listRef} onKeyDown={onKeyDown} className="min-h-0 flex-1 overflow-y-auto">
        {loading && emails.length === 0 ? (
          <Skeleton />
        ) : emails.length === 0 ? (
          filtered ? (
            <EmptyState icon={<Inbox className="size-6" />} title="没有匹配的邮件" hint="换个分类或搜索词试试。" action={<Button size="sm" onClick={() => void setFilter(EMPTY_FILTER)}>清除全部过滤</Button>} />
          ) : (
            <EmptyState
              icon={<Inbox className="size-6" />}
              title="收件箱是空的"
              hint="添加邮箱账号并同步，或先导入 20 封演示邮件体验完整流程。"
              action={<Button variant="primary" busy={importing} icon={<Download className="size-3.5" />} onClick={() => void importDemo()}>导入演示邮件</Button>}
            />
          )
        ) : (
          <>
            {rows(main)}
            {noise.length > 0 && (
              <div className="border-b border-line bg-panel">
                <button type="button" onClick={() => setNoiseOpen((v) => !v)} aria-expanded={showNoise} className="flex w-full items-center gap-2 px-3.5 py-2 text-left text-xs text-ink-2 hover:bg-hover">
                  <Chevron open={showNoise} className="size-3.5 text-ink-3" />
                  <BellOff className="size-3.5 shrink-0 text-ink-3" />
                  <span className="font-medium">低优降噪</span>
                  <span className="tabular text-ink-3">{noise.length} 封已折叠</span>
                </button>
                {showNoise && rows(noise)}
              </div>
            )}
            {emails.length < total && (
              <div className="flex justify-center py-3">
                <Button size="sm" variant="ghost" busy={loading} onClick={() => void refreshEmails({ append: true })}>
                  加载更多（已显示 {emails.length} / {total}）
                </Button>
              </div>
            )}
            {loading && emails.length > 0 && emails.length >= total && (
              <div className="flex justify-center py-2">
                <Spinner className="text-ink-3" />
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
