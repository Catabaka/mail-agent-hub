import { useEffect, useMemo, useState } from "react";
import { Archive, CalendarPlus, Download, Eye, FileText, Mail, MailOpen, Paperclip, RefreshCw, SlidersHorizontal } from "lucide-react";
import { api } from "../api/client";
import { CATEGORIES } from "../api/types";
import type { Category, EmailDetail as Detail, Urgency } from "../api/types";
import { cx } from "../lib/cx";
import { formatBytes, formatFull, initialOf, senderLabel } from "../lib/format";
import { Linkified } from "../lib/markdown";
import { useData } from "../store/data";
import { report, toast, useUi } from "../store/ui";
import { AiCard } from "./AiCard";
import { ReplyPanel } from "./ReplyPanel";
import { Button, Checkbox, EmptyState, Notice, Segmented, Spinner } from "./ui";

const URGENCY_OPTIONS: Array<{ value: Urgency; label: string }> = [
  { value: "high", label: "紧急" },
  { value: "medium", label: "较急" },
  { value: "low", label: "不急" },
];

function HtmlFrame({ html }: { html: string }) {
  // 无脚本、无表单、无同源权限；CSP 另外禁止加载任何远程资源（防追踪像素）
  const doc = useMemo(
    () =>
      `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><base target="_blank"><style>body{font:13px/1.6 'Segoe UI','Microsoft YaHei UI',sans-serif;color:#1b1b1f;margin:12px;word-break:break-word}img{max-width:100%}</style></head><body>${html}</body></html>`,
    [html],
  );
  return <iframe title="邮件 HTML 原文" sandbox="" referrerPolicy="no-referrer" srcDoc={doc} className="h-[420px] w-full rounded-md border border-line bg-white" />;
}

function useToolSet(refreshKey: unknown): Set<string> {
  const [tools, setTools] = useState<Set<string>>(new Set());
  useEffect(() => {
    let alive = true;
    api
      .listMcpTools()
      .then(({ items }) => alive && setTools(new Set(items.map((t) => `${t.server}.${t.name}`))))
      .catch(() => alive && setTools(new Set()));
    return () => {
      alive = false;
    };
  }, [refreshKey]);
  return tools;
}

