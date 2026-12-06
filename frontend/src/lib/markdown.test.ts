import { describe, expect, it } from "vitest";
import { badgeToneOf, parseMarkdown, plainReason, splitRow } from "./markdown";

describe("splitRow", () => {
  it("drops the outer pipes and trims cells", () => {
    expect(splitRow("| a | b | c |")).toEqual(["a", "b", "c"]);
    expect(splitRow("a | b")).toEqual(["a", "b"]);
  });
  it("keeps escaped pipes and pipes inside code spans", () => {
    expect(splitRow("| a \\| b | `x|y` | c |")).toEqual(["a | b", "`x|y`", "c"]);
  });
  it("keeps empty cells", () => {
    expect(splitRow("| a | | c |")).toEqual(["a", "", "c"]);
  });
});

describe("parseMarkdown tables", () => {
  const table = ["| 邮件 | 截止 | 建议 |", "|---|:---:|---:|", "| 面试邀请 | 明天 10:00 | 回复确认 |", "| 账单 | 12-10 |"].join("\n");

  it("parses a GFM table with alignment and pads short rows", () => {
    const [piece] = parseMarkdown(table);
    expect(piece).toEqual({
      type: "table",
      header: ["邮件", "截止", "建议"],
      align: [null, "center", "right"],
      rows: [
        ["面试邀请", "明天 10:00", "回复确认"],
        ["账单", "12-10", ""],
      ],
    });
  });
  it("stops the table at the first non-table line", () => {
    const pieces = parseMarkdown(`${table}\n\n后面的段落`);
    expect(pieces.map((p) => p.type)).toEqual(["table", "p"]);
  });
  it("treats a header without a delimiter row (still streaming) as a paragraph", () => {
    expect(parseMarkdown("| 邮件 | 截止 |").map((p) => p.type)).toEqual(["p"]);
  });
  it("starts a table right after a paragraph line", () => {
    expect(parseMarkdown("先看下表：\n| a | b |\n|---|---|\n| 1 | 2 |").map((p) => p.type)).toEqual(["p", "table"]);
  });
  it("does not confuse a horizontal rule with a table", () => {
    expect(parseMarkdown("上面\n\n---\n\n下面").map((p) => p.type)).toEqual(["p", "hr", "p"]);
  });
});

describe("parseMarkdown blocks", () => {
  it("parses headings, quotes and code fences", () => {
    const pieces = parseMarkdown("## 今天要处理\n> 提示\n```\ncode\n```");
    expect(pieces).toEqual([
      { type: "heading", level: 2, text: "今天要处理" },
      { type: "quote", lines: ["提示"] },
      { type: "code", text: "code" },
    ]);
  });
  it("nests indented list items and splits lists of different kinds", () => {
    const [list, second] = parseMarkdown("- 一\n  - 一·甲\n  - 一·乙\n- 二\n1. 第一步");
    expect(list).toMatchObject({ type: "list", ordered: false });
    if (list?.type !== "list") throw new Error("expected list");
    expect(list.items.map((i) => i.text)).toEqual(["一", "二"]);
    expect(list.items[0]?.children.map((i) => i.text)).toEqual(["一·甲", "一·乙"]);
    expect(second).toMatchObject({ type: "list", ordered: true });
  });
  it("does not treat '#tag' without a space as a heading", () => {
    expect(parseMarkdown("#紧急 的邮件")[0]?.type).toBe("p");
  });
});

describe("badgeToneOf", () => {
  it("recognises priorities and times, and leaves ordinary emphasis alone", () => {
    expect(badgeToneOf("紧急")).toBe("danger");
    expect(badgeToneOf("较急")).toBe("warn");
    expect(badgeToneOf("不急")).toBe("neutral");
    expect(badgeToneOf("截止：12-07 14:00")).toBe("info");
    expect(badgeToneOf("明天 10:00")).toBe("info");
    expect(badgeToneOf("已逾期")).toBe("danger");
    expect(badgeToneOf("云帆智能 · 面试邀请")).toBeNull();
    expect(badgeToneOf("这是一段很长很长很长很长很长很长很长很长的强调文字，不应该变成徽章 12:00")).toBeNull();
  });
});

describe("plainReason", () => {
  it("keeps the last plain sentence and drops tables, headings and markers", () => {
    const text = ["### 紧急", "", "- **面试**", "", "| a | b |", "|---|---|", "| 1 | 2 |", "", "我准备把**面试**写入[日程](https://x.y)。"].join("\n");
    expect(plainReason(text)).toBe("我准备把面试写入日程。");
  });
  it("truncates long text and tolerates empty input", () => {
    expect(plainReason("字".repeat(300))).toHaveLength(120);
    expect(plainReason("")).toBe("");
  });
});
