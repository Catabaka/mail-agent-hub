import { describe, expect, it } from "vitest";
import { countdown, formatBytes, formatListTime, formatMoney, hostOf } from "./format";

const NOW = new Date("2026-12-05T12:00:00+08:00").getTime();
const HOUR = 3_600_000;

describe("countdown", () => {
  it("marks past deadlines as overdue", () => {
    const result = countdown(new Date(NOW - 5 * HOUR).toISOString(), NOW);
    expect(result).toMatchObject({ tone: "overdue", text: "已逾期 5 小时" });
  });
  it("is urgent within 24 hours", () => {
    expect(countdown(new Date(NOW + 3 * HOUR).toISOString(), NOW)).toMatchObject({ tone: "urgent", text: "还剩 3 小时" });
    expect(countdown(new Date(NOW + 20 * 60_000).toISOString(), NOW).text).toBe("还剩 20 分钟");
  });
  it("is soon within 3 days and shows leftover hours", () => {
    expect(countdown(new Date(NOW + 50 * HOUR).toISOString(), NOW)).toMatchObject({ tone: "soon", text: "还剩 2 天 2 小时" });
  });
  it("is relaxed beyond 3 days", () => {
    expect(countdown(new Date(NOW + 10 * 24 * HOUR).toISOString(), NOW)).toMatchObject({ tone: "later", text: "还剩 10 天" });
  });
  it("tolerates garbage", () => {
    expect(countdown("not a date", NOW).text).toBe("");
  });
});

describe("formatters", () => {
  it("formats list times relative to today", () => {
    expect(formatListTime(new Date(NOW - HOUR).toISOString(), NOW)).toMatch(/^\d{2}:\d{2}$/);
    expect(formatListTime(new Date(NOW - 30 * HOUR).toISOString(), NOW)).toBe("昨天");
  });
  it("formats money, bytes and hosts", () => {
    expect(formatMoney({ value: 128.5, currency: "CNY" })).toBe("¥128.50");
    expect(formatMoney({ value: 3, currency: "CHF" })).toBe("3.00 CHF");
    expect(formatBytes(48213)).toBe("47.1 KB");
    expect(hostOf("https://pay.example.com/a?b=1")).toBe("pay.example.com");
    expect(hostOf("mailto:hr@example.com?subject=x")).toBe("hr@example.com");
  });
});
