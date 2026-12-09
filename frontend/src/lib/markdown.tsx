// 极简 Markdown：标题、段落、（可嵌套）列表、GFM 表格、引用、分隔线、围栏代码，
// 以及 **粗体**、`行内代码`、[文字](链接)、裸链接。不渲染 HTML；链接只放行 http/https/mailto。
// 粗体 / 行内代码里若是“紧急、较急、12-07 14:00、明天、截止…”这类优先级或时间，会显示成徽章。
// 流式输出时按“空行处的块边界”增量解析：只重解析最后一段，前面的块对象复用，渲染也随之跳过。

import { memo, useRef } from "react";
import type { ReactNode } from "react";
import { TONE, cx, isSafeExternalUrl, openExternal } from "./format";

export function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  if (!isSafeExternalUrl(href)) return <>{children}</>;
  const open = (event: { preventDefault: () => void }) => (event.preventDefault(), openExternal(href));
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" onClick={open} className="text-info underline decoration-info/30 underline-offset-2 hover:decoration-info">
      {children}
    </a>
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
  if (PRIORITY_RE.test(value)) return /紧急|^高|^P[01]$/i.test(value) ? "danger" : /较急|^中|^P2$/i.test(value) ? "warn" : "neutral";
  if (/逾期|已过期/.test(value)) return "danger";
  return TIME_RE.test(value) ? "info" : null;
}

// ---- 行内记号 ----

export interface InlineToken {
  kind: "bold" | "code" | "link" | "url";
  start: number;
  end: number;
  /** 粗体 / 代码 / 链接文字；裸链接为整段 URL */
  text: string;
  href?: string;
}

const WS = /\s/;
const URL_STOP = /[\s<>"'）)】」]/;

/**
 * 线性扫描行内记号，与正则 /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>"'）)】」]+)/g
 * 的匹配结果逐个相同，但连续的「[」不会退化成平方复杂度。urlsOnly 时只认裸链接（邮件正文）。
 */
export function inlineTokens(text: string, urlsOnly = false): InlineToken[] {
  const out: InlineToken[] = [];
  const scan = (from: number, stop: (ch: string) => boolean) => {
    while (from < text.length && !stop(text[from]!)) from++;
    return from;
  };
  let bracket = { close: -1, end: -1 }; // 上一个「[」扫到的「]」：在它之前出现的「[」结果完全相同，直接复用
  for (let i = 0; i < text.length; ) {
    const ch = text[i];
    let token: InlineToken | null = null;
    if (urlsOnly && ch !== "h") {
      i++;
      continue;
    }
    if (ch === "*" && text[i + 1] === "*") {
      const j = scan(i + 2, (c) => c === "*" || c === "\n");
      if (j > i + 2 && text[j] === "*" && text[j + 1] === "*") token = { kind: "bold", start: i, end: j + 2, text: text.slice(i + 2, j) };
    } else if (ch === "`") {
      const j = scan(i + 1, (c) => c === "`" || c === "\n");
      if (j > i + 1 && text[j] === "`") token = { kind: "code", start: i, end: j + 1, text: text.slice(i + 1, j) };
    } else if (ch === "[") {
      if (i > bracket.close) {
        const close = scan(i + 1, (c) => c === "]" || c === "\n");
        const scheme = text.startsWith("(https://", close + 1) ? 9 : text.startsWith("(http://", close + 1) ? 8 : 0;
        const from = close + 1 + scheme;
        const k = text[close] === "]" && scheme ? scan(from, (c) => c === ")" || WS.test(c)) : -1;
        bracket = { close, end: k > from && text[k] === ")" ? k + 1 : -1 };
      }
      if (bracket.end > 0 && bracket.close > i + 1) token = { kind: "link", start: i, end: bracket.end, text: text.slice(i + 1, bracket.close), href: text.slice(bracket.close + 2, bracket.end - 1) };
    } else if (text.startsWith("http://", i) || text.startsWith("https://", i)) {
      const from = i + (text.startsWith("https://", i) ? 8 : 7);
      const j = scan(from, (c) => URL_STOP.test(c));
      if (j > from) token = { kind: "url", start: i, end: j, text: text.slice(i, j) };
    }
    if (token) out.push(token);
    i = token ? token.end : i + 1;
  }
  return out;
}

function InlineBadge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return <span className={cx("mx-px inline-block whitespace-nowrap rounded px-1.5 py-px align-baseline text-[11.5px] font-medium leading-[18px]", TONE[tone])}>{children}</span>;
}

