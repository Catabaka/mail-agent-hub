// 前端热路径基准：同一份脚本既能测当前 src，也能测任意 git 版本的 src，结果可直接对比。
//   node bench.mjs                    测当前 frontend/src
//   node bench.mjs --ref 0966493      从 git 取出该版本的 frontend/src 再测（基线）
//   node bench.mjs --json out.json    额外写出 JSON
//   node bench.mjs --loc [--ref X]    只统计代码行数（物理行 / SLOC，按目录分组）
// 纯函数用例直接调用 lib/ 与 api/ 的导出；React 用例在 happy-dom 里挂载真实组件，
// 用 mock 的 fetch 回放 SSE 流，测的是“每来一块数据就重渲染一次”的真实代价。

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const CACHE = join(HERE, "node_modules", ".cache", "bench");
const args = process.argv.slice(2);
const opt = (name) => (args.includes(name) ? (args[args.indexOf(name) + 1] ?? true) : null);
const ref = opt("--ref");

function srcRoot() {
  if (!ref) return join(HERE, "src");
  const dir = join(CACHE, `ref-${ref}`);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  const tar = execFileSync("git", ["archive", ref, "frontend/src"], { cwd: join(HERE, ".."), maxBuffer: 1 << 28 });
  execFileSync("tar", ["-x"], { input: tar, cwd: dir });
  return join(dir, "frontend", "src");
}

// ---------- 代码行数 ----------

function countLines(root) {
  const rows = new Map();
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.(tsx?|css)$/.test(name)) {
        const area = relative(root, dir).replace(/\\/g, "/") || "(root)";
        const prod = !name.includes(".test.");
        const text = readFileSync(path, "utf8").replace(/\r\n/g, "\n").replace(/\n$/, "");
        const lines = text.split("\n");
        // SLOC = 非空且不是 `//` 整行注释的行（与基线统计口径一致）
        const sloc = lines.filter((line) => line.trim() && !line.trim().startsWith("//")).length;
        const key = `${prod ? "prod" : "test"}:${area}`;
        const row = rows.get(key) ?? { files: 0, physical: 0, sloc: 0 };
        row.files++;
        row.physical += lines.length;
        row.sloc += sloc;
        rows.set(key, row);
      }
    }
  };
  walk(root);
  return Object.fromEntries([...rows].sort());
}

if (args.includes("--loc")) {
  const rows = countLines(srcRoot());
  const total = (kind) =>
    Object.entries(rows)
      .filter(([k]) => kind === "all" || k.startsWith(kind))
      .reduce((a, [, r]) => ({ files: a.files + r.files, physical: a.physical + r.physical, sloc: a.sloc + r.sloc }), { files: 0, physical: 0, sloc: 0 });
  console.table({ ...rows, "TOTAL prod": total("prod"), "TOTAL all": total("all") });
  process.exit(0);
}

// ---------- 打包被测源码 ----------

async function loadTree(root) {
  mkdirSync(CACHE, { recursive: true });
  const tag = ref ? `ref-${ref}` : "current";
  const entry = join(CACHE, `entry-${tag}.tsx`);
  const p = (rel) => JSON.stringify(join(root, rel).replace(/\\/g, "/"));
  writeFileSync(
    entry,
    [
      `export * as markdown from ${p("lib/markdown.tsx")};`,
      `export * as sse from ${p("api/sse.ts")};`,
      `export * as blocks from ${p("lib/chatBlocks.ts")};`,
      `export * as layout from ${p("lib/layout.ts")};`,
      `export * as format from ${p("lib/format.ts")};`,
      `export { useChat } from ${p("store/chat.ts")};`,
      `export { useData } from ${p("store/data.ts")};`,
      `export { AgentPanel } from ${p("components/AgentPanel.tsx")};`,
      `export { EmailList } from ${p("components/EmailList.tsx")};`,
      `export { createElement } from "react";`,
      `export { createRoot } from "react-dom/client";`,
      `export { flushSync } from "react-dom";`,
      `export { renderToStaticMarkup } from "react-dom/server.browser";`,
    ].join("\n"),
  );
  const { rolldown } = await import("rolldown");
  const bundle = await rolldown({
    input: entry,
    platform: "browser",
    cwd: HERE,
    resolve: { modules: [join(HERE, "node_modules"), "node_modules"] },
    transform: { jsx: { runtime: "automatic" }, define: { "process.env.NODE_ENV": '"production"' } },
    logLevel: "silent",
  });
  const out = join(CACHE, `bundle-${tag}-${Date.now()}.mjs`);
  await bundle.write({ file: out, format: "esm", codeSplitting: false });
  return import(pathToFileURL(out).href);
}

