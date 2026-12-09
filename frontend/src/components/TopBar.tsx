import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Mail, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, RotateCcw, Search, X } from "lucide-react";
import { cx } from "../lib/format";
import { useData } from "../store/data";
import { useColumns, useLayout } from "../store/layout";
import { useBusy, useUi } from "../store/ui";
import { Badge, IconButton, Spinner } from "./ui";

/** 搜索框：输入防抖 280ms 后再查；外部清空过滤条件（导入 / 重置 / 退出演示）时同步输入框；按 / 聚焦，Esc 清空。 */
function SearchBox() {
  const q = useData((s) => s.filter.q);
  const [text, setText] = useState(q);
  const lastSent = useRef(q);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (q !== lastSent.current) setText((lastSent.current = q));
  }, [q]);

  useEffect(() => {
    if (text === lastSent.current) return;
    const timer = window.setTimeout(() => void useData.getState().setFilter({ q: (lastSent.current = text) }), 280);
    return () => window.clearTimeout(timer);
  }, [text]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      if (event.key === "/" && !typing) {
        event.preventDefault();
        input.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="relative w-full max-w-[420px]">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-3" />
      <input
        ref={input}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && (setText(""), e.currentTarget.blur())}
        placeholder="搜索主题、发件人、正文    按 / 聚焦"
        maxLength={200}
        aria-label="搜索邮件"
        className="field h-8 pl-8 pr-7"
      />
      {text && (
        <button type="button" aria-label="清除搜索" onClick={() => (setText(""), input.current?.focus())} className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-ink-3 hover:bg-hover hover:text-ink">
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}

export function TopBar() {
  const workspace = useData((s) => s.health?.workspace);
  const online = useData((s) => s.online);
  const llmMissing = useData((s) => s.llm?.configured === false);
  const pendingCount = useData((s) => s.pendingCount);
  const resetting = useBusy("reset");
  const { leftBar, collapsed } = useColumns();
  const dragging = useLayout((s) => s.dragging);
  const toggle = useLayout((s) => s.toggle);
  const { ask, openDialog } = useUi.getState();

  const onReset = async () => {
    const ok =
      workspace !== "live" ||
      (await ask({
        title: "切换到演示工作区并重置？",
        body: "将清空演示数据并重新导入 20 封演示邮件，随后界面切换到演示工作区。你的真实邮箱数据不受影响，可随时在左栏退出演示。",
        confirmLabel: "重置并切换",
      }));
    if (ok) await useData.getState().resetDemo();
  };

  return (
    <header className="flex h-12 shrink-0 items-center border-b border-line bg-surface">
      <div style={{ width: leftBar }} className={cx("flex h-full shrink-0 items-center overflow-hidden border-r border-line", !dragging && "transition-[width] duration-150 ease-out", collapsed.left ? "justify-center" : "gap-2.5 pl-4 pr-2")}>
        {!collapsed.left && (
          <>
            <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-accent text-white">
              <Mail className="size-3.5" />
            </span>
            <span className="min-w-0 flex-1 truncate text-[14px] font-semibold tracking-tight text-ink">MailAgent Hub</span>
          </>
        )}
        <IconButton label={collapsed.left ? "展开左栏（邮箱与分类）" : "折叠左栏"} aria-expanded={!collapsed.left} onClick={() => toggle("left")}>
          {collapsed.left ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
        </IconButton>
      </div>

      <div className="flex min-w-0 flex-1 items-center gap-3 px-4">
        <SearchBox />
        {workspace && (
          <Badge tone={workspace === "demo" ? "info" : "ok"} title={workspace === "demo" ? "当前在演示工作区，数据与真实邮箱隔离" : "当前在真实邮箱工作区"}>
            {workspace === "demo" ? "演示工作区" : "真实邮箱"}
          </Badge>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-3 pr-4">
        {online === false && (
          <span className="inline-flex items-center gap-1 text-xs text-danger" role="status">
            <AlertTriangle className="size-3.5" />
            后端无响应
          </span>
        )}
        {llmMissing && (
          <button type="button" onClick={() => openDialog("llm")} title="未配置大模型时使用本地规则兜底分类；填入 API 后启用 LLM 抽取与 Agent 对话"
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-warn/25 bg-warn-soft px-2 text-xs font-medium text-warn hover:border-warn/40">
            <span className="size-1.5 rounded-full bg-warn" />
            未配置 LLM
          </button>
        )}
        <button type="button" onClick={() => void onReset()} disabled={resetting} title="清空演示数据并重新导入 20 封演示邮件，一键回到演示初始状态"
          className="inline-flex h-8 items-center gap-1.5 rounded-md bg-accent px-3.5 text-[13px] font-semibold text-white ring-1 ring-black/10 transition-colors hover:bg-accent-hover disabled:bg-ink-3">
          {resetting ? <Spinner /> : <RotateCcw className="size-3.5" />}
          {resetting ? "重置中…" : "演示模式一键重置"}
        </button>
        <span className="relative">
          <IconButton label={collapsed.right ? "展开 Agent 栏" : "折叠 Agent 栏"} aria-expanded={!collapsed.right} onClick={() => toggle("right")}>
            {collapsed.right ? <PanelRightOpen className="size-4" /> : <PanelRightClose className="size-4" />}
          </IconButton>
          {collapsed.right && pendingCount > 0 && (
            <span className="pointer-events-none absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-warn px-1 text-center text-[10px] font-semibold leading-4 text-white tabular" title={`${pendingCount} 个待审批动作`}>
              {pendingCount}
            </span>
          )}
        </span>
      </div>
    </header>
  );
}
