import { describe, expect, it } from "vitest";
import type { AgentEvent, Approval } from "../api/types";
import { buildBlocks, finishReasonOf, groupSteps, summarizeSteps } from "./chatBlocks";
import type { StepBlock } from "./chatBlocks";

const base = { session_id: "ses_1" };
const approval: Approval = {
  id: "apr_1", status: "pending", origin: "agent", server: "calendar_ics", tool: "create_event",
  arguments: { title: "面试" }, reason: "写入日程", session_id: "ses_1", email_id: "eml_1", rule_id: null,
  result: null, error: null, note: null, created_at: "2026-12-05T10:00:00+08:00", decided_at: null, executed_at: null,
};

describe("groupSteps", () => {
  const call = (id: string, tool: string): AgentEvent => ({ ...base, seq: 0, type: "tool_call", call_id: id, server: "mail_tools", tool, arguments: {}, requires_approval: false });
  const result = (id: string, ok = true): AgentEvent => ({ ...base, seq: 0, type: "tool_result", call_id: id, ok, result: null, error: ok ? null : "出错了" });

  it("folds consecutive thinking and tool calls into one group, split by text", () => {
    const blocks = buildBlocks([
      { ...base, seq: 1, type: "thinking", delta: "想" },
      call("c1", "search_emails"), result("c1"),
      { ...base, seq: 2, type: "thinking", delta: "再想" },
      call("c2", "get_email"), result("c2"),
      call("c3", "get_email"), result("c3", false),
      { ...base, seq: 3, type: "text", delta: "结论" },
    ]);
    const grouped = groupSteps(blocks);
    expect(grouped.map((b) => b.kind)).toEqual(["steps", "text"]);
    const group = grouped[0];
    if (group?.kind !== "steps") throw new Error("expected steps");
    expect(group.items).toHaveLength(5);
    expect(summarizeSteps(group.items)).toMatchObject({ tools: 3, failed: 1, running: null, names: ["search_emails", "get_email"] });
  });

  it("keeps approval cards out of the group so they stay prominent", () => {
    const blocks = buildBlocks([
      call("c1", "search_emails"), result("c1"),
      { ...base, seq: 5, type: "tool_call", call_id: "c2", server: "calendar_ics", tool: "create_event", arguments: {}, requires_approval: true },
      { ...base, seq: 6, type: "approval_required", call_id: "c2", approval },
      call("c3", "search_emails"),
    ]);
    expect(groupSteps(blocks).map((b) => b.kind)).toEqual(["steps", "tool", "steps"]);
  });

  it("reports the call that is still running", () => {
    const [group] = groupSteps(buildBlocks([call("c1", "search_emails"), result("c1"), call("c2", "get_email")]));
    if (group?.kind !== "steps") throw new Error("expected steps");
    expect(summarizeSteps(group.items as StepBlock[]).running?.tool).toBe("get_email");
  });

  it("returns nothing for no blocks", () => {
    expect(groupSteps([])).toEqual([]);
  });
});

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
