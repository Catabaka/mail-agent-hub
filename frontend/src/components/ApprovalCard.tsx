import { useMemo, useState } from "react";
import { AlertTriangle, Check, CircleDashed, ExternalLink, FolderOpen, Mail, RefreshCw, ShieldCheck, ShieldQuestion, X } from "lucide-react";
import type { Approval, ApprovalOrigin, ApprovalStatus } from "../api/types";
import { api, errorMessage } from "../api/client";
import { cx, formatShort } from "../lib/format";
import type { Tone } from "../lib/format";
import { plainReason } from "../lib/markdown";
import { useData } from "../store/data";
import { Badge, Button, Chevron, EmptyState, IconButton, JsonBlock, Notice, Segmented, Spinner } from "./ui";

const TOOL_LABEL: Record<string, string> = {
  "calendar_ics.create_event": "创建日程（.ics）",
  "calendar_ics.list_events": "查看日程",
  "file_archiver.archive_attachments": "归档附件",
  "file_archiver.list_archive": "查看归档",
  "mail_actions.save_draft": "保存回复草稿",
  "mail_actions.send_reply": "发送回复邮件",
};

export const toolLabel = (server: string, tool: string): string => TOOL_LABEL[`${server}.${tool}`] ?? "";

function artifactLabel(approval: Approval): string | null {
  if (approval.status !== "executed") return null;
  const result = approval.result?.structured;
  if (approval.server === "file_archiver" && approval.tool === "archive_attachments" && typeof result?.directory === "string" && result.directory) {
    return "打开归档目录";
  }
  if (approval.server === "calendar_ics" && approval.tool === "create_event" && typeof result?.path === "string" && result.path.toLowerCase().endsWith(".ics")) {
    return "打开日程文件";
  }
  return null;
}

const ORIGIN_LABEL: Record<ApprovalOrigin, string> = { agent: "Agent 提议", rule: "规则触发", manual: "手动发起" };

const STATUS: Record<ApprovalStatus, { label: string; tone: Tone; icon: typeof Check; color: string }> = {
  pending: { label: "待审批", tone: "warn", icon: ShieldQuestion, color: "text-warn" },
  approved: { label: "执行中", tone: "info", icon: CircleDashed, color: "text-ink-3" },
  rejected: { label: "已拒绝", tone: "neutral", icon: X, color: "text-ink-3" },
  executed: { label: "已执行", tone: "ok", icon: Check, color: "text-ok" },
  failed: { label: "执行失败", tone: "danger", icon: AlertTriangle, color: "text-danger" },
};