/** 渲染一段行内文本；裸链接去掉句尾标点（标点仍作为普通文字输出）。 */
function renderInline(text: string, urlsOnly = false): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const t of inlineTokens(text, urlsOnly)) {
    if (t.start > last) out.push(text.slice(last, t.start));
    last = t.end;
    const tone = t.kind === "bold" || t.kind === "code" ? badgeToneOf(t.text) : null;
    if (tone) out.push(<InlineBadge key={t.start} tone={tone}>{t.text}</InlineBadge>);
    else if (t.kind === "bold") out.push(<strong key={t.start} className="font-semibold text-ink">{t.text}</strong>);
    else if (t.kind === "code") out.push(<code key={t.start} className="rounded bg-active px-1 py-px font-mono text-[12px]">{t.text}</code>);
    else if (t.kind === "link") out.push(<ExtLink key={t.start} href={t.href!}>{t.text}</ExtLink>);
    else {
      const url = t.text.replace(/[.,;:!?]+$/, "");
      out.push(<ExtLink key={t.start} href={url}>{url}</ExtLink>);
      last = t.start + url.length;
    }
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** 把文本中的裸链接变成可点击链接，其余原样输出。 */
export const Linkified = ({ text }: { text: string }) => <>{renderInline(text, true)}</>;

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
const HR = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const isFence = (line: string) => line.trimStart().startsWith("```");
const isQuote = (line: string) => line.trimStart().startsWith(">");

/** ATX 标题（≤3 个前导空白、1–6 个 #、至少一个空白；去掉结尾的 # 序列）。手写扫描，避免正则在长空白行上回溯爆炸。 */
export function headingOf(line: string): { level: number; text: string } | null {
  const m = /^\s{0,3}(#{1,6})\s/.exec(line);
  if (!m) return null;
  let a = m[0].length;
  let b = line.length;
  while (a < b && WS.test(line[a]!)) a++;
  while (b > a && WS.test(line[b - 1]!)) b--;
  while (b > a && line[b - 1] === "#") b--;
  while (b > a && WS.test(line[b - 1]!)) b--;
  const text = line.slice(a, b);
  return /[\p{Zl}\p{Zp}]/u.test(text) ? null : { level: m[1]!.length, text };
}

/** GFM 表格分隔行：| --- | :-: | --: |（首尾竖线可省；只有一列时必须有首竖线）。 */
export function isDelimiterRow(line: string): boolean {
  if (!line.includes("|") || !line.includes("-")) return false;
  let s = line.trim();
  const lead = s.startsWith("|");
  if (lead) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  const cells = s.split("|");
  return (cells.length >= 2 || lead) && cells.every((cell) => /^:?-+:?$/.test(cell.trim()));
}

/** 按 | 切分一行表格：忽略 \| 转义与反引号里的 |，去掉首尾的竖线。 */
export function splitRow(line: string): string[] {
  const cells: string[] = [];
  let cell = "";
  let inCode = false;
  const text = line.trim();
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]!;
    if (ch === "\\" && text[i + 1] === "|") {
      cell += "|";
      i++;
    } else if (ch === "|" && !inCode) {
      cells.push(cell.trim());
      cell = "";
    } else {
      if (ch === "`") inCode = !inCode;
      cell += ch;
    }
  }
  cells.push(cell.trim());
  if (text.startsWith("|")) cells.shift();
  if (text.endsWith("|") && !text.endsWith("\\|") && cells[cells.length - 1] === "") cells.pop();
  return cells;
}

const isTableStart = (lines: string[], i: number) => (lines[i] ?? "").includes("|") && isDelimiterRow(lines[i + 1] ?? "");

function alignOf(cell: string): Align {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  return left && right ? "center" : right ? "right" : left ? "left" : null;
}

