import { useEffect, useId, useRef } from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { AlertTriangle, Check, Info, Loader2, X } from "lucide-react";
import { cx } from "../lib/cx";
import { useUi } from "../store/ui";

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cx("ma-spin size-3.5 shrink-0", className)} aria-hidden />;
}

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "soft";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md";
  busy?: boolean;
  icon?: ReactNode;
}

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-accent text-white hover:bg-accent-hover disabled:bg-ink-3",
  secondary: "border border-line-strong bg-surface text-ink hover:bg-hover disabled:text-ink-3 disabled:hover:bg-surface",
  soft: "bg-active text-ink hover:bg-line disabled:text-ink-3",
  ghost: "text-ink-2 hover:bg-hover hover:text-ink disabled:text-ink-3 disabled:hover:bg-transparent",
  danger: "border border-line-strong bg-surface text-danger hover:bg-danger-soft disabled:text-ink-3 disabled:hover:bg-surface",
};

export function Button({ variant = "secondary", size = "md", busy, icon, className, children, disabled, type = "button", ...rest }: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || busy}
      className={cx(
        "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-medium transition-colors",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-[13px]",
        VARIANTS[variant],
        className,
      )}
      {...rest}
    >
      {busy ? <Spinner /> : icon}
      {children}
    </button>
  );
}

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  size?: "sm" | "md";
}

export function IconButton({ label, size = "md", className, children, type = "button", ...rest }: IconButtonProps) {
  return (
    <button
      type={type}
      title={label}
      aria-label={label}
      className={cx(
        "inline-flex shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-hover hover:text-ink disabled:text-ink-3 disabled:hover:bg-transparent",
        size === "sm" ? "size-6" : "size-7",
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

type Tone = "neutral" | "danger" | "warn" | "ok" | "info";

const TONES: Record<Tone, string> = {
  neutral: "bg-active text-ink-2",
  danger: "bg-danger-soft text-danger",
  warn: "bg-warn-soft text-warn",
  ok: "bg-ok-soft text-ok",
  info: "bg-info-soft text-info",
};

export function Badge({ tone = "neutral", className, children, title }: { tone?: Tone; className?: string; children: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-px text-[11px] font-medium leading-[18px]", TONES[tone], className)}
    >
      {children}
    </span>
  );
}

export function Switch({ checked, onChange, disabled, label }: { checked: boolean; onChange: (value: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cx(
        "relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full transition-colors disabled:opacity-50",
        checked ? "bg-accent" : "bg-line-strong",
      )}
    >
      <span className={cx("inline-block size-3.5 rounded-full bg-white transition-transform", checked ? "translate-x-[16px]" : "translate-x-[2px]")} />
    </button>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  className,
}: {
  value: T;
  options: Array<{ value: T; label: ReactNode; title?: string }>;
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div className={cx("inline-flex rounded-md bg-active p-0.5", className)} role="tablist">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={option.value === value}
          title={option.title}
          onClick={() => onChange(option.value)}
          className={cx(
            "rounded px-2.5 py-0.5 text-xs font-medium transition-colors",
            option.value === value ? "bg-surface text-ink shadow-[0_0_0_1px_var(--color-line)]" : "text-ink-2 hover:text-ink",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

const modalStack: object[] = [];

export function Modal({
  title,
  subtitle,
  onClose,
  width = 640,
  children,
  footer,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  width?: number;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const token = {};
    modalStack.push(token);
    const onKey = (event: KeyboardEvent) => {
      // 只有最上层的弹窗响应 Esc（确认框叠在配置弹窗之上时）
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
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={{ width }}
        className="ma-fade-in flex max-h-full max-w-full flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-[0_12px_40px_rgba(0,0,0,0.14)] outline-none"
      >
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
          <div className="min-w-0">
            <h2 id={titleId} className="text-[14px] font-semibold text-ink">
              {title}
            </h2>
            {subtitle && <p className="mt-0.5 text-xs text-ink-3">{subtitle}</p>}
          </div>
          <IconButton label="关闭" onClick={onClose} className="-mr-1.5 -mt-0.5">
            <X className="size-4" />
          </IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex items-center justify-end gap-2 border-t border-line bg-panel px-5 py-3">{footer}</div>}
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
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre
      style={{ maxHeight }}
      className={cx("overflow-auto whitespace-pre-wrap break-all rounded-md border border-line bg-panel px-2.5 py-2 font-mono text-[12px] leading-[1.55] text-ink-2", className)}
    >
      {text}
    </pre>
  );
}

export function Notice({ tone = "info", children, className }: { tone?: "info" | "warn" | "danger" | "ok"; children: ReactNode; className?: string }) {
  const style = {
    info: "border-line bg-panel text-ink-2",
    warn: "border-warn/20 bg-warn-soft text-warn",
    danger: "border-danger/20 bg-danger-soft text-danger",
    ok: "border-ok/20 bg-ok-soft text-ok",
  }[tone];
  const Icon = tone === "ok" ? Check : tone === "info" ? Info : AlertTriangle;
  return (
    <div className={cx("flex items-start gap-2 rounded-md border px-2.5 py-2 text-xs leading-relaxed", style, className)}>
      <Icon className="mt-0.5 size-3.5 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export function ToastHost() {
  const toasts = useUi((s) => s.toasts);
  const dismiss = useUi((s) => s.dismissToast);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-5 z-[60] flex flex-col items-center gap-2" aria-live="polite">
      {toasts.map((t) => (
        <div
          key={t.id}
          role={t.kind === "err" ? "alert" : "status"}
          className={cx(
            "ma-fade-in pointer-events-auto flex max-w-[560px] items-start gap-2 rounded-lg border px-3 py-2 text-[13px] shadow-[0_6px_20px_rgba(0,0,0,0.10)]",
            t.kind === "err" ? "border-danger/25 bg-surface text-ink" : "border-line bg-surface text-ink",
          )}
        >
          {t.kind === "err" ? (
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-danger" />
          ) : t.kind === "ok" ? (
            <Check className="mt-0.5 size-3.5 shrink-0 text-ok" />
          ) : (
            <Info className="mt-0.5 size-3.5 shrink-0 text-info" />
          )}
          <span className="min-w-0 break-words leading-snug">{t.text}</span>
          <button type="button" aria-label="关闭提示" onClick={() => dismiss(t.id)} className="-mr-1 ml-1 rounded p-0.5 text-ink-3 hover:bg-hover hover:text-ink">
            <X className="size-3" />
          </button>
        </div>
      ))}
    </div>
  );
}

export function ConfirmHost() {
  const request = useUi((s) => s.confirmRequest);
  const answer = useUi((s) => s.answerConfirm);
  if (!request) return null;
  return (
    <Modal
      title={request.title}
      width={420}
      onClose={() => answer(false)}
      footer={
        <>
          <Button onClick={() => answer(false)}>取消</Button>
          <Button variant={request.danger ? "danger" : "primary"} onClick={() => answer(true)} autoFocus>
            {request.confirmLabel}
          </Button>
        </>
      }
    >
      <p className="text-[13px] leading-relaxed text-ink-2">{request.body}</p>
    </Modal>
  );
}
