// 极简 Markdown：标题、段落、（可嵌套）列表、GFM 表格、引用、分隔线、围栏代码，
// 以及 **粗体**、`行内代码`、[文字](链接)、裸链接。不渲染 HTML；链接只放行 http/https/mailto。
// 粗体 / 行内代码里若是“紧急、较急、12-07 14:00、明天、截止…”这类优先级或时间，会显示成徽章。

import { Fragment } from "react";
import type { CSSProperties, ReactNode } from "react";
import { cx } from "./cx";
import { isSafeExternalUrl, openExternal } from "./external";

export function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  if (!isSafeExternalUrl(href)) return <>{children}</>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(event) => {
        event.preventDefault();
        openExternal(href);
      }}
      className="text-info underline decoration-info/30 underline-offset-2 hover:decoration-info"
    >
      {children}
    </a>
  );
}

const URL_RE = /https?:\/\/[^\s<>"'）)】」]+/g;

/** 把文本中的裸链接变成可点击链接，其余原样输出。 */
export function Linkified({ text }: { text: string }) {
  const nodes: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(URL_RE)) {
    const start = match.index ?? 0;
    if (start > last) nodes.push(text.slice(last, start));
    const url = match[0].replace(/[.,;:!?]+$/, "");
    nodes.push(
      <ExtLink key={start} href={url}>
        {url}
      </ExtLink>,
    );
    last = start + url.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return (
    <>
      {nodes.map((node, i) => (
        <Fragment key={i}>{node}</Fragment>
      ))}
    </>
  );
}

// ---- 徽章：优先级 / 时间 ----

export type BadgeTone = "danger" | "warn" | "neutral" | "info";

const PRIORITY_RE = /^(紧急|较急|不急|高优先级?|中优先级?|低优先级?|高|中|低|P[0-3])$/i;
const TIME_RE = /(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}日|\d{1,2}\/\d{1,2}|\d{1,2}-\d{1,2}\s*\d{1,2}[:：]\d{2}|\d{1,2}[:：]\d{2}|今天|明天|后天|今晚|本周[一二三四五六日天]?|下周[一二三四五六日天]?|周[一二三四五六日天]|截止|还剩|逾期|已过期)/;

/** 判断一段强调文字是不是优先级或时间；不是则返回 null，按普通粗体 / 代码显示。 */
export function badgeToneOf(text: string): BadgeTone | null {
  const value = text.trim();
  if (!value || value.length > 26) return null;
  if (PRIORITY_RE.test(value)) {
    if (/紧急|^高|^P[01]$/i.test(value)) return "danger";
    if (/较急|^中|^P2$/i.test(value)) return "warn";
    return "neutral";
  }
  if (/逾期|已过期/.test(value)) return "danger";
  return TIME_RE.test(value) ? "info" : null;
}

const BADGE_STYLE: Record<BadgeTone, string> = {
  danger: "bg-danger-soft text-danger",
  warn: "bg-warn-soft text-warn",
  neutral: "bg-active text-ink-2",
  info: "bg-info-soft text-info",
};

function InlineBadge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return <span className={cx("mx-px inline-block whitespace-nowrap rounded px-1.5 py-px align-baseline text-[11.5px] font-medium leading-[18px]", BADGE_STYLE[tone])}>{children}</span>;
}

// ---- 行内 ----

const INLINE_RE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>"'）)】」]+)/g;