function buildList(entries: Array<{ depth: number; ordered: boolean; text: string }>): ListNode[] {
  const root: ListNode[] = [];
  const stack: Array<{ depth: number; children: ListNode[] }> = [{ depth: -1, children: root }];
  for (const { depth, ordered, text } of entries) {
    while (stack.length > 1 && stack[stack.length - 1]!.depth >= depth) stack.pop();
    const node: ListNode = { text, ordered, children: [] };
    stack[stack.length - 1]!.children.push(node);
    stack.push({ depth, children: node.children });
  }
  return root;
}

const startsNewBlock = (lines: string[], i: number) => {
  const line = lines[i] ?? "";
  return isFence(line) || LIST_ITEM.test(line) || headingOf(line) !== null || HR.test(line) || isQuote(line) || isTableStart(lines, i);
};

export interface MarkdownState {
  text: string;
  lineCount: number;
  pieces: Piece[];
  /** 解析器停在顶层空行时记下的 [行号, 已产出块数]：从这里接着解析，结果与从头解析完全一致 */
  syncs: Array<[number, number]>;
}

/**
 * 增量解析：新文本以旧文本开头（流式追加）时，从旧文本里最后一个“已写完的空行”接着解析，
 * 之前的块原样复用（同一对象）。任何空行都会结束除围栏代码以外的所有块，解析器在空行处只依赖后续行。
 */
export function parseMarkdownState(source: string, prev?: MarkdownState): MarkdownState {
  const text = source.replace(/\r\n?/g, "\n");
  if (prev?.text === text) return prev;
  const lines = text.split("\n");
  let i = 0;
  let pieces: Piece[] = [];
  let syncs: Array<[number, number]> = [];
  if (prev && text.startsWith(prev.text)) {
    const k = prev.syncs.findLastIndex(([line]) => line < prev.lineCount - 1); // 旧文本最后一行可能还没写完
    if (k >= 0) {
      [i] = prev.syncs[k]!;
      pieces = prev.pieces.slice(0, prev.syncs[k]![1]);
      syncs = prev.syncs.slice(0, k);
    }
  }
  while (i < lines.length) {
    const line = lines[i]!;
    if (isFence(line)) {
      const body: string[] = [];
      for (i++; i < lines.length && !isFence(lines[i]!); i++) body.push(lines[i]!);
      i++; // 收尾围栏（流式输出时可能还没到）
      pieces.push({ type: "code", text: body.join("\n") });
      continue;
    }
    if (!line.trim()) {
      syncs.push([i++, pieces.length]);
      continue;
    }
    const heading = headingOf(line);
    if (heading) {
      pieces.push({ type: "heading", ...heading });
      i++;
    } else if (HR.test(line) && !LIST_ITEM.test(line)) {
      pieces.push({ type: "hr" });
      i++;
    } else if (isTableStart(lines, i)) {
      const header = splitRow(line);
      const align = splitRow(lines[i + 1]!).map(alignOf);
      const rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i]!.trim() && lines[i]!.includes("|"); i++) {
        const cells = splitRow(lines[i]!);
        rows.push(header.map((_, column) => cells[column] ?? ""));
      }
      pieces.push({ type: "table", header, align: header.map((_, column) => align[column] ?? null), rows });
    } else if (isQuote(line)) {
      const quote: string[] = [];
      for (; i < lines.length && isQuote(lines[i]!); i++) quote.push(lines[i]!.replace(/^\s*>\s?/, ""));
      pieces.push({ type: "quote", lines: quote });
    } else if (LIST_ITEM.test(line)) {
      const ordered = !/[-*•]/.test(LIST_ITEM.exec(line)![2]!);
      const entries: Array<{ depth: number; ordered: boolean; text: string }> = [];
      for (let m: RegExpExecArray | null; i < lines.length && (m = LIST_ITEM.exec(lines[i]!)); i++) {
        const depth = Math.min(3, Math.floor(m[1]!.replace(/\t/g, "  ").length / 2));
        const itemOrdered = !/[-*•]/.test(m[2]!);
        if (depth === 0 && itemOrdered !== ordered) break; // 顶层换了列表类型：另起一个列表
        entries.push({ depth, ordered: itemOrdered, text: m[3]! });
      }
      pieces.push({ type: "list", ordered, items: buildList(entries) });
    } else {
      const para: string[] = [];
      while (i < lines.length && lines[i]!.trim() && !(para.length > 0 && startsNewBlock(lines, i))) para.push(lines[i++]!);
      pieces.push({ type: "p", lines: para });
    }
  }
  return { text, lineCount: lines.length, pieces, syncs };
}

