import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { AlertTriangle, Archive, CalendarPlus, Download, Eye, FileText, Link2, ListChecks, Mail, MailOpen, Paperclip, RefreshCw, SlidersHorizontal, Wallet } from "lucide-react";
import { api } from "../api/client";
import { CATEGORIES } from "../api/types";
import type { AISource, Category, EmailDetail as Detail, Urgency } from "../api/types";
import { cx, formatBytes, formatFull, formatMoney, hostOf, initialOf, senderLabel } from "../lib/format";
import { ExtLink, Linkified } from "../lib/markdown";
import { useData } from "../store/data";
import { toast, useBusy, useUi } from "../store/ui";
import { ReplyPanel } from "./ReplyPanel";
import { Badge, Button, CategoryTag, Checkbox, DdlTag, EmptyState, NeedsReplyTag, Notice, Segmented, Spinner, URGENCY_TEXT, UrgencyTag, useAction, useLoad } from "./ui";

const SOURCE_TEXT: Record<AISource, { label: string; title: string }> = {
  llm: { label: "LLM 抽取", title: "由已配置的大模型抽取" },
  heuristic: { label: "规则兜底", title: "未配置模型或模型调用失败，使用本地规则得出" },
  fixture: { label: "演示数据", title: "演示邮件自带的预置结果" },
  manual: { label: "手动修改", title: "你手动调整过分类" },
};

function HtmlFrame({ html }: { html: string }) {
  // 无脚本、无表单、无同源权限；CSP 另外禁止加载任何远程资源（防追踪像素）
  const doc = useMemo(
    () =>
      `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><base target="_blank"><style>body{font:13px/1.6 'Segoe UI','Microsoft YaHei UI',sans-serif;color:#1b1b1f;margin:12px;word-break:break-word}img{max-width:100%}</style></head><body>${html}</body></html>`,
    [html],
  );
  return <iframe title="邮件 HTML 原文" sandbox="" referrerPolicy="no-referrer" srcDoc={doc} className="h-[420px] w-full rounded-md border border-line bg-white" />;
}

const EMPTY_TOOLS = new Set<string>();

function Toolbar({ email }: { email: Detail }) {
  const { updateEmail, classifyOne, upsertApproval } = useData.getState();
  const mcpConnected = useData((s) => s.automation.mcpConnected);
  const classifying = useBusy(`classify:${email.id}`);
  const tools = useLoad(() => api.listMcpTools().then(({ items }) => new Set(items.map((t) => `${t.server}.${t.name}`))), [mcpConnected]).data ?? EMPTY_TOOLS;
  const submit = useAction("提交失败");
  const [adjust, setAdjust] = useState(false);
  const ai = email.ai;
  const canCalendar = Boolean(ai?.ddl) && tools.has("calendar_ics.create_event");
  const canArchive = email.attachments.length > 0 && tools.has("file_archiver.archive_attachments");

  const propose = (key: string, server: string, tool: string, args: Record<string, unknown>, reason: string) =>
    void submit.run(async () => {
      upsertApproval(await api.createApproval({ server, tool, arguments: args, reason, email_id: email.id }));
      useUi.getState().setRightTab("approvals");
      toast.info("已提交到「审批动作」，批准后才会执行");
    }, key);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <Button size="sm" icon={email.is_read ? <Mail className="size-3.5" /> : <MailOpen className="size-3.5" />} onClick={() => void updateEmail(email.id, { is_read: !email.is_read })} title="只修改本地状态，不会改动邮箱服务器上的已读标记">
          标为{email.is_read ? "未读" : "已读"}
        </Button>
        <Button size="sm" busy={classifying} icon={<RefreshCw className="size-3.5" />} onClick={() => void classifyOne(email.id, true)}>
          重新分类
        </Button>
        {ai && (
          <Button size="sm" variant={adjust ? "soft" : "secondary"} aria-label="手动调整分类" title="手动调整分类 / 紧急度 / 是否需要回复" aria-pressed={adjust} onClick={() => setAdjust((v) => !v)}>
            <SlidersHorizontal className="size-3.5" />
          </Button>
        )}
        <span className="mx-1 h-4 w-px bg-line" aria-hidden />
        <Button size="sm" disabled={!canCalendar} busy={submit.busy === "cal"} icon={<CalendarPlus className="size-3.5" />} title={canCalendar ? "生成 .ics 日程（需要你批准）" : "需要邮件含 DDL，且 calendar_ics 已连接"}
          onClick={() => propose("cal", "calendar_ics", "create_event", { title: email.subject, start: ai?.ddl, email_id: email.id }, `把「${email.subject}」的时间写入日程`)}>
          生成日程
        </Button>
        <Button size="sm" disabled={!canArchive} busy={submit.busy === "arc"} icon={<Archive className="size-3.5" />} title={canArchive ? "归档附件到本地文件夹（需要你批准）" : "需要邮件含附件，且 file_archiver 已连接"}
          onClick={() => propose("arc", "file_archiver", "archive_attachments", { email_id: email.id }, "归档附件")}>
          归档附件
        </Button>
      </div>
      {adjust && ai && (
        <div className="ma-fade-in flex flex-wrap items-center gap-3 rounded-md border border-line bg-panel px-3 py-2">
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            分类
            <select className="field h-7 w-auto py-0 text-xs" value={ai.category} onChange={(e) => void updateEmail(email.id, { category: e.target.value as Category })}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            紧急度
            <select className="field h-7 w-auto py-0 text-xs" value={ai.urgency} onChange={(e) => void updateEmail(email.id, { urgency: e.target.value as Urgency })}>
              {(Object.keys(URGENCY_TEXT) as Urgency[]).map((u) => (
                <option key={u} value={u}>{URGENCY_TEXT[u]}</option>
              ))}
            </select>
          </label>
          <Checkbox checked={ai.needs_reply} onChange={(value) => void updateEmail(email.id, { needs_reply: value })}>
            <span className="text-xs text-ink-2">需要回复</span>
          </Checkbox>
          <span className="text-[11px] text-ink-3">修改后结果标记为「手动修改」</span>
        </div>
      )}
    </div>
  );
}

