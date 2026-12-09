import { memo, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ArrowUp, Bot, Brain, Check, ChevronDown, Plus, Square, Trash2, Wrench, X } from "lucide-react";
import { groupSteps, summarizeSteps } from "../lib/chatBlocks";
import type { StepBlock, ToolBlock as ToolBlockData } from "../lib/chatBlocks";
import { cx, formatListTime } from "../lib/format";
import { Markdown } from "../lib/markdown";
import { useChat } from "../store/chat";
import type { Turn } from "../store/chat";
import { useData } from "../store/data";
import { useUi } from "../store/ui";
import type { RightTab } from "../store/ui";
import { ApprovalCard, ApprovalsTab, toolLabel } from "./ApprovalCard";
import { Button, Chevron, EmptyState, IconButton, JsonBlock, Notice, Spinner, useDismiss } from "./ui";

const SUGGESTIONS = ["总结一下最紧急的几封邮件，按截止时间排序", "帮我给当前这封邮件建一个日程提醒", "为当前这封邮件起草一封回复", "哪些邮件需要我回复？"];

const { openDialog, setRightTab } = useUi.getState();
const configureLlm = () => openDialog("llm");

function ThinkingBlock({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-md border border-line bg-panel">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-xs text-ink-2 hover:text-ink">
        <Chevron open={open} />
        <Brain className="size-3.5 shrink-0 text-ink-3" />
        <span className="font-medium">思考过程</span>
      </button>
      {open && <p className="whitespace-pre-wrap border-t border-line px-2.5 py-2 text-xs leading-relaxed text-ink-3">{text}</p>}
    </div>
  );
}