function Toolbar({ email }: { email: Detail }) {
  const updateEmail = useData((s) => s.updateEmail);
  const classifyOne = useData((s) => s.classifyOne);
  const upsertApproval = useData((s) => s.upsertApproval);
  const mcpConnected = useData((s) => s.automation.mcpConnected);
  const setRightTab = useUi((s) => s.setRightTab);
  const classifying = useUi((s) => s.busy[`classify:${email.id}`] === true);
  const tools = useToolSet(mcpConnected);
  const [adjust, setAdjust] = useState(false);
  const [submitting, setSubmitting] = useState<string | null>(null);

  const canCalendar = Boolean(email.ai?.ddl) && tools.has("calendar_ics.create_event");
  const canArchive = email.attachments.length > 0 && tools.has("file_archiver.archive_attachments");

  const propose = async (key: string, server: string, tool: string, args: Record<string, unknown>, reason: string) => {
    setSubmitting(key);
    try {
      const approval = await api.createApproval({ server, tool, arguments: args, reason, email_id: email.id });
      upsertApproval(approval);
      setRightTab("approvals");
      toast.info("已提交到「审批动作」，批准后才会执行");
    } catch (error) {
      report(error, "提交失败");
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          size="sm"
          icon={email.is_read ? <Mail className="size-3.5" /> : <MailOpen className="size-3.5" />}
          onClick={() => void updateEmail(email.id, { is_read: !email.is_read })}
          title="只修改本地状态，不会改动邮箱服务器上的已读标记"
        >
          标为{email.is_read ? "未读" : "已读"}
        </Button>
        <Button size="sm" busy={classifying} icon={<RefreshCw className="size-3.5" />} onClick={() => void classifyOne(email.id, true)}>
          重新分类
        </Button>
        {email.ai && (
          <Button size="sm" variant={adjust ? "soft" : "secondary"} aria-label="手动调整分类" title="手动调整分类 / 紧急度 / 是否需要回复" aria-pressed={adjust} onClick={() => setAdjust((v) => !v)}>
            <SlidersHorizontal className="size-3.5" />
          </Button>
        )}
        <span className="mx-1 h-4 w-px bg-line" aria-hidden />
        <Button
          size="sm"
          disabled={!canCalendar}
          busy={submitting === "cal"}
          icon={<CalendarPlus className="size-3.5" />}
          title={canCalendar ? "生成 .ics 日程（需要你批准）" : "需要邮件含 DDL，且 calendar_ics 已连接"}
          onClick={() =>
            void propose("cal", "calendar_ics", "create_event", { title: email.subject, start: email.ai?.ddl, email_id: email.id }, `把「${email.subject}」的时间写入日程`)
          }
        >
          生成日程
        </Button>
        <Button
          size="sm"
          disabled={!canArchive}
          busy={submitting === "arc"}
          icon={<Archive className="size-3.5" />}
          title={canArchive ? "归档附件到本地文件夹（需要你批准）" : "需要邮件含附件，且 file_archiver 已连接"}
          onClick={() => void propose("arc", "file_archiver", "archive_attachments", { email_id: email.id }, "归档附件")}
        >
          归档附件
        </Button>
      </div>
      {adjust && email.ai && (
        <div className="ma-fade-in flex flex-wrap items-center gap-3 rounded-md border border-line bg-panel px-3 py-2">
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            分类
            <select
              className="field h-7 w-auto py-0 text-xs"
              value={email.ai.category}
              onChange={(e) => void updateEmail(email.id, { category: e.target.value as Category })}
            >
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            紧急度
            <select
              className="field h-7 w-auto py-0 text-xs"
              value={email.ai.urgency}
              onChange={(e) => void updateEmail(email.id, { urgency: e.target.value as Urgency })}
            >
              {URGENCY_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
          <Checkbox checked={email.ai.needs_reply} onChange={(value) => void updateEmail(email.id, { needs_reply: value })}>
            <span className="text-xs text-ink-2">需要回复</span>
          </Checkbox>
          <span className="text-[11px] text-ink-3">修改后结果标记为「手动修改」</span>
        </div>
      )}
    </div>
  );
}

function Attachments({ email }: { email: Detail }) {
  if (email.attachments.length === 0) return null;
  return (
    <section aria-label="附件">
      <h3 className="mb-1.5 text-[11px] font-medium tracking-wide text-ink-3">附件（{email.attachments.length}）</h3>
      <ul className="grid grid-cols-1 gap-1.5">
        {email.attachments.map((att) => (
          <li key={att.id}>
            <a
              href={api.attachmentUrl(email.id, att.id)}
              download={att.filename}
              className="group flex items-center gap-2.5 rounded-md border border-line bg-surface px-3 py-2 transition-colors hover:border-line-strong hover:bg-hover"
            >
              <FileText className="size-4 shrink-0 text-ink-3" />
              <span className="min-w-0 flex-1 truncate text-[13px] text-ink" title={att.filename}>
                {att.filename}
              </span>
              <span className="shrink-0 text-[11px] tabular text-ink-3">{formatBytes(att.size)}</span>
              <Download className="size-3.5 shrink-0 text-ink-3 group-hover:text-ink" />
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Body({ email }: { email: Detail }) {
  const [mode, setMode] = useState<"text" | "html">("text");
  useEffect(() => setMode("text"), [email.id]);
  return (
    <section aria-label="正文">
      <div className="mb-1.5 flex items-center justify-between">
        <h3 className="text-[11px] font-medium tracking-wide text-ink-3">正文</h3>
        {email.body_html && (
          <Segmented
            value={mode}
            onChange={setMode}
            options={[
              { value: "text", label: "清洗后", title: "去掉脚本、追踪与样式后的纯文本" },
              { value: "html", label: "HTML 原文", title: "在隔离沙箱中查看，不加载远程内容" },
            ]}
          />
        )}
      </div>
      {mode === "html" && email.body_html ? (
        <HtmlFrame html={email.body_html} />
      ) : email.body_text.trim() ? (
        <div className="whitespace-pre-wrap break-words text-[13.5px] leading-[1.75] text-ink">
          <Linkified text={email.body_text.trim()} />
        </div>
      ) : (
        <p className="text-xs text-ink-3">（正文为空）</p>
      )}
    </section>
  );
}

export function EmailDetail() {
  const email = useData((s) => s.detail);
  const loading = useData((s) => s.detailLoading);
  const error = useData((s) => s.detailError);
  const selectedId = useData((s) => s.selectedId);
  const accounts = useData((s) => s.accounts);

  if (!selectedId) {
    return (
      <section className="flex min-w-0 flex-1 items-center justify-center bg-surface" aria-label="邮件详情">
        <EmptyState
          icon={<Eye className="size-6" />}
          title="选择一封邮件"
          hint="右侧会显示 AI 摘要、DDL、金额与关键链接；也可以直接在右栏让 Agent 处理它。"
        />
      </section>
    );
  }
  if (!email) {
    return (
      <section className="flex min-w-0 flex-1 items-center justify-center bg-surface" aria-label="邮件详情">
        {error ? <Notice tone="danger">{error}</Notice> : loading ? <Spinner className="size-5 text-ink-3" /> : null}
      </section>
    );
  }

  const account = accounts.find((a) => a.id === email.account_id);
  const addresses = (list: Detail["to"]) => list.map((a) => (a.name ? `${a.name} <${a.address}>` : a.address)).join("，");

  return (
    <section className={cx("min-w-0 flex-1 overflow-y-auto bg-surface", loading && "opacity-70 transition-opacity")} aria-label="邮件详情">
      <div className="mx-auto max-w-[780px] space-y-5 px-6 py-6">
        <header className="space-y-3">
          <h1 className="text-[18px] font-semibold leading-snug tracking-tight text-ink">{email.subject || "（无主题）"}</h1>
          <div className="flex items-start gap-3">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-active text-[13px] font-semibold text-ink-2">{initialOf(senderLabel(email.sender))}</span>
            <div className="min-w-0 flex-1 text-xs leading-relaxed text-ink-3">
              <div className="truncate">
                <span className="text-[13px] font-medium text-ink">{senderLabel(email.sender)}</span>
                {email.sender.name && <span className="ml-1.5">&lt;{email.sender.address}&gt;</span>}
              </div>
              <div className="truncate" title={addresses(email.to)}>
                收件人：{addresses(email.to) || "—"}
              </div>
              {email.cc.length > 0 && (
                <div className="truncate" title={addresses(email.cc)}>
                  抄送：{addresses(email.cc)}
                </div>
              )}
            </div>
            <div className="shrink-0 text-right text-xs text-ink-3">
              <div className="tabular">{formatFull(email.date)}</div>
              {account && <div className="mt-0.5 max-w-[200px] truncate">{account.display_name}</div>}
              {email.has_attachments && (
                <div className="mt-0.5 inline-flex items-center gap-1">
                  <Paperclip className="size-3" />
                  {email.attachments.length} 个附件
                </div>
              )}
            </div>
          </div>
          <Toolbar email={email} />
        </header>

        <AiCard email={email} />
        <Body email={email} />
        <Attachments email={email} />
        <div className="border-t border-line pt-4">
          <ReplyPanel email={email} />
        </div>
      </div>
    </section>
  );
}
