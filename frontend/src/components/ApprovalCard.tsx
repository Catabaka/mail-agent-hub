import { useState } from "react";
import { AlertTriangle, Check, ChevronRight, CircleDashed, Mail, ShieldQuestion, X } from "lucide-react";
import type { Approval, ApprovalOrigin, ApprovalStatus } from "../api/types";
import { cx } from "../lib/cx";
import { plainReason } from "../lib/markdown";
import { formatShort } from "../lib/format";
import { useData } from "../store/data";
import { Badge, Button, JsonBlock, Notice, Spinner } from "./ui";

const TOOL_LABEL: Record<string, string> = {
  "calendar_ics.create_event": "创建日程（.ics）",
  "calendar_ics.list_events": "查看日程",
  "file_archiver.archive_attachments": "归档附件",
  "file_archiver.list_archive": "查看归档",
  "mail_actions.save_draft": "保存回复草稿",
  "mail_actions.send_reply": "发送回复邮件",
};

const ORIGIN_LABEL: Record<ApprovalOrigin, string> = { agent: "Agent 提议", rule: "规则触发", manual: "手动发起" };

const STATUS: Record<ApprovalStatus, { label: string; tone: "warn" | "info" | "neutral" | "ok" | "danger" }> = {
  pending: { label: "待审批", tone: "warn" },
  approved: { label: "执行中", tone: "info" },
  rejected: { label: "已拒绝", tone: "neutral" },
  executed: { label: "已执行", tone: "ok" },
  failed: { label: "执行失败", tone: "danger" },
};

export function StatusBadge({ status }: { status: ApprovalStatus }) {
  const info = STATUS[status];
  return <Badge tone={info.tone}>{info.label}</Badge>;
}

export function toolLabel(server: string, tool: string): string {
  return TOOL_LABEL[`${server}.${tool}`] ?? "";
}

