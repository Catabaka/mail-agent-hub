import { describe, expect, it } from "vitest";
import type { AgentEvent, Approval } from "../api/types";
import { buildBlocks, finishReasonOf } from "./chatBlocks";

const base = { session_id: "ses_1" };
const approval: Approval = {
  id: "apr_1", status: "pending", origin: "agent", server: "calendar_ics", tool: "create_event",
  arguments: { title: "面试" }, reason: "写入日程", session_id: "ses_1", email_id: "eml_1", rule_id: null,
  result: null, error: null, note: null, created_at: "2026-12-05T10:00:00+08:00", decided_at: null, executed_at: null,
};

describe("buildBlocks", () => {
  it("merges adjacent thinking and text deltas", () => {
    const events: AgentEvent[] = [
      { ...base, seq: 0, type: "session", message_id: "m" },
      { ...base, seq: 1, type: "thinking", delta: "先" },
      { ...base, seq: 2, type: "thinking", delta: "读取" },
      { ...base, seq: 3, type: "text", delta: "好" },
      { ...base, seq: 4, type: "text", delta: "的" },
      { ...base, seq: 5, type: "done", message_id: "m", finish_reason: "stop" },
    ];
    expect(buildBlocks(events)).toEqual([
      { kind: "thinking", text: "先读取" },
      { kind: "text", text: "好的" },
    ]);
    expect(finishReasonOf(events)).toBe("stop");
  });

  it("pairs tool calls with results by call_id", () => {
    const blocks = buildBlocks([
      { ...base, seq: 1, type: "tool_call", call_id: "c1", server: "mail_tools", tool: "get_email", arguments: { email_id: "e" }, requires_approval: false },
      { ...base, seq: 2, type: "tool_result", call_id: "c1", ok: true, result: { text: "{}", structured: {} }, error: null },
    ]);
    expect(blocks).toHaveLength(1);
    expect(blocks[0]).toMatchObject({ kind: "tool", tool: "get_email", result: { ok: true } });
  });

  it("attaches the approval to its tool call and leaves the result empty", () => {
    const blocks = buildBlocks([
      { ...base, seq: 1, type: "tool_call", call_id: "c2", server: "calendar_ics", tool: "create_event", arguments: {}, requires_approval: true },
      { ...base, seq: 2, type: "approval_required", call_id: "c2", approval },
      { ...base, seq: 3, type: "done", message_id: "m", finish_reason: "awaiting_approval" },
    ]);
    expect(blocks).toHaveLength(1);
    expect(blocks[0]).toMatchObject({ kind: "tool", requiresApproval: true, result: null, approval: { id: "apr_1" } });
  });

  it("keeps stream errors as error blocks", () => {
    const blocks = buildBlocks([{ ...base, seq: 1, type: "error", error: { code: "LLM_REQUEST_FAILED", message: "超时", details: null } }]);
    expect(blocks).toEqual([{ kind: "error", error: { code: "LLM_REQUEST_FAILED", message: "超时", details: null } }]);
  });
});