function installDom() {
  return import("happy-dom").then(({ Window }) => {
    const win = new Window({ url: "http://127.0.0.1:8000/", width: 1600, height: 900 });
    const define = (key, value) => Object.defineProperty(globalThis, key, { value, configurable: true, writable: true });
    define("window", win);
    for (const key of ["document", "navigator", "HTMLElement", "HTMLIFrameElement", "Element", "Node", "Text", "Event", "KeyboardEvent", "MouseEvent", "getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame", "MutationObserver", "DocumentFragment", "CSS"]) {
      if (win[key] !== undefined) define(key, typeof win[key] === "function" && /^[a-z]/.test(key) ? win[key].bind(win) : win[key]);
    }
    return win;
  });
}

// ---------- 计时 ----------

const results = [];
async function bench(name, fn, { samples = 7, minMs = 40, note = "" } = {}) {
  await fn(); // 预热
  let iters = 1;
  for (;;) {
    const t = performance.now();
    for (let i = 0; i < iters; i++) await fn();
    const dt = performance.now() - t;
    if (dt >= minMs || iters >= 1 << 16) break;
    iters *= 2;
  }
  const times = [];
  for (let s = 0; s < samples; s++) {
    const t = performance.now();
    for (let i = 0; i < iters; i++) await fn();
    times.push((performance.now() - t) / iters);
  }
  times.sort((a, b) => a - b);
  const median = times[Math.floor(times.length / 2)];
  results.push({ name, ms: Number(median.toPrecision(4)), note });
  console.log(`${name.padEnd(38)} ${median.toFixed(4).padStart(12)} ms  ${note}`);
}

// ---------- 确定性的测试数据 ----------

let seed = 42;
const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const pick = (list) => list[Math.floor(rand() * list.length)];

function markdownDoc(sections = 12) {
  const out = [];
  for (let s = 0; s < sections; s++) {
    out.push(`## 第 ${s + 1} 组：${pick(["求职实习", "账单发票", "学业科研"])}`, "");
    out.push(`这里是**重点**说明，截止 **12-0${(s % 9) + 1} 14:00**，详见 [链接](https://example.com/a/${s}) 或 https://pay.example.com/x?y=${s}。还有 \`code ${s}\` 与 **紧急** 标记。`, "");
    out.push("- 第一项 **较急**", "  - 子项 `明天 10:00`", "  - 子项二", "- 第二项", "1. 步骤一", "2. 步骤二", "");
    out.push("| 邮件 | 发件人 | 截止 | 金额 | 建议 |", "|---|:---:|---:|---|---|");
    for (let r = 0; r < 6; r++) out.push(`| 主题 ${s}-${r} | hr${r}@example.com | **12-${10 + r} 09:00** | ¥${r * 128}.50 | 回复确认 \\| 归档 |`);
    out.push("", "> 引用：请在截止前完成。", "", "```", `const x = ${s};`, "```", "", "---", "");
  }
  return out.join("\n");
}

const DOC = markdownDoc(); // ≈ 12 KB
const ev = (type, extra, seq) => ({ type, session_id: "ses_b", seq, ...extra });

function agentEvents(text, { tools = 10, thinking = 40, deltaSize = 8 } = {}) {
  const events = [ev("session", { message_id: "m" }, 0)];
  let seq = 1;
  for (let i = 0; i < thinking; i++) events.push(ev("thinking", { delta: `思考片段 ${i} ` }, seq++));
  for (let i = 0; i < tools; i++) {
    events.push(ev("tool_call", { call_id: `c${i}`, server: "mail_tools", tool: pick(["search_emails", "get_email", "list_events"]), arguments: { q: `面试 ${i}` }, requires_approval: false }, seq++));
    events.push(ev("tool_result", { call_id: `c${i}`, ok: i % 7 !== 3, result: { text: "{}", structured: { items: [i, i + 1] } }, error: i % 7 === 3 ? "超时" : null }, seq++));
    events.push(ev("thinking", { delta: `继续 ${i}` }, seq++));
  }
  for (let i = 0; i < text.length; i += deltaSize) events.push(ev("text", { delta: text.slice(i, i + deltaSize) }, seq++));
  events.push(ev("done", { message_id: "m", finish_reason: "stop" }, seq++));
  return events;
}

