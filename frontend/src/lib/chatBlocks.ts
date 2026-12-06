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

/** 把事件流归并成可渲染的块：相邻 thinking/text 增量拼接；tool_call 与结果、审批按 call_id 合并。 */
export function buildBlocks(events: readonly AgentEvent[]): Block[] {
  const blocks: Block[] = [];
  const tools = new Map<string, Extract<Block, { kind: "tool" }>>();
  for (const event of events) {
    switch (event.type) {
      case "thinking": {
        const last = blocks[blocks.length - 1];
        if (last?.kind === "thinking") last.text += event.delta;
        else blocks.push({ kind: "thinking", text: event.delta });
        break;
      }
      case "text": {
        const last = blocks[blocks.length - 1];
        if (last?.kind === "text") last.text += event.delta;
        else blocks.push({ kind: "text", text: event.delta });
        break;
      }
      case "tool_call": {
        const block: Extract<Block, { kind: "tool" }> = {
          kind: "tool",
          callId: event.call_id,
          server: event.server,
          tool: event.tool,
          args: event.arguments,
          requiresApproval: event.requires_approval,
          result: null,
          approval: null,
        };
        tools.set(event.call_id, block);
        blocks.push(block);
        break;
      }
      case "tool_result": {
        const block = tools.get(event.call_id);
        if (block) block.result = { ok: event.ok, payload: event.result, error: event.error };
        break;
      }
      case "approval_required": {
        const block = tools.get(event.call_id);
        if (block) block.approval = event.approval;
        else
          blocks.push({
            kind: "tool",
            callId: event.call_id,
            server: event.approval.server,
            tool: event.approval.tool,
            args: event.approval.arguments,
            requiresApproval: true,
            result: null,
            approval: event.approval,
          });
        break;
      }
      case "error":
        blocks.push({ kind: "error", error: event.error });
        break;
      default:
        break; // session / done 不画
    }
  }
  return blocks;
}

export type ToolBlock = Extract<Block, { kind: "tool" }>;
export type StepBlock = Extract<Block, { kind: "thinking" }> | ToolBlock;
export type DisplayBlock = Exclude<Block, { kind: "thinking" }> | { kind: "steps"; items: StepBlock[] };

/**
 * 展示用：把连续的「思考 + 工具调用」收成一组（默认折叠成一条摘要），
 * 文字回复、审批卡片（需审批的工具调用）和错误会把它们隔开，视觉重心留给最终回答与审批。
 */
export function groupSteps(blocks: readonly Block[]): DisplayBlock[] {
  const out: DisplayBlock[] = [];
  for (const block of blocks) {
    const isStep = block.kind === "thinking" || (block.kind === "tool" && !block.approval);
    if (!isStep) {
      out.push(block as DisplayBlock);
      continue;
    }
    const last = out[out.length - 1];
    if (last?.kind === "steps") last.items.push(block as StepBlock);
    else out.push({ kind: "steps", items: [block as StepBlock] });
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
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i];
    if (event?.type === "done") return event.finish_reason;
  }
  return null;
}

export function lastSeq(events: readonly AgentEvent[]): number {
  return events.length ? Math.max(...events.map((e) => e.seq)) : -1;
}
