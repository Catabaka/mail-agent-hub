import { useEffect, useState } from "react";
import { Bot, CheckCircle2, FileText, Reply, Send, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { Draft, EmailDetail } from "../api/types";
import { formatShort } from "../lib/format";
import { useChat } from "../store/chat";
import { useData } from "../store/data";
import { toast, useUi } from "../store/ui";
import { Badge, Button, Field, Notice, useAction, useLoad } from "./ui";

const splitAddresses = (text: string): string[] => text.split(/[,;，；\s]+/).filter(Boolean);
const replySubject = (subject: string) => (/^re:/i.test(subject) ? subject : `Re: ${subject}`);

function DraftCard({ draft, demo, onChanged }: { draft: Draft; demo: boolean; onChanged: () => void }) {
  const sending = useAction<void>("发送失败");
  const deleting = useAction<void>("删除草稿失败");
  const busy = Boolean(sending.busy || deleting.busy);
  const send = async () => {
    const body = `将用该邮箱账号的授权码，经 SMTP 把回复真实发送给：${draft.to.join("、")}。发送后无法撤回。`;
    if (await useUi.getState().ask({ title: "确认发送这封回复？", body, confirmLabel: "确认发送" })) await sending.run(() => api.sendDraft(draft.id).then(() => (toast.ok("回复已发送"), onChanged())));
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
          {draft.cc.length > 0 && <>　抄送：<span className="text-ink-2">{draft.cc.join("、")}</span></>}
        </div>
        <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-ink">{draft.body.trim()}</p>
        <div className="truncate text-[11px] text-ink-3" title={draft.path}>{formatShort(draft.created_at)} · 本地文件 {draft.path}</div>
      </div>
      {!draft.sent && (
        <div className="flex items-center justify-end gap-2 border-t border-line bg-panel px-3 py-2">
          <Button size="sm" variant="ghost" busy={!!deleting.busy} disabled={busy} icon={<Trash2 className="size-3.5" />} onClick={() => void deleting.run(() => api.deleteDraft(draft.id).then(onChanged))}>删除</Button>
          <span title={demo ? "演示工作区只能保存草稿，不会真实发信" : "经 SMTP 真实发送"}>
            <Button size="sm" variant="primary" busy={!!sending.busy} disabled={busy || demo} icon={<Send className="size-3.5" />} onClick={() => void send()}>发送</Button>
          </span>
        </div>
      )}
    </div>
  );
}

/** 回复草稿区：保存草稿、查看/发送/删除；也可交给内置 Agent 起草。 */
export function ReplyPanel({ email }: { email: EmailDetail }) {
  const demo = useData((s) => s.health?.workspace === "demo");
  const approvalTick = useData((s) => s.approvalTick); // 审批执行成功（例如 Agent 起草的草稿被批准）后刷新
  const streaming = useChat((s) => s.streaming);
  const all = useLoad(() => Promise.all([api.listDrafts(false), api.listDrafts(true)]).then(([pending, sent]) => [...pending.items, ...sent.items]), [email.id, approvalTick]);
  const drafts = (all.error ? [] : (all.data ?? [])).filter((d) => d.email_id === email.id);
  const save = useAction<void>();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ to: "", cc: "", subject: "", body: "" });
  const field = (key: keyof typeof form) => ({ value: form[key], onChange: (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value })) });

  useEffect(() => {
    setOpen(false);
    setForm({ to: email.sender.address, cc: "", subject: replySubject(email.subject), body: "" });
    save.reset();
  }, [email.id, email.sender.address, email.subject, save.reset]);

  const submit = () => {
    const to = splitAddresses(form.to);
    if (to.length === 0) return save.reset("请填写收件人邮箱");
    if (!form.body.trim()) return save.reset("请填写回复正文");
    void save.run(async () => {
      await api.createDraft({ email_id: email.id, body: form.body, subject: form.subject.trim() || null, to, cc: splitAddresses(form.cc) });
      toast.ok("草稿已保存到本地");
      setOpen(false);
      setForm((f) => ({ ...f, body: "" }));
      await all.reload();
    });
  };

  const askAgent = () => {
    useUi.getState().setRightTab("chat");
    void useChat.getState().send("请为这封邮件起草一封得体的回复，保存为草稿。", { emailId: email.id });
  };

  return (
    <section className="space-y-2.5" aria-label="回复草稿">
      <div className="flex items-center justify-between">
        <h3 className="text-[11px] font-medium tracking-wide text-ink-3">回复草稿{drafts.length > 0 ? `（${drafts.length}）` : ""}</h3>
        {!open && (
          <div className="flex items-center gap-1.5">
            <Button size="sm" disabled={streaming} icon={<Bot className="size-3.5" />} onClick={askAgent} title="让内置 Agent 起草并生成待审批的草稿动作">让 Agent 起草</Button>
            <Button size="sm" icon={<Reply className="size-3.5" />} onClick={() => setOpen(true)}>写回复</Button>
          </div>
        )}
      </div>

      {open && (
        <div className="space-y-2.5 rounded-lg border border-line-strong bg-surface p-3">
          <div className="grid grid-cols-2 gap-2.5">
            <Field label="收件人">
              <input className="field" {...field("to")} placeholder="多个地址用逗号分隔" />
            </Field>
            <Field label="抄送（可选）">
              <input className="field" {...field("cc")} />
            </Field>
          </div>
          <Field label="主题">
            <input className="field" {...field("subject")} maxLength={500} />
          </Field>
          <Field label="正文">
            <textarea className="field min-h-28 resize-y leading-relaxed" {...field("body")} maxLength={20000} autoFocus placeholder="输入回复内容…" />
          </Field>
          {save.error && <Notice tone="danger">{save.error}</Notice>}
          {demo && <Notice>演示工作区只保存草稿到本地，不会真实发信。</Notice>}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button variant="primary" busy={!!save.busy} onClick={submit}>保存草稿</Button>
          </div>
        </div>
      )}

      {drafts.map((draft) => (
        <DraftCard key={draft.id} draft={draft} demo={demo} onChanged={() => void all.reload()} />
      ))}
      {!open && drafts.length === 0 && <p className="text-xs text-ink-3">还没有草稿。{email.ai?.needs_reply ? "这封邮件需要回复，可以让 Agent 先起草一版。" : ""}</p>}
    </section>
  );
}