const wire = (events) => events.map((e, i) => (i % 9 === 0 ? ": ping\n\n" : "") + `event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join("");
const chunkText = (text, size) => Array.from({ length: Math.ceil(text.length / size) }, (_, i) => text.slice(i * size, (i + 1) * size));

// ---------- 用例 ----------

const root = srcRoot();
console.log(`source: ${ref ? `git ${ref}` : "working tree"} (${root})\n`);
await installDom();
const T = await loadTree(root);
const { markdown, sse, blocks, layout, format } = T;

// Markdown
await bench("markdown.parse 12KB", () => void markdown.parseMarkdown(DOC));
{
  const steps = chunkText(DOC, 8);
  await bench(
    "markdown.stream 12KB/1.5k deltas",
    () => {
      let text = "";
      let state;
      for (const piece of steps) {
        text += piece;
        if (markdown.parseMarkdownState) state = markdown.parseMarkdownState(text, state);
        else markdown.parseMarkdown(text);
      }
    },
    { samples: 5, note: markdown.parseMarkdownState ? "incremental API" : "full re-parse per delta" },
  );
}
await bench("markdown.render 12KB (static)", () => void T.renderToStaticMarkup(T.createElement(markdown.Markdown, { text: DOC })));
{
  const heading = `# 标题${" ".repeat(1500)}x`;
  const table = `| a | b |\n|-${" ".repeat(20000)}x`;
  const hr = `-- ${" -".repeat(5000)} x`;
  await bench("markdown.pathological lines", () => void markdown.parseMarkdown(`${heading}\n${table}\n${hr}`), { samples: 3, minMs: 1, note: "1.5k-space heading / 20k-space delimiter" });
}

// SSE
{
  const events = agentEvents(DOC.repeat(3));
  const text = wire(events);
  const chunks = chunkText(text, 256);
  await bench(`sse.push ${(text.length / 1024).toFixed(0)}KB / 256B chunks`, () => {
    const p = new sse.SseParser();
    let n = 0;
    for (const c of chunks) n += p.push(c).length;
    if (n !== events.length) throw new Error(`sse lost events ${n}/${events.length}`);
  });
  await bench(`sse.push ${(text.length / 1024).toFixed(0)}KB single chunk`, () => {
    if (new sse.SseParser().push(text).length !== events.length) throw new Error("sse lost events");
  });
  const big = wire([ev("tool_result", { call_id: "c", ok: true, result: { text: "x".repeat(1 << 20), structured: null }, error: null }, 1)]);
  const bigChunks = chunkText(big, 1024);
  await bench("sse.push 1MB frame / 1KB chunks", () => {
    const p = new sse.SseParser();
    let n = 0;
    for (const c of bigChunks) n += p.push(c).length;
    if (n !== 1) throw new Error("sse lost big frame");
  }, { samples: 5 });
}

// chatBlocks
{
  const events = agentEvents(DOC.repeat(10), { tools: 200, thinking: 400 });
  await bench(`blocks.build+group ${events.length} events`, () => void blocks.groupSteps(blocks.buildBlocks(events)));
  const stream = agentEvents(DOC.slice(0, 4000), { tools: 30, thinking: 60 });
  await bench(
    `blocks.stream ${stream.length} events`,
    () => {
      let acc = [];
      for (let i = 0; i < stream.length; i++) {
        acc = blocks.appendBlock ? blocks.appendBlock(acc, stream[i]) : blocks.buildBlocks(stream.slice(0, i + 1));
        blocks.groupSteps(acc);
      }
    },
    { samples: 5, note: blocks.appendBlock ? "incremental appendBlock" : "rebuild per event" },
  );
}

// layout
{
  const cases = Array.from({ length: 2000 }, () => ({
    prefs: { widths: { left: 150 + rand() * 250, list: 200 + rand() * 400, right: 250 + rand() * 500 }, collapsed: { left: rand() < 0.3, right: rand() < 0.3 } },
    vp: 700 + rand() * 1800,
    want: rand() * 900,
    key: pick(["left", "list", "right"]),
  }));
  await bench("layout fit+max+resize x2000", () => {
    for (const c of cases) {
      layout.fitWidths(c.prefs, c.vp);
      layout.resizeColumn(c.key, c.want, c.prefs, c.vp);
    }
  });
}

// format
{
  const now = Date.parse("2026-12-05T12:00:00+08:00");
  const dates = Array.from({ length: 5000 }, () => new Date(now - (rand() - 0.3) * 40 * 86_400_000).toISOString());
  await bench("format list-time+countdown x5000", () => {
    for (const d of dates) {
      format.formatListTime(d, now);
      format.countdown(d, now);
    }
  });
}

