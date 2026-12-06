// 极简 Markdown：段落、列表、围栏代码、**粗体**、`行内代码`、[文字](链接)、裸链接。
// 不渲染 HTML；链接只放行 http/https/mailto。

import { Fragment } from "react";
import type { ReactNode } from "react";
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
    if (token.startsWith("**")) out.push(<strong key={key} className="font-semibold">{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`"))
      out.push(
        <code key={key} className="rounded bg-active px-1 py-px font-mono text-[12px]">
          {token.slice(1, -1)}
        </code>,
      );
    else if (token.startsWith("[")) {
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

type Piece =
  | { type: "p"; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "code"; text: string };

function parse(source: string): Piece[] {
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
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      const ordered = !bullet;
      const items: string[] = [];
      while (i < lines.length) {
        const m = (ordered ? /^\s*\d+[.)]\s+(.*)$/ : /^\s*[-*•]\s+(.*)$/).exec(lines[i] ?? "");
        if (!m) break;
        items.push(m[1] ?? "");
        i++;
      }
      pieces.push({ type: "list", ordered, items });
      continue;
    }
    if (!line.trim()) {
      i++;
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && (lines[i] ?? "").trim() && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i] ?? "") && !(lines[i] ?? "").trimStart().startsWith("```")) {
      para.push(lines[i++] ?? "");
    }
    pieces.push({ type: "p", lines: para });
  }
  return pieces;
}

export function Markdown({ text }: { text: string }) {
  const pieces = parse(text);
  return (
    <div className="space-y-2 break-words text-[13px] leading-relaxed text-ink">
      {pieces.map((piece, index) => {
        const key = `b${index}`;
        if (piece.type === "code")
          return (
            <pre key={key} className="overflow-x-auto rounded-md border border-line bg-panel p-2.5 font-mono text-[12px] leading-snug">
              {piece.text}
            </pre>
          );
        if (piece.type === "list") {
          const Tag = piece.ordered ? "ol" : "ul";
          return (
            <Tag key={key} className={piece.ordered ? "list-decimal space-y-1 pl-5" : "list-disc space-y-1 pl-5"}>
              {piece.items.map((item, j) => (
                <li key={j}>{renderInline(item, `${key}-${j}`)}</li>
              ))}
            </Tag>
          );
        }
        return (
          <p key={key} className="whitespace-pre-wrap">
            {renderInline(piece.lines.join("\n"), key)}
          </p>
        );
      })}
    </div>
  );
}
