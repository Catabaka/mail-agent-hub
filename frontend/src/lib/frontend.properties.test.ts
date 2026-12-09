// 属性测试：把历史 bug / 防御性分支逐条写成 fast-check 性质。
// 每个 describe 对应报告里「bug → 性质」目录的一行；旧实现（正则版）作为参照模型内联在本文件里。

import fc from "fast-check";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SseParser, readEvents } from "../api/sse";
import type { AgentEvent, Approval } from "../api/types";
import { configIssues } from "../dialogs/McpDialog";
import { ApiError } from "../api/client";
import { accountRequest } from "../dialogs/AccountDialog";
import { appendBlock, buildBlocks, groupSteps } from "./chatBlocks";
import type { Block } from "./chatBlocks";
import { countdown, formatListTime, isSafeExternalUrl, startOfDay } from "./format";
import { DETAIL_MIN, LIMITS, fitWidths, maxWidthFor, resizeColumn, sanitizePrefs } from "./layout";
import type { ColumnKey } from "./layout";
import { Markdown, headingOf, inlineTokens, isDelimiterRow, parseMarkdown, parseMarkdownState, plainReason } from "./markdown";

const LS = String.fromCharCode(0x2028);
const RUNS = { numRuns: 300 };

// ---------- 参照模型：重构前的正则实现 ----------

class RegexSseParser {
  private buffer = "";
  push(chunk: string): string[] {
    this.buffer += chunk;
    const frames: string[] = [];
    for (let m = /\r?\n\r?\n/.exec(this.buffer); m; m = /\r?\n\r?\n/.exec(this.buffer)) {
      frames.push(this.buffer.slice(0, m.index));
      this.buffer = this.buffer.slice(m.index + m[0].length);
    }
    return frames;
  }
}

const OLD_INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>"'）)】」]+)/g;
const OLD_HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const OLD_DELIMITER = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{1,}:?\s*\|?\s*$/;
const kindOf = (m: string) => (m.startsWith("**") ? "bold" : m.startsWith("`") ? "code" : m.startsWith("[") ? "link" : "url");

function oldListTime(iso: string, now: number): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const d = new Date(t);
  const pad = (n: number) => String(n).padStart(2, "0");
  const diffDays = Math.round((startOfDay(now) - startOfDay(t)) / 86_400_000);
  if (diffDays === 0) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (diffDays === 1) return "昨天";
  if (d.getFullYear() === new Date(now).getFullYear()) return `${d.getMonth() + 1}月${d.getDate()}日`;
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
}

// ---------- 生成器 ----------

const textOf = (units: string[], maxLength = 40) => fc.array(fc.constantFrom(...units), { maxLength }).map((parts) => parts.join(""));

/** 一组切分点：把字符串切成任意多段。 */
function splitAt(text: string, cuts: number[]): string[] {
  const points = [...new Set(cuts.map((c) => c % (text.length + 1)))].sort((a, b) => a - b);
  const out: string[] = [];
  let last = 0;
  for (const p of points) (out.push(text.slice(last, p)), (last = p));
  out.push(text.slice(last));
  return out;
}

const delta = fc.string({ maxLength: 12, unit: fc.constantFrom("a", "中", "😀", "\n", '"', "\\", " ", ":", "\r") });
const callId = fc.constantFrom("c1", "c2", "c3");
const approvalOf = (id: string): Approval => ({ id: `ap_${id}`, status: "pending", origin: "agent", server: "mail_actions", tool: "send_reply", arguments: { id } }) as unknown as Approval;

const agentEvent: fc.Arbitrary<AgentEvent> = fc.oneof(
  delta.map((d) => ({ type: "text", delta: d }) as AgentEvent),
  delta.map((d) => ({ type: "thinking", delta: d }) as AgentEvent),
  fc.tuple(callId, fc.boolean()).map(([id, approval]) => ({ type: "tool_call", call_id: id, server: "s", tool: `t_${id}`, arguments: {}, requires_approval: approval }) as unknown as AgentEvent),
  fc.tuple(callId, fc.boolean()).map(([id, ok]) => ({ type: "tool_result", call_id: id, ok, result: null, error: ok ? null : "x" }) as unknown as AgentEvent),
  callId.map((id) => ({ type: "approval_required", call_id: id, approval: approvalOf(id) }) as unknown as AgentEvent),
  fc.constant({ type: "error", error: { code: "INTERNAL_ERROR", message: "boom", details: null } } as unknown as AgentEvent),
  fc.constant({ type: "done", message_id: "m", finish_reason: "stop" } as unknown as AgentEvent),
  fc.constant({ type: "session", session_id: "s", message_id: "m" } as unknown as AgentEvent),
);

