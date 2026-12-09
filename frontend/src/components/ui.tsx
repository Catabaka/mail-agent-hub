import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import type { ButtonHTMLAttributes, DependencyList, ReactNode } from "react";
import { AlarmClock, AlertTriangle, Check, ChevronRight, Flame, Info, Loader2, Reply, X } from "lucide-react";
import { errorMessage } from "../api/client";
import type { Category, Urgency } from "../api/types";
import { COUNTDOWN_TONE, TONE, countdown, cx, formatShort } from "../lib/format";
import type { Tone } from "../lib/format";
import { report, useUi } from "../store/ui";

// ---- 共享时钟：全站一个计时器；组件只订阅自己显示所需的派生值，值不变就不重渲染 ----

const clock = { now: Date.now(), timer: 0, listeners: new Set<() => void>() };

function subscribeClock(listener: () => void): () => void {
  if (clock.listeners.size === 0) {
    clock.now = Date.now();
    clock.timer = window.setInterval(() => {
      clock.now = Date.now();
      clock.listeners.forEach((l) => l());
    }, 30_000);
  }
  clock.listeners.add(listener);
  return () => {
    clock.listeners.delete(listener);
    if (clock.listeners.size === 0) window.clearInterval(clock.timer);
  };
}

/** 订阅 select(现在) 的结果（须是原始值）：例如倒计时文字、今天零点。 */
export const useClock = <T extends string | number>(select: (now: number) => T): T => useSyncExternalStore(subscribeClock, () => select(clock.now));

// ---- 异步状态 ----

/**
 * 组件内的异步动作：busy（进行中的 key）、error、上次成功的 value。
 * 只有最后一次 run 的结果算数；reset 或卸载会作废进行中的请求。传入 toastPrefix 时失败改为弹出提示。
 */
export function useAction<T = unknown>(toastPrefix?: string) {
  const [state, setState] = useState<{ busy: string | false; error: string | null; value: T | null }>({ busy: false, error: null, value: null });
  const ticket = useRef(0);
  useEffect(() => () => void ticket.current++, []);
  const reset = useCallback((error: string | null = null) => {
    ticket.current++;
    setState({ busy: false, error, value: null });
  }, []);
  const run = useCallback(
    async (task: () => Promise<T>, key = "busy"): Promise<T | undefined> => {
      const mine = ++ticket.current;
      setState({ busy: key, error: null, value: null });
      try {
        const value = await task();
        if (mine !== ticket.current) return undefined;
        setState({ busy: false, error: null, value });
        return value;
      } catch (error) {
        if (mine !== ticket.current) return undefined;
        if (toastPrefix !== undefined) report(error, toastPrefix || undefined);
        setState({ busy: false, error: toastPrefix === undefined ? errorMessage(error) : null, value: null });
        return undefined;
      }
    },
    [toastPrefix],
  );
  return { ...state, run, reset };
}

/** 随依赖变化加载数据，只采用最后一次请求的结果；失败时保留上次的数据并给出 error。 */
export function useLoad<T>(load: () => Promise<T>, deps: DependencyList) {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  const ticket = useRef(0);
  const reload = useCallback(async () => {
    const mine = ++ticket.current;
    try {
      const data = await load();
      if (mine === ticket.current) setState({ data, error: null });
    } catch (error) {
      if (mine === ticket.current) setState((s) => ({ data: s.data, error: errorMessage(error) }));
    }
  }, deps);
  useEffect(() => {
    void reload();
    return () => void ticket.current++;
  }, [reload]);
  const setData = useCallback((update: (data: T | null) => T | null) => setState((s) => ({ ...s, data: update(s.data) })), []);
  return { ...state, reload, setData };
}

/** 弹出菜单：打开时点到外面就关闭。 */
export function useDismiss<E extends HTMLElement = HTMLDivElement>(open: boolean, close: () => void) {
  const ref = useRef<E>(null);
  const onClose = useRef(close);
  onClose.current = close;
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => !ref.current?.contains(event.target as Node) && onClose.current();
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);
  return ref;
}

// ---- 基础控件 ----

export const Spinner = ({ className }: { className?: string }) => <Loader2 className={cx("ma-spin size-3.5 shrink-0", className)} aria-hidden />;

/** 展开 / 收起的小箭头。 */
export const Chevron = ({ open, className = "size-3" }: { open: boolean; className?: string }) => <ChevronRight className={cx("shrink-0 transition-transform", open && "rotate-90", className)} />;

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "soft";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-accent text-white hover:bg-accent-hover disabled:bg-ink-3",
  secondary: "border border-line-strong bg-surface text-ink hover:bg-hover disabled:text-ink-3 disabled:hover:bg-surface",
  soft: "bg-active text-ink hover:bg-line disabled:text-ink-3",
  ghost: "text-ink-2 hover:bg-hover hover:text-ink disabled:text-ink-3 disabled:hover:bg-transparent",
  danger: "border border-line-strong bg-surface text-danger hover:bg-danger-soft disabled:text-ink-3 disabled:hover:bg-surface",
};

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md";
  busy?: boolean;
  icon?: ReactNode;
}