function ToolBlock({ block, live }: { block: ToolBlockData; live: boolean }) {
  const [open, setOpen] = useState(false);
  // 需审批的调用直接显示完整审批卡片（工具名、参数、批准/拒绝都在里面），不再重复画一行
  if (block.approval) return <ApprovalCard approval={block.approval} compact />;
  const { result } = block;
  const label = toolLabel(block.server, block.tool);

  return (
    <div className="rounded-md border border-line bg-surface">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-xs hover:bg-hover">
        <Chevron open={open} className="size-3 text-ink-3" />
        <Wrench className="size-3.5 shrink-0 text-ink-3" />
        <code className="min-w-0 flex-1 truncate font-mono text-[12px] font-medium text-ink">{block.server}.{block.tool}</code>
        {label && <span className="hidden shrink-0 text-ink-3 sm:inline">{label}</span>}
        {!result ? (
          live && <Spinner className="text-ink-3" />
        ) : result.ok ? (
          <Check className="size-3.5 shrink-0 text-ok" aria-label="调用成功" />
        ) : (
          <X className="size-3.5 shrink-0 text-danger" aria-label="调用失败" />
        )}
      </button>
      {open && (
        <div className="space-y-2 border-t border-line px-2.5 py-2">
          <div>
            <div className="mb-1 text-[11px] text-ink-3">参数</div>
            <JsonBlock value={block.args} maxHeight={140} />
          </div>
          {result && (
            <div>
              <div className="mb-1 text-[11px] text-ink-3">{result.ok ? "返回" : "错误"}</div>
              <JsonBlock value={result.ok ? (result.payload?.structured ?? result.payload?.text ?? "") : (result.error ?? "未知错误")} maxHeight={180} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function stepsTitle(items: StepBlock[], live: boolean) {
  const { tools, running } = summarizeSteps(items);
  if (!live) return tools > 0 ? `已完成 ${tools} 步检索与分析` : "思考过程";
  const done = tools - (running ? 1 : 0);
  if (running) return `正在调用 ${toolLabel(running.server, running.tool) || running.tool}…${done > 0 ? `（已完成 ${done} 步）` : ""}`;
  return tools > 0 ? `已完成 ${tools} 步，继续处理中…` : "思考中…";
}

/** 连续的「思考 + 工具调用」收成一条胶囊摘要，点开才看明细：把视觉重心留给最终回答和审批卡片。 */
function StepsGroup({ items, live }: { items: StepBlock[]; live: boolean }) {
  const [open, setOpen] = useState(false);
  const { failed, names } = summarizeSteps(items);
  const Icon = failed > 0 ? AlertTriangle : Check;

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={names.length ? `调用的工具：${names.join("、")}` : undefined}
        className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-line bg-panel py-1 pl-2.5 pr-2 text-xs text-ink-2 transition-colors hover:border-line-strong hover:text-ink"
      >
        {live ? <Spinner className="text-ink-3" /> : <Icon className={cx("size-3.5 shrink-0", failed > 0 ? "text-warn" : "text-ok")} />}
        <span className="min-w-0 truncate font-medium">{stepsTitle(items, live)}</span>
        {failed > 0 && !live && <span className="shrink-0 text-warn">· {failed} 步失败</span>}
        {!live && names.length > 0 && <span className="hidden min-w-0 truncate text-ink-3 sm:inline">{names.slice(0, 3).join(" · ")}</span>}
        <ChevronDown className={cx("size-3.5 shrink-0 text-ink-3 transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="ma-fade-in ml-3 mt-2 space-y-1.5 border-l border-line pl-2.5">
          {items.map((item, index) => (item.kind === "thinking" ? <ThinkingBlock key={index} text={item.text} /> : <ToolBlock key={`${item.callId}-${index}`} block={item} live={live} />))}
        </div>
      )}
    </div>
  );
}

/** 一轮助手回复。按 turn 引用记忆化：流式时只有正在生成的那一轮会重渲染。 */
const AssistantTurn = memo(function AssistantTurn({ turn }: { turn: Turn }) {
  const blocks = useMemo(() => groupSteps(turn.blocks), [turn.blocks]);
  const streaming = turn.status === "streaming";

  return (
    <div className="space-y-3">
      {blocks.map((block, index) => {
        switch (block.kind) {
          case "steps":
            return <StepsGroup key={index} items={block.items} live={streaming && index === blocks.length - 1} />;
          case "text":
            return <Markdown key={index} text={block.text} />;
          case "tool":
            return <ToolBlock key={`${block.callId}-${index}`} block={block} live={streaming} />;
          case "error":
            return (
              <Notice key={index} tone="danger">
                <div className="break-words">{block.error.message}</div>
                {block.error.code === "LLM_NOT_CONFIGURED" && (
                  <button type="button" onClick={configureLlm} className="mt-1 font-medium underline">去配置 LLM 模型</button>
                )}
              </Notice>
            );
        }
      })}
      {streaming && blocks.length === 0 && (
        <div className="flex items-center gap-1.5 text-xs text-ink-3">
          <Spinner /> 正在连接 Agent…
        </div>
      )}
      {turn.status === "aborted" && <p className="text-xs text-ink-3">已停止生成。</p>}
      {turn.finish === "awaiting_approval" && (
        <p className="text-xs text-ink-3">
          有动作在等你批准——可直接在上方卡片操作，或到
          <button type="button" onClick={() => setRightTab("approvals")} className="mx-0.5 text-info hover:underline">审批动作</button>
          查看全部。
        </p>
      )}
      {turn.finish === "max_steps" && <p className="text-xs text-ink-3">已达到单轮最大步数，可以继续追问让它接着做。</p>}
    </div>
  );
});

const UserTurn = memo(function UserTurn({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[88%] whitespace-pre-wrap break-words rounded-lg rounded-br-sm bg-active px-3 py-2 text-[13px] leading-relaxed text-ink">{text}</div>
    </div>
  );
});

function SessionMenu() {
  const sessions = useChat((s) => s.sessions);
  const sessionId = useChat((s) => s.sessionId);
  const streaming = useChat((s) => s.streaming);
  const [open, setOpen] = useState(false);
  const box = useDismiss(open, () => setOpen(false));
  const current = sessions.find((s) => s.id === sessionId);
  const { openSession, deleteSession } = useChat.getState();

  return (
    <div ref={box} className="relative min-w-0 flex-1">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="flex h-7 max-w-full items-center gap-1 rounded-md px-1.5 text-[13px] font-medium text-ink hover:bg-hover">
        <span className="truncate">{current?.title ?? "新对话"}</span>
        <ChevronDown className="size-3.5 shrink-0 text-ink-3" />
      </button>
      {open && (
        <div className="ma-fade-in absolute left-0 top-8 z-20 max-h-72 w-[320px] overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-[0_8px_24px_rgba(0,0,0,0.12)]">
          {sessions.length === 0 && <div className="px-2.5 py-3 text-xs text-ink-3">还没有历史会话</div>}
          {sessions.map((session) => (
            <div key={session.id} className={cx("group flex items-center gap-1 rounded-md pr-1", session.id === sessionId ? "bg-active" : "hover:bg-hover")}>
              <button type="button" disabled={streaming} onClick={() => (setOpen(false), void openSession(session.id))} className="min-w-0 flex-1 px-2.5 py-1.5 text-left">
                <div className="truncate text-[13px] text-ink">{session.title}</div>
                <div className="text-[11px] text-ink-3">{formatListTime(session.updated_at)}</div>
              </button>
              <IconButton label="删除会话" size="sm" className="opacity-0 group-hover:opacity-100" onClick={() => void deleteSession(session.id)}>
                <Trash2 className="size-3.5" />
              </IconButton>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Composer() {
  const streaming = useChat((s) => s.streaming);
  const includeEmail = useChat((s) => s.includeEmail);
  const subject = useData((s) => s.detail?.subject);
  const hasDetail = useData((s) => s.detail !== null);
  const llm = useData((s) => s.llm);
  const toolCheck = useData((s) => s.toolCheck);
  const [text, setText] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);
  const { send, stop, setIncludeEmail } = useChat.getState();
  // 用户刚检测过当前这个模型，并且它不会调用工具：Agent 读不了邮件，提前说清楚
  const noTools = Boolean(llm?.configured && toolCheck && !toolCheck.supported && toolCheck.key === `${llm.base_url}|${llm.model}`);

  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [text]);

  const submit = () => {
    const value = text.trim();
    if (!value || streaming) return;
    setText("");
    void send(value);
  };

  return (
    <div className="shrink-0 border-t border-line bg-surface p-3">
      {llm && !llm.configured && (
        <Notice tone="warn" className="mb-2">
          尚未配置大模型，Agent 对话不可用。
          <button type="button" onClick={configureLlm} className="ml-1 font-medium underline">去配置</button>
        </Notice>
      )}
      {noTools && (
        <Notice tone="warn" className="mb-2">
          检测显示：模型 <code className="font-mono">{llm?.model}</code> 不会调用工具，Agent 读不了邮件、也用不了 MCP。请换一个（如 gpt-4o）。
          <button type="button" onClick={configureLlm} className="ml-1 font-medium underline">去更换</button>
        </Notice>
      )}
      {hasDetail && (
        <label className="mb-2 flex cursor-pointer items-center gap-1.5 text-[11.5px] text-ink-2">
          <input type="checkbox" checked={includeEmail} onChange={(e) => setIncludeEmail(e.target.checked)} className="size-3.5 accent-accent" />
          <span className="min-w-0 truncate">
            附带当前邮件：<span className="text-ink-3">{subject}</span>
          </span>
        </label>
      )}
      <div className="flex items-end gap-2 rounded-lg border border-line-strong bg-surface p-1.5 focus-within:border-accent focus-within:shadow-[0_0_0_3px_rgb(24_24_27/0.08)]">
        <textarea
          ref={area}
          value={text}
          rows={1}
          maxLength={8000}
          placeholder="问 Agent：总结、建日程、归档附件、起草回复…"
          aria-label="发给 Agent 的消息"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          className="max-h-[140px] min-h-7 flex-1 resize-none bg-transparent px-1.5 py-1 text-[13px] leading-relaxed outline-none placeholder:text-ink-3"
        />
        {streaming ? (
          <button type="button" onClick={stop} aria-label="停止生成" title="停止生成" className="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent text-white hover:bg-accent-hover">
            <Square className="size-3 fill-current" />
          </button>
        ) : (
          <button type="button" onClick={submit} disabled={!text.trim()} aria-label="发送" title="发送（Enter）；Shift+Enter 换行" className="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent text-white hover:bg-accent-hover disabled:bg-line-strong">
            <ArrowUp className="size-4" />
          </button>
        )}
      </div>
    </div>
  );
}

export function AgentPanel({ hidden }: { hidden?: boolean }) {
  const turns = useChat((s) => s.turns);
  const loading = useChat((s) => s.loading);
  const streaming = useChat((s) => s.streaming);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const { newSession, send } = useChat.getState();

  // 贴底滚动：用户向上翻阅时不抢滚动条
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [turns]);

  return (
    <div className={cx("flex min-h-0 flex-1 flex-col", hidden && "hidden")}>
      <div className="flex h-10 shrink-0 items-center gap-1 border-b border-line px-2">
        <SessionMenu />
        <Button size="sm" variant="ghost" icon={<Plus className="size-3.5" />} onClick={newSession} disabled={turns.length === 0 && !streaming}>新对话</Button>
      </div>
      <div
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
        }}
        className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3.5 py-3.5"
        aria-live="polite"
      >
        {loading && <Spinner className="mx-auto text-ink-3" />}
        {turns.length === 0 && !loading && (
          <div className="pt-2">
            <EmptyState icon={<Bot className="size-6" />} title="内置邮件 Agent" hint="它能读邮件、调用 MCP 工具。会改变外部状态的动作都会先生成审批卡片，由你决定是否执行。" />
            <div className="mt-1 flex flex-col gap-1.5">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  disabled={streaming}
                  onClick={() => void send(suggestion)}
                  className="rounded-md border border-line bg-surface px-3 py-2 text-left text-xs text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink disabled:opacity-60"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((turn) => (turn.role === "user" ? <UserTurn key={turn.id} text={turn.text} /> : <AssistantTurn key={turn.id} turn={turn} />))}
      </div>
      <Composer />
    </div>
  );
}

const TABS: Array<{ id: RightTab; label: string }> = [
  { id: "chat", label: "Agent 对话" },
  { id: "approvals", label: "审批动作" },
];

/** 右栏：内置 Agent 对话 + MCP 审批动作卡片流。两个页签都常驻挂载，切换不丢滚动位置与流式状态。 */
export function RightPanel() {
  const tab = useUi((s) => s.rightTab);
  const pendingCount = useData((s) => s.pendingCount);

  return (
    <aside className="flex min-h-0 flex-col border-l border-line bg-panel" aria-label="Agent 与审批">
      <div className="flex h-11 shrink-0 items-end gap-5 border-b border-line bg-surface px-4" role="tablist">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => setRightTab(item.id)}
            className={cx("-mb-px inline-flex h-full items-center gap-1.5 border-b-2 text-[13px] font-medium transition-colors", tab === item.id ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink")}
          >
            {item.label}
            {item.id === "approvals" && pendingCount > 0 && <span className="min-w-4 rounded-full bg-warn px-1 text-center text-[10.5px] font-semibold leading-4 text-white tabular">{pendingCount}</span>}
          </button>
        ))}
      </div>
      <AgentPanel hidden={tab !== "chat"} />
      <ApprovalsTab hidden={tab !== "approvals"} />
    </aside>
  );
}
