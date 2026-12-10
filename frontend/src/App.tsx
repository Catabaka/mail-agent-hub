import { Suspense, lazy, useEffect, useRef } from "react";
import type { KeyboardEvent, PointerEvent, ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { KEYBOARD_STEP, LIMITS, maxWidthFor } from "./lib/layout";
import type { ColumnKey } from "./lib/layout";
import { cx } from "./lib/format";
import { useChat } from "./store/chat";
import { useData } from "./store/data";
import { hasCompletedOnboarding, resizeTo, shouldAutoOpenOnboarding, useColumns, useLayout } from "./store/layout";
import { useUi } from "./store/ui";
import { EmailDetail } from "./components/EmailDetail";
import { EmailList } from "./components/EmailList";
import { RightPanel } from "./components/AgentPanel";
import { Sidebar } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { ConfirmHost, ToastHost } from "./components/ui";

// 配置弹窗按需加载：首屏不必下载它们的代码
const DIALOGS = {
  mcp: lazy(() => import("./dialogs/McpDialog")),
  rules: lazy(() => import("./dialogs/RulesDialog")),
  llm: lazy(() => import("./dialogs/LlmDialog")),
  account: lazy(() => import("./dialogs/AccountDialog")),
  onboarding: lazy(() => import("./dialogs/OnboardingDialog")),
};

function useBootstrap() {
  const epoch = useData((s) => s.epoch);
  useEffect(() => {
    let active = true;
    void useData.getState().init().then(() => {
      if (!active) return;
      void useChat.getState().loadSessions();
      const { online, health, epoch, accounts, accountsLoaded } = useData.getState();
      const ui = useUi.getState();
      if (!online || !health || epoch > 0 || ui.busy.reset || ui.dialog) return;
      const realCount = accountsLoaded ? accounts.filter((account) => !account.is_demo).length : null;
      if (shouldAutoOpenOnboarding(hasCompletedOnboarding(), health.llm_configured, health.workspace, realCount)) {
        ui.openDialog("onboarding");
      }
    });
    // 心跳与审批轮询（规则在后台同步时也会产生待审批动作）
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void useData.getState().refreshHealth();
      void useData.getState().refreshApprovals();
    }, 6000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  // 工作区切换 / 演示重置后清空对话
  useEffect(() => {
    if (epoch > 0) useChat.getState().reset();
  }, [epoch]);
}

function ActiveDialog() {
  const name = useUi((s) => s.dialog);
  const Dialog = name ? DIALOGS[name] : null;
  return Dialog && <Suspense fallback={null}><Dialog /></Suspense>;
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

/**
 * 两栏之间的分隔条：拖拽调宽，双击（或 Home 键）恢复默认，方向键微调（Shift 加速）。
 * `grow` 表示向右拖是让哪一侧变宽：left = 它左边那一栏（左栏、邮件列表），right = 它右边那一栏（Agent 栏）。
 */
function Resizer({ column, grow, label }: { column: ColumnKey; grow: "left" | "right"; label: string }) {
  const { widths, collapsed, viewport } = useColumns();
  const rawWidths = useLayout((s) => s.widths);
  const dragging = useLayout((s) => s.dragging);
  const { setWidth, commit, reset, setDragging } = useLayout.getState();
  const drag = useRef<{ x: number; width: number; frame: number } | null>(null);
  const sign = grow === "left" ? 1 : -1;
  const current = widths[column];

  const end = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    cancelAnimationFrame(drag.current.frame);
    drag.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
    document.body.classList.remove("ma-resizing");
    setDragging(false);
    commit();
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Home") reset(column);
    else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      setWidth(column, resizeTo(column, current + (event.shiftKey ? KEYBOARD_STEP * 4 : KEYBOARD_STEP) * (event.key === "ArrowRight" ? 1 : -1) * sign));
      commit();
    } else return;
    event.preventDefault();
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={current}
      aria-valuemin={LIMITS[column].min}
      aria-valuemax={maxWidthFor(column, { widths: rawWidths, collapsed }, viewport)}
      tabIndex={0}
      title={`${label}（拖动调整，双击恢复默认）`}
      className="group relative z-20 w-0 shrink-0 cursor-col-resize outline-none"
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { x: event.clientX, width: current, frame: 0 };
        document.body.classList.add("ma-resizing");
        setDragging(true);
      }}
      onPointerMove={(event) => {
        const state = drag.current;
        if (!state) return;
        const x = event.clientX;
        cancelAnimationFrame(state.frame);
        state.frame = requestAnimationFrame(() => setWidth(column, resizeTo(column, state.width + sign * (x - state.x))));
      }}
      onPointerUp={end}
      onPointerCancel={end}
      onDoubleClick={() => reset(column)}
      onKeyDown={onKeyDown}
    >
      {/* 命中区比可见线宽，悬停 / 聚焦 / 拖拽时显示一条强调线 */}
      <span
        aria-hidden
        className={cx(
          "absolute inset-y-0 -left-[3px] w-[7px] transition-colors after:absolute after:inset-y-0 after:left-[2px] after:w-[3px] after:rounded-full after:transition-colors",
          dragging ? "after:bg-accent/60" : "group-hover:after:bg-ink-3/40 group-focus-visible:after:bg-accent/60",
        )}
      />
    </div>
  );
}

/** 一栏的外壳：外层负责宽度与折叠动画，内层保持展开时的宽度，这样折叠过程中内容不会被反复重排。 */
function Pane({ name, shown, full, collapsed = false, children }: { name: ColumnKey; shown: number; full: number; collapsed?: boolean; children: ReactNode }) {
  const dragging = useLayout((s) => s.dragging);
  return (
    <div data-pane={name} style={{ width: shown }} className={cx("relative min-h-0 shrink-0 overflow-hidden", !dragging && "transition-[width] duration-150 ease-out")} aria-hidden={collapsed || undefined} inert={collapsed || undefined}>
      <div style={{ width: full }} className="h-full [&>*]:h-full">
        {children}
      </div>
    </div>
  );
}

function Columns() {
  const { widths, shown, collapsed } = useColumns();
  return (
    <main className="flex min-h-0 flex-1">
      <Pane name="left" shown={shown.left} full={widths.left} collapsed={collapsed.left}>
        <Sidebar />
      </Pane>
      {!collapsed.left && <Resizer column="left" grow="left" label="调整左栏宽度" />}
      <Pane name="list" shown={shown.list} full={widths.list}>
        <EmailList />
      </Pane>
      <Resizer column="list" grow="left" label="调整邮件列表宽度" />
      <div className="flex min-h-0 min-w-0 flex-1">
        <EmailDetail />
      </div>
      {!collapsed.right && <Resizer column="right" grow="right" label="调整 Agent 栏宽度" />}
      <Pane name="right" shown={shown.right} full={widths.right} collapsed={collapsed.right}>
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
