import { useEffect, useMemo, useRef, useState } from "react";
import { BellOff, ChevronRight, Download, Inbox, Paperclip } from "lucide-react";
import type { EmailSummary } from "../api/types";
import { cx } from "../lib/cx";
import { formatListTime, senderLabel } from "../lib/format";
import { useNow } from "../lib/useNow";
import { useData } from "../store/data";
import type { QuickView } from "../store/data";
import { useUi } from "../store/ui";
import { CategoryTag, DdlTag, NeedsReplyTag, UrgencyTag } from "./tags";
import { Button, EmptyState, Segmented, Spinner } from "./ui";

const VIEWS: Array<{ value: QuickView; label: string; title: string }> = [
  { value: "all", label: "全部", title: "全部邮件" },
  { value: "unread", label: "未读", title: "只看未读" },
  { value: "urgent", label: "紧急", title: "只看紧急度为高的邮件" },
  { value: "reply", label: "待回复", title: "只看需要回复的邮件" },
];

function EmailItem({ email, selected, now, onSelect }: { email: EmailSummary; selected: boolean; now: number; onSelect: () => void }) {
  const ai = email.ai;
  return (
    <button
      type="button"
      data-email-id={email.id}
      onClick={onSelect}
      aria-current={selected ? "true" : undefined}
      className={cx(
        "relative block w-full border-b border-line px-3.5 py-2.5 text-left transition-colors",
        selected ? "bg-active" : "hover:bg-hover",
      )}
    >
      {selected && <span className="absolute inset-y-0 left-0 w-0.5 bg-accent" aria-hidden />}
      <div className="flex items-center gap-2">
        <span className={cx("size-1.5 shrink-0 rounded-full", email.is_read ? "bg-transparent" : "bg-accent")} title={email.is_read ? "" : "未读"} />
        <span className={cx("min-w-0 flex-1 truncate text-[13px]", email.is_read ? "text-ink-2" : "font-semibold text-ink")}>{senderLabel(email.sender)}</span>
        {email.has_attachments && <Paperclip className="size-3 shrink-0 text-ink-3" aria-label="有附件" />}
        <span className="shrink-0 text-[11px] tabular text-ink-3">{formatListTime(email.date, now)}</span>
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
        ) : email.ai_status === "failed" ? (
          <span className="rounded bg-danger-soft px-1.5 py-px text-[11px] font-medium text-danger">分类失败</span>
        ) : (
          <span className="rounded bg-active px-1.5 py-px text-[11px] font-medium text-ink-3">待分类</span>
        )}
      </div>
    </button>
  );
}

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
  const accounts = useData((s) => s.accounts);
  const selectEmail = useData((s) => s.selectEmail);
  const setFilter = useData((s) => s.setFilter);
  const refreshEmails = useData((s) => s.refreshEmails);
  const importDemo = useData((s) => s.importDemo);
  const importing = useUi((s) => s.busy["import"] === true);
  const now = useNow();
  const [noiseOpen, setNoiseOpen] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  const foldNoise = filter.category !== "低优降噪";
  const { main, noise } = useMemo(() => {
    if (!foldNoise) return { main: emails, noise: [] as EmailSummary[] };
    return {
      main: emails.filter((e) => e.ai?.category !== "低优降噪"),
      noise: emails.filter((e) => e.ai?.category === "低优降噪"),
    };
  }, [emails, foldNoise]);
  const selectedInNoise = noise.some((e) => e.id === selectedId);
  const showNoise = noiseOpen || selectedInNoise;

  // 过滤条件变化后回到列表顶部
  useEffect(() => {
    listRef.current?.scrollTo({ top: 0 });
  }, [filter.accountId, filter.category, filter.view, filter.q]);

  const visible = useMemo(() => (showNoise ? [...main, ...noise] : main), [main, noise, showNoise]);

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    if ((event.target as HTMLElement).closest("input, textarea")) return;
    event.preventDefault();
    const index = visible.findIndex((e) => e.id === selectedId);
    const next = visible[event.key === "ArrowDown" ? Math.min(index + 1, visible.length - 1) : Math.max(index - 1, 0)];
    if (next) {
      void selectEmail(next.id);
      listRef.current?.querySelector<HTMLElement>(`[data-email-id="${next.id}"]`)?.scrollIntoView({ block: "nearest" });
    }
  };

  const account = filter.accountId ? accounts.find((a) => a.id === filter.accountId) : null;
  const title = filter.category ?? (account ? account.display_name : "全部邮件");
  const filtered = filter.category !== null || filter.view !== "all" || filter.q.trim() !== "" || filter.accountId !== null;

  return (
    <section className="flex min-h-0 w-[clamp(290px,23vw,348px)] shrink-0 flex-col border-r border-line bg-surface" aria-label="邮件列表">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-line px-3.5">
        <div className="min-w-0">
          <span className="truncate text-[13px] font-semibold text-ink">{title}</span>
          <span className="ml-1.5 text-xs tabular text-ink-3">{total}</span>
        </div>
        <Segmented value={filter.view} options={VIEWS} onChange={(view) => void setFilter({ view })} />
      </div>

      <div ref={listRef} onKeyDown={onKeyDown} className="min-h-0 flex-1 overflow-y-auto">
        {loading && emails.length === 0 ? (
          <Skeleton />
        ) : emails.length === 0 ? (
          filtered ? (
            <EmptyState
              icon={<Inbox className="size-6" />}
              title="没有匹配的邮件"
              hint="换个分类或搜索词试试。"
              action={
                <Button size="sm" onClick={() => void setFilter({ accountId: null, category: null, view: "all", q: "" })}>
                  清除全部过滤
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={<Inbox className="size-6" />}
              title="收件箱是空的"
              hint="添加邮箱账号并同步，或先导入 20 封演示邮件体验完整流程。"
              action={
                <Button variant="primary" busy={importing} icon={<Download className="size-3.5" />} onClick={() => void importDemo()}>
                  导入演示邮件
                </Button>
              }
            />
          )
        ) : (
          <>
            {main.map((email) => (
              <EmailItem key={email.id} email={email} selected={email.id === selectedId} now={now} onSelect={() => void selectEmail(email.id)} />
            ))}
            {noise.length > 0 && (
              <div className="border-b border-line bg-panel">
                <button
                  type="button"
                  onClick={() => setNoiseOpen((v) => !v)}
                  aria-expanded={showNoise}
                  className="flex w-full items-center gap-2 px-3.5 py-2 text-left text-xs text-ink-2 hover:bg-hover"
                >
                  <ChevronRight className={cx("size-3.5 shrink-0 text-ink-3 transition-transform", showNoise && "rotate-90")} />
                  <BellOff className="size-3.5 shrink-0 text-ink-3" />
                  <span className="font-medium">低优降噪</span>
                  <span className="tabular text-ink-3">{noise.length} 封已折叠</span>
                </button>
                {showNoise && noise.map((email) => <EmailItem key={email.id} email={email} selected={email.id === selectedId} now={now} onSelect={() => void selectEmail(email.id)} />)}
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