function Item({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 items-start gap-2">
      <span className="mt-0.5 text-ink-3">{icon}</span>
      <div className="min-w-0">
        <div className="text-[11px] text-ink-3">{label}</div>
        <div className="mt-0.5 text-[13px] text-ink">{children}</div>
      </div>
    </div>
  );
}

/** 详情顶部的 AI 结构化信息卡片：摘要 / DDL / 金额 / 关键链接。 */
function AiCard({ email }: { email: Detail }) {
  const ai = email.ai;
  if (!ai) {
    return (
      <div className="rounded-lg border border-dashed border-line-strong bg-panel px-3.5 py-3 text-xs text-ink-2">
        {email.ai_status === "failed" ? (
          <span className="flex items-start gap-2 text-danger">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <span>AI 分类失败：{email.ai_error ?? "未知原因"}。可点击上方「重新分类」重试。</span>
          </span>
        ) : (
          "这封邮件还没有 AI 结果。点击上方「重新分类」，或使用左栏「一键 AI 分类」。"
        )}
      </div>
    );
  }
  const source = email.ai_source ? SOURCE_TEXT[email.ai_source] : null;
  return (
    <div className="rounded-lg border border-line bg-panel">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3.5 py-2">
        <span className="mr-1 text-[11px] font-medium tracking-wide text-ink-3">AI 结构化信息</span>
        <CategoryTag category={ai.category} />
        <UrgencyTag urgency={ai.urgency} />
        {ai.needs_reply && <NeedsReplyTag label="需要回复" />}
        <span className="flex-1" />
        {email.matched_rule_ids.length > 0 && (
          <Badge title={`命中规则：${email.matched_rule_ids.join("、")}`}>
            <ListChecks className="size-3" />
            命中 {email.matched_rule_ids.length} 条规则
          </Badge>
        )}
        {source && <Badge tone={email.ai_source === "heuristic" ? "warn" : "neutral"} title={source.title}>{source.label}</Badge>}
      </div>
      <div className="space-y-3 px-3.5 py-3">
        <p className="text-[13.5px] font-medium leading-relaxed text-ink">{ai.summary}</p>
        {(ai.ddl || ai.amount) && (
          <div className="grid grid-cols-2 gap-x-6 gap-y-3">
            {ai.ddl && (
              <Item icon={<CalendarPlus className="size-3.5" />} label="截止 / 关键时间">
                <div className="tabular">{formatFull(ai.ddl)}</div>
                <div className="mt-1">
                  <DdlTag ddl={ai.ddl} />
                </div>
              </Item>
            )}
            {ai.amount && (
              <Item icon={<Wallet className="size-3.5" />} label="涉及金额">
                <span className="text-[15px] font-semibold tabular">{formatMoney(ai.amount)}</span>
              </Item>
            )}
          </div>
        )}
        {ai.action_links.length > 0 && (
          <Item icon={<Link2 className="size-3.5" />} label="关键链接">
            <ul className="space-y-1">
              {ai.action_links.map((link) => (
                <li key={link.url} className="flex min-w-0 items-baseline gap-2">
                  <ExtLink href={link.url}>{link.label}</ExtLink>
                  <span className="min-w-0 truncate text-[11px] text-ink-3" title={link.url}>{hostOf(link.url)}</span>
                </li>
              ))}
            </ul>
          </Item>
        )}
      </div>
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
            <a href={api.attachmentUrl(email.id, att.id)} download={att.filename} className="group flex items-center gap-2.5 rounded-md border border-line bg-surface px-3 py-2 transition-colors hover:border-line-strong hover:bg-hover">
              <FileText className="size-4 shrink-0 text-ink-3" />
              <span className="min-w-0 flex-1 truncate text-[13px] text-ink" title={att.filename}>{att.filename}</span>
              <span className="shrink-0 text-[11px] tabular text-ink-3">{formatBytes(att.size)}</span>
              <Download className="size-3.5 shrink-0 text-ink-3 group-hover:text-ink" />
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 正文：默认显示清洗后的纯文本；有 HTML 时可切到沙箱里的原文。换邮件时由 key 重置为纯文本。 */
function Body({ email }: { email: Detail }) {
  const [mode, setMode] = useState<"text" | "html">("text");
  return (
    <section aria-label="正文">
      <div className="mb-1.5 flex items-center justify-between">
        <h3 className="text-[11px] font-medium tracking-wide text-ink-3">正文</h3>
        {email.body_html && (
          <Segmented value={mode} onChange={setMode} options={[{ value: "text", label: "清洗后", title: "去掉脚本、追踪与样式后的纯文本" }, { value: "html", label: "HTML 原文", title: "在隔离沙箱中查看，不加载远程内容" }]} />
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

const addresses = (list: Detail["to"]) => list.map((a) => (a.name ? `${a.name} <${a.address}>` : a.address)).join("，");

export function EmailDetail() {
  const email = useData((s) => s.detail);
  const loading = useData((s) => s.detailLoading);
  const error = useData((s) => s.detailError);
  const selectedId = useData((s) => s.selectedId);
  const accountName = useData((s) => s.accounts.find((a) => a.id === s.detail?.account_id)?.display_name);

  if (!selectedId || !email) {
    return (
      <section className="flex min-w-0 flex-1 items-center justify-center bg-surface" aria-label="邮件详情">
        {!selectedId ? (
          <EmptyState icon={<Eye className="size-6" />} title="选择一封邮件" hint="右侧会显示 AI 摘要、DDL、金额与关键链接；也可以直接在右栏让 Agent 处理它。" />
        ) : error ? (
          <Notice tone="danger">{error}</Notice>
        ) : (
          loading && <Spinner className="size-5 text-ink-3" />
        )}
      </section>
    );
  }

  const sender = senderLabel(email.sender);
  return (
    <section className={cx("min-w-0 flex-1 overflow-y-auto bg-surface", loading && "opacity-70 transition-opacity")} aria-label="邮件详情">
      <div className="mx-auto max-w-[980px] space-y-5 px-6 py-6">
        <header className="space-y-3">
          <h1 className="text-[18px] font-semibold leading-snug tracking-tight text-ink">{email.subject || "（无主题）"}</h1>
          <div className="flex items-start gap-3">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-active text-[13px] font-semibold text-ink-2">{initialOf(sender)}</span>
            <div className="min-w-0 flex-1 text-xs leading-relaxed text-ink-3">
              <div className="truncate">
                <span className="text-[13px] font-medium text-ink">{sender}</span>
                {email.sender.name && <span className="ml-1.5">&lt;{email.sender.address}&gt;</span>}
              </div>
              <div className="truncate" title={addresses(email.to)}>收件人：{addresses(email.to) || "—"}</div>
              {email.cc.length > 0 && <div className="truncate" title={addresses(email.cc)}>抄送：{addresses(email.cc)}</div>}
            </div>
            <div className="shrink-0 text-right text-xs text-ink-3">
              <div className="tabular">{formatFull(email.date)}</div>
              {accountName && <div className="mt-0.5 max-w-[200px] truncate">{accountName}</div>}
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
        <Body key={email.id} email={email} />
        <Attachments email={email} />
        <div className="border-t border-line pt-4">
          <ReplyPanel email={email} />
        </div>
      </div>
    </section>
  );
}
