import type { AgentEvent, Approval, ErrorBody, FinishReason, ToolResultPayload } from "../api/types";

export type Block =
  | { kind: "thinking"; text: string }
  | { kind: "text"; text: string }
  | {
      kind: "tool";
      callId: string;
      server: string;
      tool: string;
      args: Record<string, unknown>;
      requiresApproval: boolean;
      /** 无结果事件 = 仍在执行（或等待审批） */
      result: { ok: boolean; payload: ToolResultPayload | null; error: string | null } | null;
      approval: Approval | null;
    }
  | { kind: "error"; error: ErrorBody };

export type ToolBlock = Extract<Block, { kind: "tool" }>;
export type StepBlock = Extract<Block, { kind: "thinking" }> | ToolBlock;
export type DisplayBlock = Exclude<Block, { kind: "thinking" }> | { kind: "steps"; items: StepBlock[] };

const lastCall = (blocks: Block[], callId: string) => blocks.findLastIndex((b) => b.kind === "tool" && b.callId === callId);

/**
 * 把一个事件并进块列表（原地修改 out，但从不修改已有的块对象，只整体替换）：
 * 相邻 thinking/text 增量拼接；tool_call 与结果、审批按 call_id 合并；session / done 不画。
 */
function apply(out: Block[], event: AgentEvent): void {
  const last = out[out.length - 1];
  switch (event.type) {
    case "thinking":
    case "text":
      if (last?.kind === event.type) out[out.length - 1] = { kind: event.type, text: last.text + event.delta };
      else out.push({ kind: event.type, text: event.delta });
      return;
    case "tool_call":
      out.push({ kind: "tool", callId: event.call_id, server: event.server, tool: event.tool, args: event.arguments, requiresApproval: event.requires_approval, result: null, approval: null });
      return;
    case "tool_result": {
      const i = lastCall(out, event.call_id);
      if (i >= 0) out[i] = { ...(out[i] as ToolBlock), result: { ok: event.ok, payload: event.result, error: event.error } };
      return;
    }
    case "approval_required": {
      const i = lastCall(out, event.call_id);
      const { server, tool, arguments: args } = event.approval;
      if (i >= 0) out[i] = { ...(out[i] as ToolBlock), approval: event.approval };
      else out.push({ kind: "tool", callId: event.call_id, server, tool, args, requiresApproval: true, result: null, approval: event.approval });
      return;
    }
    case "error":
      out.push({ kind: "error", error: event.error });
  }
}

/** 把事件流归并成可渲染的块。 */
export function buildBlocks(events: readonly AgentEvent[]): Block[] {
  const out: Block[] = [];
  for (const event of events) apply(out, event);
  return out;
}

/** 流式增量版：返回新数组，未受影响的块保持同一引用（React.memo 可据此跳过重渲染）。buildBlocks(e) ≡ e.reduce(appendBlock, [])。 */
export function appendBlock(blocks: readonly Block[], event: AgentEvent): Block[] {
  const out = blocks.slice();
  apply(out, event);
  return out;
}

/**
 * 展示用：把连续的「思考 + 工具调用」收成一组（默认折叠成一条摘要），
 * 文字回复、审批卡片（需审批的工具调用）和错误会把它们隔开，视觉重心留给最终回答与审批。
 */
export function groupSteps(blocks: readonly Block[]): DisplayBlock[] {
  const out: DisplayBlock[] = [];
  for (const block of blocks) {
    const last = out[out.length - 1];
    if (block.kind !== "thinking" && !(block.kind === "tool" && !block.approval)) out.push(block as DisplayBlock);
    else if (last?.kind === "steps") last.items.push(block);
    else out.push({ kind: "steps", items: [block] });
  }
  return out;
}

export interface StepsSummary {
  /** 工具调用次数 */
  tools: number;
  failed: number;
  /** 还没有结果的调用（执行中） */
  running: ToolBlock | null;
  /** 去重后的工具名，按首次出现排序 */
  names: string[];
}

export function summarizeSteps(items: readonly StepBlock[]): StepsSummary {
  const calls = items.filter((item): item is ToolBlock => item.kind === "tool");
  return {
    tools: calls.length,
    failed: calls.filter((c) => c.result && !c.result.ok).length,
    running: calls.find((c) => !c.result) ?? null,
    names: [...new Set(calls.map((c) => c.tool))],
  };
}

export function finishReasonOf(events: readonly AgentEvent[]): FinishReason | null {
  return events.findLast((e): e is Extract<AgentEvent, { type: "done" }> => e.type === "done")?.finish_reason ?? null;
}
