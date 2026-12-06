import { useCallback, useEffect, useState } from "react";
import { Bot, CheckCircle2, FileText, Reply, Send, Trash2 } from "lucide-react";
import { api, errorMessage } from "../api/client";
import type { Draft, EmailDetail } from "../api/types";
import { formatShort } from "../lib/format";
import { useData } from "../store/data";
import { useChat } from "../store/chat";
import { report, toast, useUi } from "../store/ui";
import { Badge, Button, Field, Notice } from "./ui";

function splitAddresses(text: string): string[] {
  return text
    .split(/[,;，；\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function DraftCard({ draft, demo, onChanged }: { draft: Draft; demo: boolean; onChanged: () => void }) {
  const ask = useUi((s) => s.ask);
  const [busy, setBusy] = useState<"send" | "delete" | null>(null);

  const send = async () => {
    const ok = await ask({
      title: "确认发送这封回复？",
      body: `将用该邮箱账号的授权码，经 SMTP 把回复真实发送给：${draft.to.join("、")}。发送后无法撤回。`,
      confirmLabel: "确认发送",
    });
    if (!ok) return;
    setBusy("send");
    try {
      await api.sendDraft(draft.id);
      toast.ok("回复已发送");
      onChanged();
    } catch (error) {
      report(error, "发送失败");
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy("delete");
    try {
      await api.deleteDraft(draft.id);
      onChanged();
    } catch (error) {
      report(error, "删除草稿失败");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="rounded-lg border border-line bg-surface">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
        <FileText className="size-3.5 text-ink-3" />
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{draft.subject}</span>
        {draft.sent ? (
          <Badge tone="ok">
            <CheckCircle2 className="size-3" />
            已发送
          </Badge>
        ) : (
          <Badge>草稿</Badge>
        )}
      </div>
      <div className="space-y-1.5 px-3 py-2.5">
        <div className="text-xs text-ink-3">
          收件人：<span className="text-ink-2">{draft.to.join("、")}</span>
          {draft.cc.length > 0 && (
            <>
              　抄送：<span className="text-ink-2">{draft.cc.join("、")}</span>
            </>
          )}
        </div>
        <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-ink">{draft.body.trim()}</p>
        <div className="truncate text-[11px] text-ink-3" title={draft.path}>
          {formatShort(draft.created_at)} · 本地文件 {draft.path}
        </div>
      </div>
      {!draft.sent && (
        <div className="flex items-center justify-end gap-2 border-t border-line bg-panel px-3 py-2">
          <Button size="sm" variant="ghost" busy={busy === "delete"} disabled={busy !== null} icon={<Trash2 className="size-3.5" />} onClick={() => void remove()}>
            删除
          </Button>
          <span title={demo ? "演示工作区只能保存草稿，不会真实发信" : "经 SMTP 真实发送"}>
            <Button size="sm" variant="primary" busy={busy === "send"} disabled={busy !== null || demo} icon={<Send className="size-3.5" />} onClick={() => void send()}>
              发送
            </Button>
          </span>
        </div>
      )}
    </div>
  );
}

/** 回复草稿区：保存草稿、查看/发送/删除；也可交给内置 Agent 起草。 */
export function ReplyPanel({ email }: { email: EmailDetail }) {
  const demo = useData((s) => s.health?.workspace === "demo");
  const approvalTick = useData((s) => s.approvalTick);
  const setRightTab = useUi((s) => s.setRightTab);
  const send = useChat((s) => s.send);
  const streaming = useChat((s) => s.streaming);

  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [open, setOpen] = useState(false);
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [pending, sent] = await Promise.all([api.listDrafts(false), api.listDrafts(true)]);
      setDrafts([...pending.items, ...sent.items].filter((d) => d.email_id === email.id));
    } catch {
      setDrafts([]);
    }
  }, [email.id]);

  useEffect(() => {
    setOpen(false);
    setBody("");
    setCc("");
    setError(null);
    setTo(email.sender.address);
    setSubject(/^re:/i.test(email.subject) ? email.subject : `Re: ${email.subject}`);
    void load();
  }, [email.id, email.sender.address, email.subject, load]);

  // 审批执行成功（例如 Agent 起草的草稿被批准）后刷新
  useEffect(() => {
    if (approvalTick > 0) void load();
  }, [approvalTick, load]);

  const save = async () => {
    const recipients = splitAddresses(to);
    if (recipients.length === 0) return setError("请填写收件人邮箱");
    if (!body.trim()) return setError("请填写回复正文");
    setSaving(true);
    setError(null);
    try {
      await api.createDraft({ email_id: email.id, body, subject: subject.trim() || null, to: recipients, cc: splitAddresses(cc) });
      toast.ok("草稿已保存到本地");
      setOpen(false);
      setBody("");
      await load();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const askAgent = () => {
    setRightTab("chat");
    void send("请为这封邮件起草一封得体的回复，保存为草稿。", { emailId: email.id });
  };

  return (
    <section className="space-y-2.5" aria-label="回复草稿">
      <div className="flex items-center justify-between">
        <h3 className="text-[11px] font-medium tracking-wide text-ink-3">回复草稿{drafts.length > 0 ? `（${drafts.length}）` : ""}</h3>
        {!open && (
          <div className="flex items-center gap-1.5">
            <Button size="sm" disabled={streaming} icon={<Bot className="size-3.5" />} onClick={askAgent} title="让内置 Agent 起草并生成待审批的草稿动作">
              让 Agent 起草
            </Button>
            <Button size="sm" icon={<Reply className="size-3.5" />} onClick={() => setOpen(true)}>
              写回复
            </Button>
          </div>
        )}
      </div>

      {open && (
        <div className="space-y-2.5 rounded-lg border border-line-strong bg-surface p-3">
          <div className="grid grid-cols-2 gap-2.5">
            <Field label="收件人">
              <input className="field" value={to} onChange={(e) => setTo(e.target.value)} placeholder="多个地址用逗号分隔" />
            </Field>
            <Field label="抄送（可选）">
              <input className="field" value={cc} onChange={(e) => setCc(e.target.value)} />
            </Field>
          </div>
          <Field label="主题">
            <input className="field" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={500} />
          </Field>
          <Field label="正文">
            <textarea className="field min-h-28 resize-y leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} maxLength={20000} autoFocus placeholder="输入回复内容…" />
          </Field>
          {error && <Notice tone="danger">{error}</Notice>}
          {demo && <Notice>演示工作区只保存草稿到本地，不会真实发信。</Notice>}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button variant="primary" busy={saving} onClick={() => void save()}>
              保存草稿
            </Button>
          </div>
        </div>
      )}

      {drafts.map((draft) => (
        <DraftCard key={draft.id} draft={draft} demo={demo} onChanged={() => void load()} />
      ))}
      {!open && drafts.length === 0 && <p className="text-xs text-ink-3">还没有草稿。{email.ai?.needs_reply ? "这封邮件需要回复，可以让 Agent 先起草一版。" : ""}</p>}
    </section>
  );
}