export function Button({ variant = "secondary", size = "md", busy, icon, className, children, disabled, type = "button", ...rest }: ButtonProps) {
  const sizing = size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-[13px]";
  return (
    <button type={type} disabled={disabled || busy} className={cx("inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-medium transition-colors", sizing, VARIANTS[variant], className)} {...rest}>
      {busy ? <Spinner /> : icon}
      {children}
    </button>
  );
}

export function IconButton({ label, size = "md", className, type = "button", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; size?: "sm" | "md" }) {
  const base = "inline-flex shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-hover hover:text-ink disabled:text-ink-3 disabled:hover:bg-transparent";
  return <button type={type} title={label} aria-label={label} className={cx(base, size === "sm" ? "size-6" : "size-7", className)} {...rest} />;
}

export function Badge({ tone = "neutral", className, children, title }: { tone?: Tone | null; className?: string; children: ReactNode; title?: string }) {
  return <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-px text-[11px] font-medium leading-[18px]", tone && TONE[tone], className)}>{children}</span>;
}

export function Switch({ checked, onChange, disabled, label }: { checked: boolean; onChange: (value: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} title={label} disabled={disabled} onClick={() => onChange(!checked)}
      className={cx("relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full transition-colors disabled:opacity-50", checked ? "bg-accent" : "bg-line-strong")}>
      <span className={cx("inline-block size-3.5 rounded-full bg-white transition-transform", checked ? "translate-x-[16px]" : "translate-x-[2px]")} />
    </button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, className }: { value: T; options: Array<{ value: T; label: ReactNode; title?: string }>; onChange: (value: T) => void; className?: string }) {
  return (
    <div className={cx("inline-flex rounded-md bg-active p-0.5", className)} role="tablist">
      {options.map((option) => (
        <button key={option.value} type="button" role="tab" aria-selected={option.value === value} title={option.title} onClick={() => onChange(option.value)}
          className={cx("rounded px-2.5 py-0.5 text-xs font-medium transition-colors", option.value === value ? "bg-surface text-ink shadow-[0_0_0_1px_var(--color-line)]" : "text-ink-2 hover:text-ink")}>
          {option.label}
        </button>
      ))}
    </div>
  );
}

const modalStack: object[] = [];

/** 弹窗：Esc 只关闭最上层；打开时聚焦面板，关闭后把焦点还给原来的元素。action 给出“取消 + 主按钮”的页脚。 */
export function Modal({ title, subtitle, onClose, width = 640, children, action }: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  width?: number;
  children: ReactNode;
  action?: { label: ReactNode; onClick: () => void; busy?: boolean; danger?: boolean; autoFocus?: boolean };
}) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const token = {};
    modalStack.push(token);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && modalStack[modalStack.length - 1] === token) {
        event.preventDefault();
        closeRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    return () => {
      window.removeEventListener("keydown", onKey);
      modalStack.splice(modalStack.indexOf(token), 1);
      previous?.focus?.();
    };
  }, []);

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-6" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} style={{ width }}
        className="ma-fade-in flex max-h-full max-w-full flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-[0_12px_40px_rgba(0,0,0,0.14)] outline-none">
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
          <div className="min-w-0">
            <h2 id={titleId} className="text-[14px] font-semibold text-ink">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-ink-3">{subtitle}</p>}
          </div>
          <IconButton label="关闭" onClick={onClose} className="-mr-1.5 -mt-0.5">
            <X className="size-4" />
          </IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {action && (
          <div className="flex items-center justify-end gap-2 border-t border-line bg-panel px-5 py-3">
            <Button onClick={onClose}>取消</Button>
            <Button variant={action.danger ? "danger" : "primary"} busy={action.busy} onClick={action.onClick} autoFocus={action.autoFocus}>{action.label}</Button>
          </div>
        )}
      </div>
    </div>
  );
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cx("block", className)}>
      <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] leading-snug text-ink-3">{hint}</span>}
    </label>
  );
}

export function Checkbox({ checked, onChange, children }: { checked: boolean; onChange: (value: boolean) => void; children: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-[13px] text-ink">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-[3px] size-3.5 accent-accent" />
      <span className="leading-snug">{children}</span>
    </label>
  );
}

