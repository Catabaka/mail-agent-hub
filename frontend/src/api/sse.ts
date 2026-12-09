// POST /api/agent/chat 的 SSE 流：fetch + ReadableStream（EventSource 不支持 POST）。
// 帧格式：`event: <type>\ndata: <单行 JSON>\n\n`；空闲时有 `: ping` 注释帧。

import { ApiError, isAbort, openStream } from "./client";
import { AGENT_EVENT_TYPES } from "./types";
import type { AgentEvent, ChatRequest } from "./types";

const KNOWN_TYPES: ReadonlySet<string> = new Set(AGENT_EVENT_TYPES);

/** 第一个帧结束符 /\r?\n\r?\n/ 的 [起点, 终点)；没有则为 null。 */
function boundary(text: string): [number, number] | null {
  for (let q = text.indexOf("\n"); q !== -1; q = text.indexOf("\n", q + 1)) {
    const start = text[q - 1] === "\r" ? q - 1 : q;
    if (text[q + 1] === "\n") return [start, q + 2];
    if (text[q + 1] === "\r" && text[q + 2] === "\n") return [start, q + 3];
  }
  return null;
}

/**
 * 增量解析器：喂入任意切分的文本片段，吐出完整的事件。
 * 只在“新片段 + 上次末尾 3 个字符”里找帧结束符（结束符最长 4 个字符），未结束的帧按片段暂存、结束时才拼接一次，
 * 所以一个 1MB 的大帧被切成上千片时也是线性时间。
 */
export class SseParser {
  private parts: string[] = [];
  private tail = "";

  push(chunk: string): AgentEvent[] {
    const events: AgentEvent[] = [];
    let text = this.tail + chunk;
    let offset = this.tail.length; // text 的前 offset 个字符已经在 parts 里
    for (let b = boundary(text); b; b = boundary(text)) {
      const before = this.parts.join("");
      const frame = b[0] >= offset ? before + text.slice(offset, b[0]) : before.slice(0, before.length - (offset - b[0]));
      const event = parseFrame(frame);
      if (event) events.push(event);
      this.parts = [];
      text = text.slice(b[1]);
      offset = 0;
    }
    this.parts.push(text.slice(offset));
    this.tail = text.slice(-3);
    return events;
  }

  /** 流结束时处理尾部不完整的帧（正常情况下为空）。 */
  flush(): AgentEvent[] {
    const rest = this.parts.join("").trim();
    this.parts = [];
    this.tail = "";
    const event = rest ? parseFrame(rest) : null;
    return event ? [event] : [];
  }
}

export function parseFrame(frame: string): AgentEvent | null {
  let name = "";
  const data: string[] = [];
  for (const line of frame.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) continue; // 注释帧 / ping
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(line[colon + 1] === " " ? colon + 2 : colon + 1);
    if (field === "event") name = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data.join("\n"));
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null) return null;
  const type = (parsed as { type?: unknown }).type ?? name;
  return typeof type === "string" && KNOWN_TYPES.has(type) ? (parsed as AgentEvent) : null;
}

/** 把字节流（任意切分，含被切开的 UTF-8 多字节字符）解码并逐事件回调。 */
export async function readEvents(body: ReadableStream<Uint8Array>, onEvent: (event: AgentEvent) => void): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseParser();
  try {
    for (let r = await reader.read(); !r.done; r = await reader.read()) parser.push(decoder.decode(r.value, { stream: true })).forEach(onEvent);
    [...parser.push(decoder.decode()), ...parser.flush()].forEach(onEvent);
  } finally {
    reader.releaseLock();
  }
}

/**
 * 发起一轮对话并逐事件回调。开始流之前的错误（会话/邮件不存在、LLM 未配置）抛 ApiError；
 * 流内错误以 `error` 事件到达。signal 中止会取消生成（后端已创建的审批保留）。
 */
export async function streamChat(request: ChatRequest, onEvent: (event: AgentEvent) => void, signal?: AbortSignal): Promise<void> {
  const response = await openStream("POST", "/api/agent/chat", request, signal);
  if (!response.body) throw new ApiError("BAD_RESPONSE", "服务没有返回数据流", response.status);
  try {
    await readEvents(response.body, onEvent);
  } catch (error) {
    if (isAbort(error)) return;
    throw new ApiError("NETWORK_ERROR", "与后端的对话连接中断");
  }
}