function KeyValues({ data }: { data: Record<string, unknown> }) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
      {Object.entries(data).slice(0, 8).map(([key, value]) => (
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
  const emailSubject = useData((s) => (approval.email_id ? s.emails.find((e) => e.id === approval.email_id)?.subject : undefined));
  const { decide, selectEmail } = useData.getState();
  const [armed, setArmed] = useState(false);
  const [argsOpen, setArgsOpen] = useState(approval.status === "pending");
  const [detailOpen, setDetailOpen] = useState(false);
  const [openingArtifact, setOpeningArtifact] = useState(false);
  const [artifactError, setArtifactError] = useState<string | null>(null);
  const { status } = approval;
  const pending = status === "pending";
  const sending = approval.server === "mail_actions" && approval.tool === "send_reply";
  const label = toolLabel(approval.server, approval.tool);
  const { icon: Icon, color } = STATUS[status];
  const artifact = artifactLabel(approval);
  const openArtifact = async () => {
    setOpeningArtifact(true);
    setArtifactError(null);
    try {
      await api.openApprovalArtifact(approval.id);
    } catch (error) {
      setArtifactError(errorMessage(error));
    } finally {
      setOpeningArtifact(false);
    }
  };

  // 真实发信需要点两次：第一次只是“上膛”，失焦即解除
  const approve = () => (sending && !armed ? setArmed(true) : (setArmed(false), void decide(approval.id, "approve")));

  return (
    <div className={cx("rounded-lg border bg-surface", pending ? "border-warn/40" : "border-line", compact ? "text-[12.5px]" : "text-[13px]")} data-approval-id={approval.id} data-status={status}>
      <div className="flex items-start gap-2 px-3 pb-2 pt-2.5">
        <Icon className={cx("mt-0.5 size-4 shrink-0", color)} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <code className="font-mono text-[12.5px] font-semibold text-ink">{approval.server}.{approval.tool}</code>
            <Badge tone={STATUS[status].tone}>{STATUS[status].label}</Badge>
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
          <button type="button" onClick={() => void selectEmail(approval.email_id)} className="inline-flex max-w-full items-center gap-1 rounded text-[11.5px] text-info hover:underline" title="在邮件列表中查看关联邮件">
            <Mail className="size-3 shrink-0" />
            <span className="truncate">{emailSubject ?? approval.email_id}</span>
          </button>
        )}
        <div>
          <button type="button" aria-expanded={argsOpen} onClick={() => setArgsOpen((v) => !v)} className="mb-1 inline-flex items-center gap-1 text-[11px] font-medium text-ink-3 hover:text-ink">
            <Chevron open={argsOpen} />
            调用参数（JSON）
          </button>
          {argsOpen && <JsonBlock value={approval.arguments} maxHeight={compact ? 160 : 220} />}
        </div>

        {sending && pending && <Notice tone="warn">批准后将用该邮箱的授权码真实发出这封邮件，发送后无法撤回。请先核对收件人与正文。</Notice>}
        {pending && (
          <div className="flex items-center gap-2 pt-0.5">
            <Button size="sm" variant={armed ? "danger" : "primary"} busy={busy} icon={busy ? undefined : <Check className="size-3.5" />} onClick={approve} onBlur={() => setArmed(false)}>
              {busy ? "执行中…" : armed ? "再点一次确认发送" : sending ? "批准并发送" : "批准执行"}
            </Button>
            <Button size="sm" disabled={busy} icon={<X className="size-3.5" />} onClick={() => void decide(approval.id, "reject")}>拒绝</Button>
          </div>
        )}
        {status === "approved" && (
          <div className="flex items-center gap-1.5 text-xs text-info">
            <Spinner /> 正在执行…
          </div>
        )}
        {status === "executed" && (
          <div className="space-y-1.5 rounded-md border border-ok/20 bg-ok-soft px-2.5 py-2">
            <div className="flex items-center gap-1.5 text-xs font-medium text-ok">
              <Check className="size-3.5" />
              执行完成{approval.executed_at ? ` · ${formatShort(approval.executed_at)}` : ""}
            </div>
            {artifact && (
              <Button size="sm" busy={openingArtifact} onClick={() => void openArtifact()}
                icon={approval.server === "file_archiver" ? <FolderOpen className="size-3.5" /> : <ExternalLink className="size-3.5" />}>
                {artifact}
              </Button>
            )}
            {artifactError && <Notice tone="danger"><span role="alert">{artifactError}</span></Notice>}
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
        {status === "failed" && (
          <Notice tone="danger">
            <div className="font-medium">执行失败</div>
            <div className="mt-0.5 break-words">{approval.error ?? "未知错误"}</div>
          </Notice>
        )}
        {status === "rejected" && <p className="text-xs text-ink-3">已拒绝，未执行任何操作{approval.note ? `（${approval.note}）` : ""}。</p>}
      </div>
    </div>
  );
}

type ApprovalFilter = "pending" | "done" | "all";

/** 审批动作页签：按状态筛选的卡片流。 */
export function ApprovalsTab({ hidden }: { hidden: boolean }) {
  const approvals = useData((s) => s.approvals);
  const byId = useData((s) => s.approvalsById);
  const pendingCount = useData((s) => s.pendingCount);
  const [filter, setFilter] = useState<ApprovalFilter>("pending");
  const items = useMemo(
    () => approvals.map((a) => byId[a.id] ?? a).filter((a) => filter === "all" || (filter === "pending") === (a.status === "pending")),
    [approvals, byId, filter],
  );

  return (
    <div className={cx("flex min-h-0 flex-1 flex-col", hidden && "hidden")}>
      <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-line px-3">
        <Segmented value={filter} onChange={setFilter} options={[{ value: "pending", label: `待审批 ${pendingCount}` }, { value: "done", label: "已处理" }, { value: "all", label: "全部" }]} />
        <IconButton label="刷新审批列表" onClick={() => void useData.getState().refreshApprovals()}>
          <RefreshCw className="size-3.5" />
        </IconButton>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {items.length === 0 ? (
          <EmptyState icon={<ShieldCheck className="size-6" />} title={filter === "pending" ? "没有待审批的动作" : "暂无记录"} hint="Agent、自然语言规则或你手动发起的 MCP 动作会出现在这里。任何会改变外部状态的动作，批准后才会执行。" />
        ) : (
          items.map((approval) => <ApprovalCard key={approval.id} approval={approval} />)
        )}
      </div>
    </div>
  );
}
