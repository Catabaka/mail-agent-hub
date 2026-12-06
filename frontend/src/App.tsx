import { useEffect } from "react";
import { AlertTriangle } from "lucide-react";
import { useChat } from "./store/chat";
import { useData } from "./store/data";
import { useUi } from "./store/ui";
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
      <main className="grid min-h-0 flex-1 grid-cols-[clamp(200px,15vw,232px)_minmax(0,1fr)_clamp(320px,26vw,400px)]">
        <Sidebar />
        <div className="flex min-h-0 min-w-0">
          <EmailList />
          <EmailDetail />
        </div>
        <RightPanel />
      </main>
      <ActiveDialog />
      <ConfirmHost />
      <ToastHost />
    </div>
  );
}
