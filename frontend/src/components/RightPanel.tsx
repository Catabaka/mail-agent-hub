import { useMemo, useState } from "react";
import { RefreshCw, ShieldCheck } from "lucide-react";
import { cx } from "../lib/cx";
import { useData } from "../store/data";
import { useUi } from "../store/ui";
import { AgentPanel } from "./AgentPanel";
import { ApprovalCard } from "./ApprovalCard";
import { EmptyState, IconButton, Segmented } from "./ui";

type Filter = "pending" | "done" | "all";

function ApprovalsTab({ hidden }: { hidden: boolean }) {
  const approvals = useData((s) => s.approvals);
  const byId = useData((s) => s.approvalsById);
  const pendingCount = useData((s) => s.pendingCount);
  const refresh = useData((s) => s.refreshApprovals);
  const [filter, setFilter] = useState<Filter>("pending");

  const items = useMemo(() => {
    const live = approvals.map((a) => byId[a.id] ?? a);
    if (filter === "pending") return live.filter((a) => a.status === "pending");
    if (filter === "done") return live.filter((a) => a.status !== "pending");
    return live;
  }, [approvals, byId, filter]);

  return (
    <div className={cx("flex min-h-0 flex-1 flex-col", hidden && "hidden")}>
      <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-line px-3">
        <Segmented
          value={filter}
          onChange={setFilter}
          options={[
            { value: "pending", label: `待审批 ${pendingCount}` },
            { value: "done", label: "已处理" },
            { value: "all", label: "全部" },
          ]}
        />
        <IconButton label="刷新审批列表" onClick={() => void refresh()}>
          <RefreshCw className="size-3.5" />
        </IconButton>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {items.length === 0 ? (
          <EmptyState
            icon={<ShieldCheck className="size-6" />}
            title={filter === "pending" ? "没有待审批的动作" : "暂无记录"}
            hint="Agent、自然语言规则或你手动发起的 MCP 动作会出现在这里。任何会改变外部状态的动作，批准后才会执行。"
          />
        ) : (
          items.map((approval) => <ApprovalCard key={approval.id} approval={approval} />)
        )}
      </div>
    </div>
  );
}

/** 右栏：内置 Agent 对话 + MCP 审批动作卡片流。两个页签都常驻挂载，切换不丢滚动位置与流式状态。 */
export function RightPanel() {
  const tab = useUi((s) => s.rightTab);
  const setTab = useUi((s) => s.setRightTab);
  const pendingCount = useData((s) => s.pendingCount);

  return (
    <aside className="flex min-h-0 flex-col border-l border-line bg-panel" aria-label="Agent 与审批">
      <div className="flex h-11 shrink-0 items-end gap-5 border-b border-line bg-surface px-4" role="tablist">
        {(
          [
            { id: "chat", label: "Agent 对话" },
            { id: "approvals", label: "审批动作" },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => setTab(item.id)}
            className={cx(
              "-mb-px inline-flex h-full items-center gap-1.5 border-b-2 text-[13px] font-medium transition-colors",
              tab === item.id ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink",
            )}
          >
            {item.label}
            {item.id === "approvals" && pendingCount > 0 && (
              <span className="min-w-4 rounded-full bg-warn px-1 text-center text-[10.5px] font-semibold leading-4 text-white tabular">{pendingCount}</span>
            )}
          </button>
        ))}
      </div>
      <AgentPanel hidden={tab !== "chat"} />
      <ApprovalsTab hidden={tab !== "approvals"} />
    </aside>
  );
}