const wireOf = (events: AgentEvent[], crlf: boolean, pings: boolean) => {
  const nl = crlf ? "\r\n" : "\n";
  return events.map((e) => `${pings ? `: ping${nl}${nl}` : ""}event: ${e.type}${nl}data: ${JSON.stringify(e)}${nl}${nl}`).join("");
};

// ---------- SSE ----------

describe("SSE 解析（bug：大帧被切成上千片时平方复杂度）", () => {
  it("任意切分都与整块解析得到相同事件，且与旧正则实现切出的帧一致", () => {
    fc.assert(
      fc.property(fc.array(agentEvent, { maxLength: 12 }), fc.boolean(), fc.boolean(), fc.array(fc.nat(), { maxLength: 16 }), (events, crlf, pings, cuts) => {
        const wire = wireOf(events, crlf, pings);
        const parser = new SseParser();
        const reference = new RegexSseParser();
        const got: AgentEvent[] = [];
        const frames: string[] = [];
        for (const piece of splitAt(wire, cuts)) (got.push(...parser.push(piece)), frames.push(...reference.push(piece)));
        got.push(...parser.flush());
        expect(got).toEqual(events);
        expect(frames.length).toBe(events.length * (pings ? 2 : 1));
      }),
      RUNS,
    );
  });

  it("字节流在 UTF-8 多字节字符中间被切开时无损（readEvents）", async () => {
    await fc.assert(
      fc.asyncProperty(fc.array(agentEvent, { maxLength: 8 }), fc.array(fc.nat(), { maxLength: 12 }), async (events, cuts) => {
        const bytes = new TextEncoder().encode(wireOf(events, false, false));
        const points = [...new Set(cuts.map((c) => c % (bytes.length + 1)))].sort((a, b) => a - b);
        const chunks = [...points, bytes.length].map((p, i, all) => bytes.slice(i === 0 ? 0 : all[i - 1], p));
        const body = new ReadableStream<Uint8Array>({ start: (c) => (chunks.forEach((x) => c.enqueue(x)), c.close()) });
        const got: AgentEvent[] = [];
        await readEvents(body, (e) => got.push(e));
        expect(got).toEqual(events);
      }),
      { numRuns: 100 },
    );
  });

  it("1MB 单帧切成 1KB 小块仍是线性时间", () => {
    const big = { type: "text", delta: "x".repeat(1 << 20) } as AgentEvent;
    const wire = wireOf([big], false, false);
    const parser = new SseParser();
    const start = performance.now();
    const got: AgentEvent[] = [];
    for (let i = 0; i < wire.length; i += 1024) got.push(...parser.push(wire.slice(i, i + 1024)));
    expect(got).toEqual([big]);
    expect(performance.now() - start).toBeLessThan(150);
  });
});

// ---------- 对话块 ----------

describe("chatBlocks（bug：每个事件复制整个事件数组再全量重建）", () => {
  it("增量 appendBlock 折叠 ≡ buildBlocks，且从不修改传入的块", () => {
    fc.assert(
      fc.property(fc.array(agentEvent, { maxLength: 40 }), (events) => {
        let acc: Block[] = [];
        for (const event of events) {
          const snapshot = structuredClone(acc);
          const next = appendBlock(acc, event);
          expect(acc).toEqual(snapshot);
          acc = next;
        }
        expect(acc).toEqual(buildBlocks(events));
      }),
      RUNS,
    );
  });

  it("文字无损：所有 text 块拼起来就是所有 text 增量", () => {
    fc.assert(
      fc.property(fc.array(agentEvent, { maxLength: 40 }), (events) => {
        const deltas = events.flatMap((e) => (e.type === "text" ? [e.delta] : [])).join("");
        const texts = buildBlocks(events).flatMap((b) => (b.kind === "text" ? [b.text] : [])).join("");
        expect(texts).toBe(deltas);
      }),
      RUNS,
    );
  });

  it("分组：展开后等于原块序列；审批卡片永远不进折叠组", () => {
    fc.assert(
      fc.property(fc.array(agentEvent, { maxLength: 40 }), (events) => {
        const blocks = buildBlocks(events);
        const groups = groupSteps(blocks);
        expect(groups.flatMap((g): Block[] => (g.kind === "steps" ? g.items : [g]))).toEqual(blocks);
        for (const g of groups) if (g.kind === "steps") for (const item of g.items) expect(item.kind === "tool" && item.approval).toBeFalsy();
        for (let i = 1; i < groups.length; i++) expect(groups[i]!.kind === "steps" && groups[i - 1]!.kind === "steps").toBe(false);
      }),
      RUNS,
    );
  });
});

