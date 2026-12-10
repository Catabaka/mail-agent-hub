import { describe, expect, it } from "vitest";
import { shouldAutoOpenOnboarding } from "../store/layout";

describe("first launch onboarding gate", () => {
  it("waits for bootstrap and only opens for incomplete setup in a live workspace", () => {
    expect(shouldAutoOpenOnboarding(false, null, null, 0)).toBe(false);
    expect(shouldAutoOpenOnboarding(false, true, "live", 1)).toBe(false);
    expect(shouldAutoOpenOnboarding(false, false, "live", 1)).toBe(true);
    expect(shouldAutoOpenOnboarding(false, true, "live", 0)).toBe(true);
    expect(shouldAutoOpenOnboarding(false, true, "demo", 0)).toBe(false);
    expect(shouldAutoOpenOnboarding(true, false, "live", 0)).toBe(false);
  });
});