function KeyValues({ data }: { data: Record<string, unknown> }) {
  const rows = Object.entries(data).slice(0, 8);
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
      {rows.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-ink-3">{key}</dt>
          <dd className="break-all font-mono text-[11.5px] text-ink">{typeof value === "string" ? value : JSON.stringify(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** MCP 审批动作卡片：工具名、JSON 参数、批准/拒绝、执行结果。状态以全局审批表为准，保证多处展示一致。 */
export function ApprovalCard({ approval: initial, compact }: { approval: Approval; compact?: boolean }) {
  const approval = useData((s) => s.approvalsById[initial.id]) ?? initial;
  const busy = useData((s) => s.approvalBusy[initial.id] === true);
  const decide = useData((s) => s.decide);
  const selectEmail = useData((s) => s.selectEmail);
  const emailSubject = useData((s) => (approval.email_id ? s.emails.find((e) => e.id === approval.email_id)?.subject : undefined));
  const [armed, setArmed] = useState(false);
  const [argsOpen, setArgsOpen] = useState(approval.status === "pending");
  const [detailOpen, setDetailOpen] = useState(false);

  const pending = approval.status === "pending";
  const sending = approval.server === "mail_actions" && approval.tool === "send_reply";
  const label = toolLabel(approval.server, approval.tool);
  const Icon = pending ? ShieldQuestion : approval.status === "executed" ? Check : approval.status === "failed" ? AlertTriangle : approval.status === "rejected" ? X : CircleDashed;

  const approve = async () => {
    if (sending && !armed) {
      setArmed(true);
      return;
    }
    setArmed(false);
    await decide(approval.id, "approve");
  };

  return (
    <div
      className={cx(
        "rounded-lg border bg-surface",
        pending ? "border-warn/40" : "border-line",
        compact ? "text-[12.5px]" : "text-[13px]",
      )}
      data-approval-id={approval.id}
      data-status={approval.status}
    >
      <div className="flex items-start gap-2 px-3 pb-2 pt-2.5">
        <Icon
          className={cx(
            "mt-0.5 size-4 shrink-0",
            pending ? "text-warn" : approval.status === "executed" ? "text-ok" : approval.status === "failed" ? "text-danger" : "text-ink-3",
          )}
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <code className="font-mono text-[12.5px] font-semibold text-ink">
              {approval.server}.{approval.tool}
            </code>
            <StatusBadge status={approval.status} />
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[11px] text-ink-3">
            {label && <span>{label}</span>}
            <span>{ORIGIN_LABEL[approval.origin]}</span>
            <span className="tabular">{formatShort(approval.created_at)}</span>
          </div>
        </div>
      </div>

      <div className="space-y-2 px-3 pb-3">
        {approval.reason && <p className="leading-relaxed text-ink-2" title={approval.reason}>{plainReason(approval.reason)}</p>}

        {approval.email_id && (
          <button
            type="button"
            onClick={() => void selectEmail(approval.email_id)}
            className="inline-flex max-w-full items-center gap-1 rounded text-[11.5px] text-info hover:underline"
            title="在邮件列表中查看关联邮件"
          >
            <Mail className="size-3 shrink-0" />
            <span className="truncate">{emailSubject ?? approval.email_id}</span>
          </button>
        )}

        <div>
          <button
            type="button"
            aria-expanded={argsOpen}
            onClick={() => setArgsOpen((v) => !v)}
            className="mb-1 inline-flex items-center gap-1 text-[11px] font-medium text-ink-3 hover:text-ink"
          >
            <ChevronRight className={cx("size-3 transition-transform", argsOpen && "rotate-90")} />
            调用参数（JSON）
          </button>
          {argsOpen && <JsonBlock value={approval.arguments} maxHeight={compact ? 160 : 220} />}
        </div>

        {sending && pending && <Notice tone="warn">批准后将用该邮箱的授权码真实发出这封邮件，发送后无法撤回。请先核对收件人与正文。</Notice>}

        {pending && (
          <div className="flex items-center gap-2 pt-0.5">
            <Button
              size="sm"
              variant={armed ? "danger" : "primary"}
              busy={busy}
              disabled={busy}
              icon={busy ? undefined : <Check className="size-3.5" />}
              onClick={() => void approve()}
              onBlur={() => setArmed(false)}
            >
              {busy ? "执行中…" : armed ? "再点一次确认发送" : sending ? "批准并发送" : "批准执行"}
            </Button>
            <Button size="sm" disabled={busy} icon={<X className="size-3.5" />} onClick={() => void decide(approval.id, "reject")}>
              拒绝
            </Button>
          </div>
        )}
        {approval.status === "approved" && (
          <div className="flex items-center gap-1.5 text-xs text-info">
            <Spinner /> 正在执行…
          </div>
        )}

        {approval.status === "executed" && (
          <div className="space-y-1.5 rounded-md border border-ok/20 bg-ok-soft px-2.5 py-2">
            <div className="flex items-center gap-1.5 text-xs font-medium text-ok">
              <Check className="size-3.5" />
              执行完成{approval.executed_at ? ` · ${formatShort(approval.executed_at)}` : ""}
            </div>
            {approval.result?.structured ? (
              <>
                <KeyValues data={approval.result.structured} />
                <button type="button" onClick={() => setDetailOpen((v) => !v)} className="text-[11px] text-ink-2 underline decoration-dotted hover:text-ink">
                  {detailOpen ? "收起原始返回" : "查看原始返回（JSON）"}
                </button>
                {detailOpen && <JsonBlock value={approval.result.structured} maxHeight={200} className="bg-surface" />}
              </>
            ) : (
              approval.result?.text && <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-ink">{approval.result.text}</p>
            )}
          </div>
        )}
        {approval.status === "failed" && (
          <Notice tone="danger">
            <div className="font-medium">执行失败</div>
            <div className="mt-0.5 break-words">{approval.error ?? "未知错误"}</div>
          </Notice>
        )}
        {approval.status === "rejected" && <p className="text-xs text-ink-3">已拒绝，未执行任何操作{approval.note ? `（${approval.note}）` : ""}。</p>}
      </div>
    </div>
  );
}