// ---------- React：真实组件 + happy-dom ----------

const mount = (Component) => {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const r = T.createRoot(host);
  T.flushSync(() => r.render(T.createElement(Component)));
  return { host, unmount: () => (r.unmount(), host.remove()) };
};

const jsonResponse = (body) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });

// 1) Agent 对话：已有 8 轮历史（各含 Markdown 表格 + 工具步骤），再流式生成一条长回答
{
  const history = [];
  for (let t = 0; t < 8; t++) {
    history.push({ id: `mu${t}`, session_id: "ses_b", role: "user", content: `问题 ${t}`, events: [], created_at: "2026-12-05T10:00:00+08:00" });
    history.push({ id: `ma${t}`, session_id: "ses_b", role: "assistant", content: "", events: agentEvents(markdownDoc(4), { tools: 6, thinking: 10, deltaSize: 64 }), created_at: "2026-12-05T10:00:00+08:00" });
  }
  const reply = agentEvents(markdownDoc(8), { tools: 10, thinking: 30 });
  const replyBytes = new TextEncoder().encode(wire(reply));
  const encChunks = [];
  for (let i = 0; i < replyBytes.length; ) {
    const size = 120 + Math.floor(rand() * 200); // 任意切分，含 UTF-8 多字节边界
    encChunks.push(replyBytes.slice(i, i + size));
    i += size;
  }
  globalThis.fetch = async (url) => {
    const u = String(url);
    if (u.startsWith("/api/agent/chat")) {
      let i = 0;
      const body = new ReadableStream({ pull: (c) => (i < encChunks.length ? c.enqueue(encChunks[i++]) : c.close()) });
      return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
    }
    if (u.startsWith("/api/agent/sessions/")) return jsonResponse({ id: "ses_b", title: "基准", created_at: "x", updated_at: "x", messages: history });
    if (u.startsWith("/api/approvals")) return jsonResponse({ items: [], total: 0, page: 1, page_size: 100, pending_count: 0 });
    return jsonResponse({ items: [] });
  };
  const view = mount(T.AgentPanel);
  await bench(
    `react.chat stream (${encChunks.length} chunks, 8 turns)`,
    async () => {
      await T.useChat.getState().openSession("ses_b");
      await new Promise((r) => setTimeout(r, 0));
      await T.useChat.getState().send("再总结一次");
      await new Promise((r) => setTimeout(r, 0));
    },
    { samples: 5, minMs: 1, note: `${reply.length} events → one render per chunk` },
  );
  const text = view.host.textContent ?? "";
  if (!text.includes("第 8 组")) throw new Error("chat stream did not render the reply");
  view.unmount();
}

// 2) 邮件列表：500 封，切换选中 / 时钟走一格
{
  const now = Date.now();
  const emails = Array.from({ length: 500 }, (_, i) => ({
    id: `eml_${i}`, account_id: "acc", subject: `主题 ${i}`, sender: { name: `发件人 ${i}`, address: `a${i}@x.com` },
    date: new Date(now - i * 3_600_000).toISOString(), snippet: "摘要", is_read: i % 3 === 0, has_attachments: i % 4 === 0, ai_status: "done",
    ai: { category: pick(["求职实习", "学业科研", "账单发票", "重要通知"]), summary: `AI 摘要 ${i}`, urgency: pick(["high", "medium", "low"]), ddl: new Date(now + (i - 50) * 3_600_000 * 7).toISOString(), action_links: [], amount: null, needs_reply: i % 5 === 0 },
  }));
  const intervals = [];
  const realSetInterval = window.setInterval;
  window.setInterval = (fn, ms, ...rest) => (intervals.push(fn), realSetInterval.call(window, () => {}, 1 << 30, ...rest));
  T.useData.setState({ emails, total: emails.length, listLoading: false, selectedId: null });
  const view = mount(T.EmailList);
  let k = 0;
  await bench("react.emaillist select (500 rows)", () => T.flushSync(() => T.useData.setState({ selectedId: `eml_${k++ % 500}` })));
  await bench("react.emaillist clock tick (500 rows)", () => T.flushSync(() => intervals.forEach((fn) => fn())), { note: `${intervals.length} interval timers registered` });
  results.push({ name: "react.emaillist interval timers", ms: null, count: intervals.length });
  window.setInterval = realSetInterval;
  view.unmount();
}

const json = opt("--json");
if (typeof json === "string") writeFileSync(json, JSON.stringify({ ref: ref ?? "working tree", results }, null, 2));
process.exit(0);