export const parseMarkdown = (source: string): Piece[] => parseMarkdownState(source).pieces;

// ---- 渲染 ----

function ListView({ nodes, ordered, nested }: { nodes: ListNode[]; ordered: boolean; nested?: boolean }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag className={cx("space-y-1.5 pl-5", ordered ? "list-decimal" : nested ? "list-[circle]" : "list-disc", nested && "mt-1.5")}>
      {nodes.map((node, index) => (
        <li key={index} className="pl-0.5 marker:text-ink-3">
          {renderInline(node.text)}
          {node.children.length > 0 && <ListView nodes={node.children} ordered={node.children[0]!.ordered} nested />}
        </li>
      ))}
    </Tag>
  );
}

function TableView({ piece }: { piece: Extract<Piece, { type: "table" }> }) {
  const align = (column: number) => ({ textAlign: piece.align[column] ?? "left" }) as const;
  return (
    <div className="max-w-full overflow-x-auto rounded-lg border border-line bg-surface">
      <table className="w-full border-collapse text-left text-[12px] leading-snug">
        <thead className="bg-canvas">
          <tr>
            {piece.header.map((cell, c) => (
              <th key={c} style={align(c)} className="whitespace-nowrap border-b border-line px-2.5 py-1.5 font-medium text-ink-2">{renderInline(cell)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {piece.rows.map((row, r) => (
            <tr key={r} className="border-t border-line first:border-t-0">
              {row.map((cell, c) => (
                <td key={c} style={align(c)} className="min-w-[4.5rem] break-words px-2.5 py-1.5 align-top text-ink">{renderInline(cell)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 单个块：解析结果复用同一对象时直接跳过重渲染。 */
const Block = memo(function Block({ piece }: { piece: Piece }) {
  switch (piece.type) {
    case "code":
      return <pre className="overflow-x-auto rounded-md border border-line bg-panel p-2.5 font-mono text-[12px] leading-snug">{piece.text}</pre>;
    case "heading":
      return <h4 className={cx("pt-1 font-semibold tracking-tight text-ink first:pt-0", piece.level <= 2 ? "text-[14px]" : "text-[13px]", piece.level >= 3 && "text-ink-2")}>{renderInline(piece.text)}</h4>;
    case "list":
      return <ListView nodes={piece.items} ordered={piece.ordered} />;
    case "table":
      return <TableView piece={piece} />;
    case "quote":
      return <blockquote className="whitespace-pre-wrap border-l-2 border-line-strong pl-3 text-ink-2">{renderInline(piece.lines.join("\n"))}</blockquote>;
    case "hr":
      return <hr className="border-0 border-t border-line" />;
    default:
      return <p className="whitespace-pre-wrap">{renderInline(piece.lines.join("\n"))}</p>;
  }
});

export const Markdown = memo(function Markdown({ text }: { text: string }) {
  const cache = useRef<MarkdownState | undefined>(undefined);
  const state = (cache.current = parseMarkdownState(text, cache.current));
  return (
    <div className="space-y-3 break-words text-[13px] leading-[1.7] text-ink">
      {state.pieces.map((piece, index) => (
        <Block key={index} piece={piece} />
      ))}
    </div>
  );
});

/**
 * 审批卡片里的「原因」是模型调用工具前说的那段话，可能夹着标题 / 表格 / 列表：
 * 取最后一段普通文字、去掉 Markdown 记号并按字符（不拆代理对）截断，卡片里只放一句话。
 */
export function plainReason(text: string, limit = 120): string {
  const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  const prose = paragraphs.filter((p) => !/^(\||#|>|[-*+]\s|\d+[.)]\s|```)/.test(p));
  const source = (prose[prose.length - 1] ?? paragraphs[paragraphs.length - 1] ?? "").replace(/\s*\n\s*/g, " ");
  const chars = Array.from(source.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/[*_`#>|]/g, "").replace(/\s+/g, " ").trim());
  return chars.length > limit ? `${chars.slice(0, limit - 1).join("")}…` : chars.join("");
}
