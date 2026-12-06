import { describe, expect, it } from "vitest";
import { SseParser, parseFrame } from "./sse";

const frame = (type: string, extra: Record<string, unknown> = {}, seq = 0) =>
  `event: ${type}\ndata: ${JSON.stringify({ type, session_id: "ses_1", seq, ...extra })}\n\n`;

describe("SseParser", () => {
  it("parses complete frames and ignores ping comments", () => {
    const parser = new SseParser();
    const events = parser.push(`: ping\n\n${frame("session", { message_id: "msg_2" })}${frame("text", { delta: "你好" }, 1)}`);
    expect(events.map((e) => e.type)).toEqual(["session", "text"]);
    expect(events[1]).toMatchObject({ delta: "你好", seq: 1 });
  });

  it("reassembles frames split at arbitrary byte boundaries", () => {
    const wire = frame("thinking", { delta: "先读取邮件" }) + frame("done", { message_id: "m", finish_reason: "stop" }, 1);
    for (let cut = 1; cut < wire.length; cut += 7) {
      const parser = new SseParser();
      const events = [...parser.push(wire.slice(0, cut)), ...parser.push(wire.slice(cut))];
      expect(events.map((e) => e.type)).toEqual(["thinking", "done"]);
    }
  });

  it("handles CRLF line endings", () => {
    const parser = new SseParser();
    const events = parser.push(frame("text", { delta: "a" }).replace(/\n/g, "\r\n"));
    expect(events).toHaveLength(1);
  });

  it("drops malformed JSON and unknown event types instead of throwing", () => {
    const parser = new SseParser();
    const events = parser.push("event: text\ndata: {not json}\n\n" + frame("mystery") + frame("text", { delta: "ok" }));
    expect(events.map((e) => e.type)).toEqual(["text"]);
  });

  it("flushes a trailing frame that never got its blank line", () => {
    const parser = new SseParser();
    expect(parser.push(frame("text", { delta: "x" }).trimEnd())).toEqual([]);
    expect(parser.flush().map((e) => e.type)).toEqual(["text"]);
  });

  it("parseFrame trusts the JSON type field", () => {
    expect(parseFrame('event: wrong\ndata: {"type":"done","session_id":"s","seq":2,"message_id":"m","finish_reason":"error"}')).toMatchObject({
      type: "done",
      finish_reason: "error",
    });
  });
});
