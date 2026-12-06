// POST /api/agent/chat 的 SSE 流：fetch + ReadableStream（EventSource 不支持 POST）。
// 帧格式：`event: <type>\ndata: <单行 JSON>\n\n`；空闲时有 `: ping` 注释帧。

import { ApiError, isAbort, openStream } from "./client";
import { AGENT_EVENT_TYPES } from "./types";
import type { AgentEvent, ChatRequest } from "./types";

const KNOWN_TYPES: ReadonlySet<string> = new Set(AGENT_EVENT_TYPES);

/** 增量解析器：喂入任意切分的文本片段，吐出完整的事件。纯函数式状态，便于单测。 */
export class SseParser {
  private buffer = "";

  push(chunk: string): AgentEvent[] {
    this.buffer += chunk;
    const events: AgentEvent[] = [];
    // 帧以空行结束；兼容 \r\n 与 \n
    for (;;) {
      const match = /\r?\n\r?\n/.exec(this.buffer);
      if (!match) break;
      const frame = this.buffer.slice(0, match.index);
      this.buffer = this.buffer.slice(match.index + match[0].length);
      const event = parseFrame(frame);
      if (event) events.push(event);
    }
    return events;
  }

  /** 流结束时处理尾部不完整的帧（正常情况下为空）。 */
  flush(): AgentEvent[] {
    const rest = this.buffer.trim();
    this.buffer = "";
    if (!rest) return [];
    const event = parseFrame(rest);
    return event ? [event] : [];
  }
}

export function parseFrame(frame: string): AgentEvent | null {
  let name = "";
  const data: string[] = [];
  for (const rawLine of frame.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith(":")) continue; // 注释帧 / ping
    const colon = rawLine.indexOf(":");
    const field = colon === -1 ? rawLine : rawLine.slice(0, colon);
    let value = colon === -1 ? "" : rawLine.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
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
  if (typeof type !== "string" || !KNOWN_TYPES.has(type)) return null;
  return parsed as AgentEvent;
}

export interface ChatStreamHandlers {
  onEvent: (event: AgentEvent) => void;
}

/**
 * 发起一轮对话并逐事件回调。开始流之前的错误（会话/邮件不存在、LLM 未配置）抛 ApiError；
 * 流内错误以 `error` 事件到达。signal 中止会取消生成（后端已创建的审批保留）。
 */
export async function streamChat(request: ChatRequest, handlers: ChatStreamHandlers, signal?: AbortSignal): Promise<void> {
  const response = await openStream("POST", "/api/agent/chat", request, signal);
  const body = response.body;
  if (!body) throw new ApiError("BAD_RESPONSE", "服务没有返回数据流", response.status);

  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const event of parser.push(decoder.decode(value, { stream: true }))) handlers.onEvent(event);
    }
    for (const event of parser.push(decoder.decode())) handlers.onEvent(event);
    for (const event of parser.flush()) handlers.onEvent(event);
  } catch (error) {
    if (isAbort(error)) return;
    throw new ApiError("NETWORK_ERROR", "与后端的对话连接中断");
  } finally {
    reader.releaseLock();
  }
}