// ---------- Markdown ----------

const MD_UNITS = ["# ", "## ", "- ", "1. ", "> ", "```", "|", "---", " :", "**", "`", "[", "](", "https://a.b", "x", "中", " ", "\n", "\n\n", "   "];

describe("Markdown（bug：标题 / 表格分隔行 / 连续「[」的正则回溯爆炸）", () => {
  it("行内记号与旧正则逐个相同", () => {
    const units = ["**", "`", "[", "]", "(", ")", "http://", "https://", "x", " ", "\n", "*", "中", "<", "）"];
    fc.assert(
      fc.property(textOf(units), (text) => {
        const old = [...text.matchAll(OLD_INLINE)].map((m) => ({ kind: kindOf(m[0]), start: m.index, end: m.index + m[0].length }));
        expect(inlineTokens(text).map(({ kind, start, end }) => ({ kind, start, end }))).toEqual(old);
      }),
      { numRuns: 1000 },
    );
  });

  it("标题识别与旧正则一致（含 U+2028 等非 \\n 行终止符）", () => {
    fc.assert(
      fc.property(textOf(["#", " ", "\t", "x", "中", LS, "  "], 14), (line) => {
        const m = OLD_HEADING.exec(line);
        expect(headingOf(line)).toEqual(m ? { level: m[1]!.length, text: m[2] } : null);
      }),
      { numRuns: 2000 },
    );
  });

  it("表格分隔行识别与旧正则一致", () => {
    fc.assert(
      fc.property(textOf(["|", "-", ":", " ", "x", "--"], 14), (line) => {
        const old = line.includes("|") && line.includes("-") && OLD_DELIMITER.test(line);
        expect(isDelimiterRow(line)).toBe(old);
      }),
      { numRuns: 2000 },
    );
  });

  it("流式增量解析 ≡ 从头解析（任意追加切分）", () => {
    fc.assert(
      fc.property(textOf(MD_UNITS, 60), fc.array(fc.nat(), { maxLength: 10 }), (doc, cuts) => {
        let state = undefined as ReturnType<typeof parseMarkdownState> | undefined;
        let prefix = "";
        for (const piece of splitAt(doc, cuts)) {
          prefix += piece;
          state = parseMarkdownState(prefix, state);
          expect(state.pieces).toEqual(parseMarkdown(prefix));
        }
      }),
      { numRuns: 500 },
    );
  });

  it("渲染结果里只有安全协议的链接，原文 HTML 一律被转义", () => {
    const units = [...MD_UNITS, "javascript:alert(1)", "<img src=x onerror=alert(1)>", "<script>", "data:text/html,", "](javascript:x)"];
    fc.assert(
      fc.property(textOf(units, 30), (doc) => {
        const html = renderToStaticMarkup(createElement(Markdown, { text: doc }));
        for (const [, href] of html.matchAll(/href="([^"]*)"/g)) expect(isSafeExternalUrl(href!.replace(/&amp;/g, "&"))).toBe(true);
        expect(html).not.toMatch(/<(script|img|iframe)\b/i);
      }),
      { numRuns: 300 },
    );
  });

  it("病态输入线性：2 千空白标题、2 万空白分隔行、2 万个「[」", () => {
    const start = performance.now();
    parseMarkdown(`# 标题${" ".repeat(2000)}x`);
    parseMarkdown(`a|b\n|-${" ".repeat(20000)}x`);
    inlineTokens("[".repeat(20000));
    expect(performance.now() - start).toBeLessThan(100);
  });

  it("plainReason 不拆代理对、长度不超过上限", () => {
    fc.assert(
      fc.property(fc.string({ maxLength: 200, unit: fc.constantFrom("a", "😀", "𠮷", " ", "\n", "*", "#") }), fc.integer({ min: 2, max: 80 }), (text, limit) => {
        const out = plainReason(text, limit);
        expect(Array.from(out).length).toBeLessThanOrEqual(limit);
        expect(out).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/);
      }),
      RUNS,
    );
  });
});

// ---------- 布局 ----------

const KEYS: ColumnKey[] = ["left", "list", "right"];
const rawPrefs = fc.record({
  widths: fc.record({ left: fc.oneof(fc.double(), fc.integer({ min: -100, max: 2000 })), list: fc.oneof(fc.double(), fc.string()), right: fc.integer({ min: 0, max: 2000 }) }),
  collapsed: fc.record({ left: fc.oneof(fc.boolean(), fc.string()), right: fc.boolean() }),
});