function renderInline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let index = 0;
  for (const match of text.matchAll(INLINE_RE)) {
    const start = match.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const token = match[0];
    const key = `${keyBase}-${index++}`;
    if (token.startsWith("**")) {
      const inner = token.slice(2, -2);
      const tone = badgeToneOf(inner);
      out.push(
        tone ? (
          <InlineBadge key={key} tone={tone}>
            {inner}
          </InlineBadge>
        ) : (
          <strong key={key} className="font-semibold text-ink">
            {inner}
          </strong>
        ),
      );
    } else if (token.startsWith("`")) {
      const inner = token.slice(1, -1);
      const tone = badgeToneOf(inner);
      out.push(
        tone ? (
          <InlineBadge key={key} tone={tone}>
            {inner}
          </InlineBadge>
        ) : (
          <code key={key} className="rounded bg-active px-1 py-px font-mono text-[12px]">
            {inner}
          </code>
        ),
      );
    } else if (token.startsWith("[")) {
      const close = token.indexOf("](");
      out.push(
        <ExtLink key={key} href={token.slice(close + 2, -1)}>
          {token.slice(1, close)}
        </ExtLink>,
      );
    } else {
      const url = token.replace(/[.,;:!?]+$/, "");
      out.push(
        <ExtLink key={key} href={url}>
          {url}
        </ExtLink>,
      );
      last = start + url.length;
      continue;
    }
    last = start + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// ---- 块级解析 ----

export type Align = "left" | "center" | "right" | null;

export interface ListNode {
  text: string;
  ordered: boolean;
  children: ListNode[];
}

export type Piece =
  | { type: "p"; lines: string[] }
  | { type: "heading"; level: number; text: string }
  | { type: "list"; ordered: boolean; items: ListNode[] }
  | { type: "table"; header: string[]; align: Align[]; rows: string[][] }
  | { type: "quote"; lines: string[] }
  | { type: "hr" }
  | { type: "code"; text: string };

const LIST_ITEM = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const HR = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const TABLE_DELIMITER = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{1,}:?\s*\|?\s*$/;

/** 按 | 切分一行表格：忽略 \| 转义与反引号里的 |，去掉首尾的竖线。 */
export function splitRow(line: string): string[] {
  const cells: string[] = [];
  let cell = "";
  let inCode = false;
  const text = line.trim();
  for (let i = 0; i < text.length; i++) {
    const ch = text[i] ?? "";
    if (ch === "\\" && text[i + 1] === "|") {
      cell += "|";
      i++;
    } else if (ch === "`") {
      inCode = !inCode;
      cell += ch;
    } else if (ch === "|" && !inCode) {
      cells.push(cell.trim());
      cell = "";
    } else {
      cell += ch;
    }
  }
  cells.push(cell.trim());
  if (text.startsWith("|")) cells.shift();
  if (text.endsWith("|") && !text.endsWith("\\|") && cells.length > 0 && cells[cells.length - 1] === "") cells.pop();
  return cells;
}

function isTableStart(lines: string[], i: number): boolean {
  const head = lines[i] ?? "";
  const delimiter = lines[i + 1] ?? "";
  return head.includes("|") && delimiter.includes("|") && delimiter.includes("-") && TABLE_DELIMITER.test(delimiter);
}

function alignOf(cell: string): Align {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  return left && right ? "center" : right ? "right" : left ? "left" : null;
}

function buildList(entries: Array<{ depth: number; ordered: boolean; text: string }>): ListNode[] {
  const root: ListNode[] = [];
  const stack: Array<{ depth: number; children: ListNode[] }> = [{ depth: -1, children: root }];
  for (const entry of entries) {
    while (stack.length > 1 && (stack[stack.length - 1]?.depth ?? 0) >= entry.depth) stack.pop();
    const node: ListNode = { text: entry.text, ordered: entry.ordered, children: [] };
    stack[stack.length - 1]?.children.push(node);
    stack.push({ depth: entry.depth, children: node.children });
  }
  return root;
}

const startsNewBlock = (lines: string[], i: number): boolean => {
  const line = lines[i] ?? "";
  return (
    line.trimStart().startsWith("```") ||
    LIST_ITEM.test(line) ||
    HEADING.test(line) ||
    HR.test(line) ||
    line.trimStart().startsWith(">") ||
    isTableStart(lines, i)
  );
};

export function parseMarkdown(source: string): Piece[] {
  const pieces: Piece[] = [];
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (line.trimStart().startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !(lines[i] ?? "").trimStart().startsWith("```")) body.push(lines[i++] ?? "");
      i++; // 收尾围栏（流式输出时可能还没到）
      pieces.push({ type: "code", text: body.join("\n") });
      continue;
    }
    if (!line.trim()) {
      i++;
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      pieces.push({ type: "heading", level: (heading[1] ?? "#").length, text: heading[2] ?? "" });
      i++;
      continue;
    }
    if (HR.test(line) && !LIST_ITEM.test(line)) {
      pieces.push({ type: "hr" });
      i++;
      continue;
    }
    if (isTableStart(lines, i)) {
      const header = splitRow(line);
      const align = splitRow(lines[i + 1] ?? "").map(alignOf);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && (lines[i] ?? "").trim() && (lines[i] ?? "").includes("|")) {
        const cells = splitRow(lines[i] ?? "");
        rows.push(header.map((_, column) => cells[column] ?? ""));
        i++;
      }
      pieces.push({ type: "table", header, align: header.map((_, column) => align[column] ?? null), rows });
      continue;
    }
    if (line.trimStart().startsWith(">")) {
      const quote: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trimStart().startsWith(">")) quote.push((lines[i++] ?? "").replace(/^\s*>\s?/, ""));
      pieces.push({ type: "quote", lines: quote });
      continue;
    }
    const first = LIST_ITEM.exec(line);
    if (first) {
      const ordered = !/[-*•]/.test(first[2] ?? "");
      const entries: Array<{ depth: number; ordered: boolean; text: string }> = [];
      while (i < lines.length) {
        const m = LIST_ITEM.exec(lines[i] ?? "");
        if (!m) break;
        const depth = Math.min(3, Math.floor((m[1] ?? "").replace(/\t/g, "  ").length / 2));
        const itemOrdered = !/[-*•]/.test(m[2] ?? "");
        if (depth === 0 && itemOrdered !== ordered) break; // 顶层换了列表类型：另起一个列表
        entries.push({ depth, ordered: itemOrdered, text: m[3] ?? "" });
        i++;
      }
      pieces.push({ type: "list", ordered, items: buildList(entries) });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && (lines[i] ?? "").trim() && !(para.length > 0 && startsNewBlock(lines, i))) {
      para.push(lines[i++] ?? "");
    }
    pieces.push({ type: "p", lines: para });
  }
  return pieces;
}

