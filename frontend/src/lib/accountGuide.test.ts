// @vitest-environment happy-dom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { AccountForm, accountRequest } from "../dialogs/AccountDialog";
import OnboardingDialog from "../dialogs/OnboardingDialog";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let cleanup: (() => void) | undefined;
afterEach(() => { cleanup?.(); });

function mount(element: ReturnType<typeof createElement>) {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  act(() => root.render(element));
  cleanup = () => { act(() => root.unmount()); container.remove(); };
  return container;
}

function click(container: HTMLElement, text: string) {
  const button = [...container.querySelectorAll("button")].find((b) => b.textContent === text);
  expect(button).toBeTruthy();
  act(() => button!.click());
}

describe("authorization tutorial", () => {
  it("opens by default and follows all four provider selections", () => {
    const container = mount(createElement(AccountForm, { busy: false, onSubmit: async () => true }));
    expect(container.querySelector("details")?.open).toBe(true);
    expect(container.textContent).toContain("16 位授权码");
    expect(container.querySelector("a")?.getAttribute("href")).toBe("https://mail.qq.com");
    const details = container.querySelector("details")!;
    act(() => { details.open = false; details.dispatchEvent(new Event("toggle")); });
    expect(details.open).toBe(false);
    click(container, "163 邮箱");
    expect(container.querySelector("details")?.open).toBe(true);
    expect(container.querySelector("a")?.getAttribute("href")).toBe("https://mail.163.com");
    expect(container.textContent).toContain("新增授权密码");
    expect(container.textContent).not.toContain("账号与安全");
    for (const label of ["学校邮箱", "其他 IMAP"]) {
      click(container, label);
      expect(container.textContent).toContain("客户端专用密码 / 授权码");
      expect(container.textContent).toContain("统一身份认证密码");
      expect(container.textContent).toContain("993");
      expect(container.querySelector("a")).toBeNull();
    }
    expect(container.textContent).toContain("请勿填写邮箱登录密码");
  });

  it("also appears in onboarding step two", () => {
    const container = mount(createElement(OnboardingDialog));
    click(container, "暂时跳过（使用本地规则兜底）");
    expect(container.querySelector("summary")?.textContent).toBe("如何获取授权码？");
    click(container, "163 邮箱");
    expect(container.textContent).toContain("新增授权密码");
  });
});

describe("account credential normalization", () => {
  const form = { email: "me@example.com", displayName: "", secret: "", host: "imap.example.com", port: "993", username: "", useSsl: true, verify: true };
  it.each(["qq", "163", "school", "custom"] as const)("trims copied whitespace for %s without changing the inside", (provider) => {
    const result = accountRequest(provider, { ...form, secret: " \t\r\n　ab cd　\n " });
    expect(typeof result).toBe("object");
    if (typeof result !== "string") expect(result.auth_secret).toBe("ab cd");
  });
  it("rejects whitespace-only credentials before connecting", () => {
    expect(accountRequest("qq", { ...form, secret: " \n\t　" })).toBe("请输入授权码");
  });
});
