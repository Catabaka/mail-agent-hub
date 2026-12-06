import { useRef } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { KEYBOARD_STEP, LIMITS, maxWidthFor } from "../lib/layout";
import type { ColumnKey } from "../lib/layout";
import { cx } from "../lib/cx";
import { resizeTo, useColumns, useLayout } from "../store/layout";

/**
 * 两栏之间的分隔条：拖拽调宽，双击（或 Home 键）恢复默认，方向键微调。
 * `grow` 表示向右拖是让哪一侧变宽：left = 它左边那一栏（左栏、邮件列表），right = 它右边那一栏（Agent 栏）。
 */
export function Resizer({ column, grow, label }: { column: ColumnKey; grow: "left" | "right"; label: string }) {
  const columns = useColumns();
  const rawWidths = useLayout((s) => s.widths);
  const rawCollapsed = useLayout((s) => s.collapsed);
  const prefs = { widths: rawWidths, collapsed: rawCollapsed };
  const dragging = useLayout((s) => s.dragging);
  const setWidth = useLayout((s) => s.setWidth);
  const commit = useLayout((s) => s.commit);
  const reset = useLayout((s) => s.reset);
  const setDragging = useLayout((s) => s.setDragging);
  const drag = useRef<{ x: number; width: number; frame: number } | null>(null);
  const [sign, current] = [grow === "left" ? 1 : -1, columns.widths[column]];

  const end = (event: PointerEvent<HTMLDivElement>) => {
    const state = drag.current;
    if (!state) return;
    cancelAnimationFrame(state.frame);
    drag.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
    document.body.classList.remove("ma-resizing");
    setDragging(false);
    commit();
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={current}
      aria-valuemin={LIMITS[column].min}
      aria-valuemax={maxWidthFor(column, prefs, columns.viewport)}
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
      onKeyDown={(event: KeyboardEvent) => {
        if (event.key === "Home") {
          event.preventDefault();
          reset(column);
          return;
        }
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        const step = (event.shiftKey ? KEYBOARD_STEP * 4 : KEYBOARD_STEP) * (event.key === "ArrowRight" ? 1 : -1) * sign;
        setWidth(column, resizeTo(column, current + step));
        commit();
      }}
    >
      {/* 命中区比可见线宽，悬停 / 聚焦 / 拖拽时显示一条 2px 的强调线 */}
      <span
        aria-hidden
        className={cx(
          "absolute inset-y-0 -left-[3px] w-[7px] transition-colors",
          "after:absolute after:inset-y-0 after:left-[2px] after:w-[3px] after:rounded-full after:transition-colors",
          dragging ? "after:bg-accent/60" : "group-hover:after:bg-ink-3/40 group-focus-visible:after:bg-accent/60",
        )}
      />
    </div>
  );
}
