import { describe, expect, it } from "vitest";
import { COLLAPSED_BAR, DEFAULT_PREFS, DETAIL_MIN, LIMITS, clampToLimits, fitWidths, maxWidthFor, resizeColumn, sanitizePrefs } from "./layout";
import type { Prefs } from "./layout";

const prefs = (over: Partial<Prefs["widths"]> = {}, collapsed: Partial<Prefs["collapsed"]> = {}): Prefs => ({
  widths: { ...DEFAULT_PREFS.widths, ...over },
  collapsed: { ...DEFAULT_PREFS.collapsed, ...collapsed },
});

describe("sanitizePrefs", () => {
  it("falls back to defaults for missing, wrong-typed or corrupted data", () => {
    expect(sanitizePrefs(null)).toEqual(DEFAULT_PREFS);
    expect(sanitizePrefs("nope")).toEqual(DEFAULT_PREFS);
    expect(sanitizePrefs({ widths: { left: "wide", list: NaN, right: Infinity }, collapsed: { left: "yes" } })).toEqual(DEFAULT_PREFS);
  });
  it("clamps stored widths into the limits and keeps valid booleans", () => {
    const result = sanitizePrefs({ widths: { left: 5, list: 9999, right: 400.4 }, collapsed: { left: true, right: false } });
    expect(result.widths).toEqual({ left: LIMITS.left.min, list: LIMITS.list.max, right: 400 });
    expect(result.collapsed).toEqual({ left: true, right: false });
  });
});

describe("fitWidths", () => {
  it("keeps the preferences when the window is wide enough", () => {
    expect(fitWidths(prefs(), 1600)).toEqual(DEFAULT_PREFS.widths);
  });
  it("shrinks list, then right, then left so the detail pane keeps its minimum", () => {
    const narrow = 224 + 340 + 380 + DETAIL_MIN - 100; // 缺 100px
    // 邮件列表先让到下限（-80），剩下的 20px 由右栏承担
    expect(fitWidths(prefs(), narrow)).toEqual({ left: 224, list: LIMITS.list.min, right: 360 });
    const tiny = fitWidths(prefs(), 900);
    expect(tiny.list).toBe(LIMITS.list.min);
    expect(tiny.right).toBe(LIMITS.right.min);
    expect(tiny.left).toBeGreaterThanOrEqual(LIMITS.left.min);
  });
  it("does not count a collapsed column against the budget", () => {
    const widths = fitWidths(prefs({}, { right: true }), 224 + 340 + DETAIL_MIN);
    expect(widths.list).toBe(340);
    expect(widths.left).toBe(224);
  });
});

describe("resizeColumn", () => {
  it("clamps to the column limits", () => {
    expect(resizeColumn("left", 10, prefs(), 1600)).toBe(LIMITS.left.min);
    expect(resizeColumn("right", 5000, prefs(), 3000)).toBe(LIMITS.right.max);
  });
  it("never lets a column push the detail pane below its minimum", () => {
    const viewport = 1500;
    const max = maxWidthFor("list", prefs(), viewport);
    expect(max).toBe(viewport - DETAIL_MIN - 224 - 380);
    expect(resizeColumn("list", 9999, prefs(), viewport)).toBe(max);
  });
  it("gives the room of a collapsed column to the others", () => {
    expect(maxWidthFor("list", prefs({}, { left: true, right: true }), 1200)).toBe(LIMITS.list.max);
  });
});

describe("misc", () => {
  it("clampToLimits tolerates NaN", () => {
    expect(clampToLimits("list", NaN)).toBe(LIMITS.list.def);
  });
  it("collapsed bar is a slim fixed width", () => {
    expect(COLLAPSED_BAR).toBeLessThan(LIMITS.left.min);
  });
});