// ---- 渲染 ----

function ListView({ nodes, ordered, keyBase, nested }: { nodes: ListNode[]; ordered: boolean; keyBase: string; nested?: boolean }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag className={cx("space-y-1.5 pl-5", ordered ? "list-decimal" : nested ? "list-[circle]" : "list-disc", nested && "mt-1.5")}>
      {nodes.map((node, index) => (
        <li key={index} className="pl-0.5 marker:text-ink-3">
          {renderInline(node.text, `${keyBase}-${index}`)}
          {node.children.length > 0 && <ListView nodes={node.children} ordered={node.children[0]?.ordered ?? false} keyBase={`${keyBase}-${index}`} nested />}
        </li>
      ))}
    </Tag>
  );
}

function TableView({ piece, keyBase }: { piece: Extract<Piece, { type: "table" }>; keyBase: string }) {
  const cellStyle = (column: number): CSSProperties => ({ textAlign: piece.align[column] ?? "left" });
  return (
    <div className="max-w-full overflow-x-auto rounded-lg border border-line bg-surface">
      <table className="w-full border-collapse text-left text-[12px] leading-snug">
        <thead className="bg-canvas">
          <tr>
            {piece.header.map((cell, column) => (
              <th key={column} style={cellStyle(column)} className="whitespace-nowrap border-b border-line px-2.5 py-1.5 font-medium text-ink-2">
                {renderInline(cell, `${keyBase}-h${column}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {piece.rows.map((row, r) => (
            <tr key={r} className="border-t border-line first:border-t-0">
              {row.map((cell, column) => (
                <td key={column} style={cellStyle(column)} className="min-w-[4.5rem] break-words px-2.5 py-1.5 align-top text-ink">
                  {renderInline(cell, `${keyBase}-${r}-${column}`)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Markdown({ text }: { text: string }) {
  const pieces = parseMarkdown(text);
  return (
    <div className="space-y-3 break-words text-[13px] leading-[1.7] text-ink">
      {pieces.map((piece, index) => {
        const key = `b${index}`;
        switch (piece.type) {
          case "code":
            return (
              <pre key={key} className="overflow-x-auto rounded-md border border-line bg-panel p-2.5 font-mono text-[12px] leading-snug">
                {piece.text}
              </pre>
            );
          case "heading":
            return (
              <h4 key={key} className={cx("pt-1 font-semibold tracking-tight text-ink first:pt-0", piece.level <= 2 ? "text-[14px]" : "text-[13px]", piece.level >= 3 && "text-ink-2")}>
                {renderInline(piece.text, key)}
              </h4>
            );
          case "list":
            return <ListView key={key} nodes={piece.items} ordered={piece.ordered} keyBase={key} />;
          case "table":
            return <TableView key={key} piece={piece} keyBase={key} />;
          case "quote":
            return (
              <blockquote key={key} className="whitespace-pre-wrap border-l-2 border-line-strong pl-3 text-ink-2">
                {renderInline(piece.lines.join("\n"), key)}
              </blockquote>
            );
          case "hr":
            return <hr key={key} className="border-0 border-t border-line" />;
          default:
            return (
              <p key={key} className="whitespace-pre-wrap">
                {renderInline(piece.lines.join("\n"), key)}
              </p>
            );
        }
      })}
    </div>
  );
}

/**
 * 审批卡片里的「原因」是模型调用工具前说的那段话，可能夹着标题 / 表格 / 列表：
 * 取最后一段普通文字、去掉 Markdown 记号并截断，卡片里只放一句话。
 */
export function plainReason(text: string, limit = 120): string {
  const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  const prose = paragraphs.filter((p) => !/^(\||#|>|[-*+]\s|\d+[.)]\s|```)/.test(p));
  const source = (prose[prose.length - 1] ?? paragraphs[paragraphs.length - 1] ?? "").replace(/\s*\n\s*/g, " ");
  const plain = source
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*_`#>|]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return plain.length > limit ? `${plain.slice(0, limit - 1)}…` : plain;
}
