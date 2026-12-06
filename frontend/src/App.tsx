import { useEffect } from "react";
import type { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { cx } from "./lib/cx";
import { useChat } from "./store/chat";
import { useData } from "./store/data";
import { useColumns, useLayout } from "./store/layout";
import { useUi } from "./store/ui";
import { Resizer } from "./components/Resizer";
import { AccountDialog } from "./dialogs/AccountDialog";
import { LlmDialog } from "./dialogs/LlmDialog";
import { McpDialog } from "./dialogs/McpDialog";
import { RulesDialog } from "./dialogs/RulesDialog";
import { EmailDetail } from "./components/EmailDetail";
import { EmailList } from "./components/EmailList";
import { RightPanel } from "./components/RightPanel";
import { Sidebar } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { ConfirmHost, ToastHost } from "./components/ui";

function useBootstrap() {
  const init = useData((s) => s.init);
  const refreshHealth = useData((s) => s.refreshHealth);
  const refreshApprovals = useData((s) => s.refreshApprovals);
  const epoch = useData((s) => s.epoch);
  const loadSessions = useChat((s) => s.loadSessions);
  const resetChat = useChat((s) => s.reset);

  useEffect(() => {
    void init().then(loadSessions);
  }, [init, loadSessions]);

  // 工作区切换 / 演示重置后清空对话
  useEffect(() => {
    if (epoch > 0) resetChat();
  }, [epoch, resetChat]);

  // 心跳与审批轮询（规则在后台同步时也会产生待审批动作）
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void refreshHealth();
      void refreshApprovals();
    }, 6000);
    return () => window.clearInterval(timer);
  }, [refreshHealth, refreshApprovals]);
}

function ActiveDialog() {
  const dialog = useUi((s) => s.dialog);
  switch (dialog) {
    case "mcp":
      return <McpDialog />;
    case "rules":
      return <RulesDialog />;
    case "llm":
      return <LlmDialog />;
    case "account":
      return <AccountDialog />;
    default:
      return null;
  }
}

function ProgressBar() {
  const active = useUi((s) => s.busy["import"] === true || s.busy["reset"] === true || s.busy["classify"] === true);
  if (!active) return null;
  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-50 h-0.5 overflow-hidden bg-transparent" role="progressbar" aria-label="处理中">
      <div className="h-full w-1/4 bg-accent" style={{ animation: "ma-indeterminate 1.1s ease-in-out infinite" }} />
    </div>
  );
}

/** 一栏的外壳：外层负责宽度与折叠动画，内层保持展开时的宽度，这样折叠过程中内容不会被反复重排。 */
function Pane({ name, shown, full, collapsed, dragging, children }: { name: string; shown: number; full: number; collapsed: boolean; dragging: boolean; children: ReactNode }) {
  return (
    <div
      data-pane={name}
      style={{ width: shown }}
      className={cx("relative min-h-0 shrink-0 overflow-hidden", !dragging && "transition-[width] duration-150 ease-out")}
      aria-hidden={collapsed || undefined}
      inert={collapsed || undefined}
    >
      <div style={{ width: full }} className="h-full [&>*]:h-full">
        {children}
      </div>
    </div>
  );
}

function Columns() {
  const { widths, shown, collapsed } = useColumns();
  const dragging = useLayout((s) => s.dragging);
  return (
    <main className="flex min-h-0 flex-1">
      <Pane name="left" shown={shown.left} full={widths.left} collapsed={collapsed.left} dragging={dragging}>
        <Sidebar />
      </Pane>
      {!collapsed.left && <Resizer column="left" grow="left" label="调整左栏宽度" />}
      <Pane name="list" shown={shown.list} full={widths.list} collapsed={false} dragging={dragging}>
        <EmailList />
      </Pane>
      <Resizer column="list" grow="left" label="调整邮件列表宽度" />
      <div className="flex min-h-0 min-w-0 flex-1">
        <EmailDetail />
      </div>
      {!collapsed.right && <Resizer column="right" grow="right" label="调整 Agent 栏宽度" />}
      <Pane name="right" shown={shown.right} full={widths.right} collapsed={collapsed.right} dragging={dragging}>
        <RightPanel />
      </Pane>
    </main>
  );
}

export function App() {
  useBootstrap();
  const online = useData((s) => s.online);

  return (
    <div className="flex h-full flex-col bg-canvas">
      <ProgressBar />
      <TopBar />
      {online === false && (
        <div className="flex items-center justify-center gap-2 bg-danger-soft px-4 py-1.5 text-xs text-danger" role="alert">
          <AlertTriangle className="size-3.5" />
          连接不到本地后端服务，界面数据可能已过期。请确认 MailAgent Hub 仍在运行；恢复后会自动重连。
        </div>
      )}
      <Columns />
      <ActiveDialog />
      <ConfirmHost />
      <ToastHost />
    </div>
  );
}