describe("布局（bug：坏偏好 / 窄窗口把详情区挤没）", () => {
  it("sanitizePrefs 幂等，且结果总在上下限内", () => {
    fc.assert(
      fc.property(fc.oneof(rawPrefs, fc.anything()), (raw) => {
        const once = sanitizePrefs(raw);
        expect(sanitizePrefs(once)).toEqual(once);
        for (const key of KEYS) expect(once.widths[key]).toBeGreaterThanOrEqual(LIMITS[key].min), expect(once.widths[key]).toBeLessThanOrEqual(LIMITS[key].max);
      }),
      RUNS,
    );
  });

  it("窗口够宽时详情区 ≥ DETAIL_MIN；拖拽宽度不越界", () => {
    fc.assert(
      fc.property(rawPrefs, fc.integer({ min: 300, max: 4000 }), fc.constantFrom(...KEYS), fc.integer({ min: -500, max: 3000 }), (raw, viewport, key, wanted) => {
        const prefs = sanitizePrefs(raw);
        const widths = fitWidths(prefs, viewport);
        const active = KEYS.filter((k) => k === "list" || !prefs.collapsed[k as "left" | "right"]);
        const mins = active.reduce((sum, k) => sum + LIMITS[k].min, 0);
        if (viewport >= mins + DETAIL_MIN) expect(viewport - active.reduce((sum, k) => sum + widths[k], 0)).toBeGreaterThanOrEqual(DETAIL_MIN);
        const width = resizeColumn(key, wanted, prefs, viewport);
        expect(width).toBeGreaterThanOrEqual(LIMITS[key].min);
        expect(width).toBeLessThanOrEqual(Math.max(LIMITS[key].min, maxWidthFor(key, prefs, viewport)));
      }),
      RUNS,
    );
  });
});

// ---------- 时间 / 倒计时 ----------

const instant = fc.integer({ min: Date.UTC(2000, 0, 1), max: Date.UTC(2040, 0, 1) });

describe("时间格式（bug：每行各自算日界；倒计时 NaN）", () => {
  it("formatListTime 与旧实现完全一致（同一个 now 复用缓存的日界）", () => {
    fc.assert(
      fc.property(instant, fc.array(fc.integer({ min: -400 * 86_400_000, max: 400 * 86_400_000 }), { maxLength: 8 }), (now, offsets) => {
        for (const offset of offsets) {
          const iso = new Date(now + offset).toISOString();
          expect(formatListTime(iso, now)).toBe(oldListTime(iso, now));
        }
      }),
      RUNS,
    );
  });

  it("倒计时紧迫度随剩余时间单调；非法日期不产生 NaN 文本", () => {
    const rank = { overdue: 0, urgent: 1, soon: 2, later: 3 };
    fc.assert(
      fc.property(instant, fc.integer({ min: -9e9, max: 9e9 }), fc.integer({ min: 0, max: 9e9 }), (now, a, extra) => {
        const near = countdown(new Date(now + a).toISOString(), now);
        const far = countdown(new Date(now + a + extra).toISOString(), now);
        expect(rank[far.tone]).toBeGreaterThanOrEqual(rank[near.tone]);
        expect(near.text).not.toContain("NaN");
      }),
      RUNS,
    );
    expect(countdown("not a date", 0)).toEqual({ text: "", tone: "later", ms: 0 });
  });
});

// ---------- 表单 / 错误详情 ----------

describe("表单校验与后端错误详情", () => {
  it("账号表单：端口只接受 1–65535 的整数，留空表示用默认", () => {
    const form = { email: "a@b.c", displayName: "", secret: "s", host: "imap.x", username: "", useSsl: true, verify: true };
    fc.assert(
      fc.property(fc.oneof(fc.integer({ min: -10, max: 70000 }).map(String), fc.string({ maxLength: 6 })), (port) => {
        const result = accountRequest("custom", { ...form, port });
        const n = Number(port);
        const valid = port.trim() === "" || (Number.isInteger(n) && n >= 1 && n <= 65535);
        expect(typeof result !== "string").toBe(valid);
        if (typeof result !== "string") expect(result.imap_port).toBe(port.trim() ? n : null);
      }),
      RUNS,
    );
  });

  it("configIssues 对任意 details 都不抛异常（bug：errors 里有 null 项时 TypeError）", () => {
    fc.assert(
      fc.property(fc.anything(), (errors) => {
        const issues = configIssues(new ApiError("MCP_CONFIG_INVALID", "bad", 422, { errors } as Record<string, unknown>));
        expect(Array.isArray(issues)).toBe(true);
      }),
      RUNS,
    );
    expect(configIssues(new ApiError("MCP_CONFIG_INVALID", "bad", 422, { errors: [null, { loc: ["servers", 0], msg: "x" }] }))).toEqual(["（根）：", "servers › 0：x"]);
  });
});