export function EmptyState({ icon, title, hint, action }: { icon?: ReactNode; title: string; hint?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      {icon && <div className="text-ink-3">{icon}</div>}
      <div className="text-[13px] font-medium text-ink-2">{title}</div>
      {hint && <div className="max-w-[260px] text-xs leading-relaxed text-ink-3">{hint}</div>}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}

export function JsonBlock({ value, className, maxHeight = 220 }: { value: unknown; className?: string; maxHeight?: number }) {
  return (
    <pre style={{ maxHeight }} className={cx("overflow-auto whitespace-pre-wrap break-all rounded-md border border-line bg-panel px-2.5 py-2 font-mono text-[12px] leading-[1.55] text-ink-2", className)}>
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

const NOTICE = {
  info: ["border-line bg-panel text-ink-2", Info],
  warn: ["border-warn/20 bg-warn-soft text-warn", AlertTriangle],
  danger: ["border-danger/20 bg-danger-soft text-danger", AlertTriangle],
  ok: ["border-ok/20 bg-ok-soft text-ok", Check],
} as const;

export function Notice({ tone = "info", children, className }: { tone?: keyof typeof NOTICE; children: ReactNode; className?: string }) {
  const [style, Icon] = NOTICE[tone];
  return (
    <div className={cx("flex items-start gap-2 rounded-md border px-2.5 py-2 text-xs leading-relaxed", style, className)}>
      <Icon className="mt-0.5 size-3.5 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

const TOAST_ICON = { err: [AlertTriangle, "text-danger"], ok: [Check, "text-ok"], info: [Info, "text-info"] } as const;

export function ToastHost() {
  const toasts = useUi((s) => s.toasts);
  const dismiss = useUi((s) => s.dismissToast);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-5 z-[60] flex flex-col items-center gap-2" aria-live="polite">
      {toasts.map((t) => {
        const [Icon, color] = TOAST_ICON[t.kind];
        return (
          <div key={t.id} role={t.kind === "err" ? "alert" : "status"}
            className={cx("ma-fade-in pointer-events-auto flex max-w-[560px] items-start gap-2 rounded-lg border bg-surface px-3 py-2 text-[13px] text-ink shadow-[0_6px_20px_rgba(0,0,0,0.10)]", t.kind === "err" ? "border-danger/25" : "border-line")}>
            <Icon className={cx("mt-0.5 size-3.5 shrink-0", color)} />
            <span className="min-w-0 break-words leading-snug">{t.text}</span>
            <button type="button" aria-label="关闭提示" onClick={() => dismiss(t.id)} className="-mr-1 ml-1 rounded p-0.5 text-ink-3 hover:bg-hover hover:text-ink">
              <X className="size-3" />
            </button>
          </div>
        );
      })}
    </div>
  );
}

export function ConfirmHost() {
  const request = useUi((s) => s.confirmRequest);
  const answer = useUi((s) => s.answerConfirm);
  if (!request) return null;
  return (
    <Modal title={request.title} width={420} onClose={() => answer(false)} action={{ label: request.confirmLabel, danger: request.danger, autoFocus: true, onClick: () => answer(true) }}>
      <p className="text-[13px] leading-relaxed text-ink-2">{request.body}</p>
    </Modal>
  );
}

// ---- 邮件标签 ----

export const CATEGORY_STYLE: Record<Category, { dot: string; text: string; soft: string }> = {
  求职实习: { dot: "bg-cat-job", text: "text-cat-job", soft: "bg-cat-job-soft" },
  学业科研: { dot: "bg-cat-academic", text: "text-cat-academic", soft: "bg-cat-academic-soft" },
  账单发票: { dot: "bg-cat-billing", text: "text-cat-billing", soft: "bg-cat-billing-soft" },
  重要通知: { dot: "bg-cat-important", text: "text-cat-important", soft: "bg-cat-important-soft" },
  低优降噪: { dot: "bg-cat-low", text: "text-cat-low", soft: "bg-cat-low-soft" },
};

export const CategoryDot = ({ category, className }: { category: Category; className?: string }) => <span className={cx("inline-block size-2 shrink-0 rounded-full", CATEGORY_STYLE[category].dot, className)} aria-hidden />;

export function CategoryTag({ category }: { category: Category }) {
  const style = CATEGORY_STYLE[category];
  return (
    <Badge tone={null} className={cx(style.soft, style.text)}>
      <span className={cx("size-1.5 rounded-full", style.dot)} aria-hidden />
      {category}
    </Badge>
  );
}

export const URGENCY_TEXT: Record<Urgency, string> = { high: "紧急", medium: "较急", low: "不急" };
const URGENCY_TONE: Record<Urgency, Tone> = { high: "danger", medium: "warn", low: "muted" };

export function UrgencyTag({ urgency, compact }: { urgency: Urgency; compact?: boolean }) {
  if (urgency === "low" && compact) return null;
  return (
    <Badge tone={URGENCY_TONE[urgency]} title={`紧急度：${URGENCY_TEXT[urgency]}`}>
      {urgency === "high" && <Flame className="size-3" aria-hidden />}
      {URGENCY_TEXT[urgency]}
    </Badge>
  );
}

/** DDL 倒计时标签：订阅共享时钟，只有显示的文字变化时才重渲染。 */
export function DdlTag({ ddl, withDate }: { ddl: string; withDate?: boolean }) {
  const [tone, text] = useClock((now) => {
    const c = countdown(ddl, now);
    return `${c.tone}|${c.text}`;
  }).split("|") as [keyof typeof COUNTDOWN_TONE, string];
  if (!text) return null;
  return (
    <Badge tone={COUNTDOWN_TONE[tone]} className="tabular" title={`DDL：${formatShort(ddl)}`}>
      <AlarmClock className="size-3" aria-hidden />
      {withDate ? `${formatShort(ddl)} · ${text}` : text}
    </Badge>
  );
}

export const NeedsReplyTag = ({ label = "待回复" }: { label?: string }) => (
  <Badge tone="info" title="需要回复">
    <Reply className="size-3" aria-hidden />
    {label}
  </Badge>
);
