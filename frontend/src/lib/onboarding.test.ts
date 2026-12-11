// @vitest-environment happy-dom
import { act, createElement, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Health } from "../api/types";
import { useChat } from "../store/chat";
import { useData } from "../store/data";
import { hasCompletedOnboarding } from "../store/layout";
import { useUi } from "../store/ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const initialData = useData.getState();
const initialUi = useUi.getState();
let unmount: (() => void) | undefined;

afterEach(() => {
  unmount?.();
  unmount = undefined;
  localStorage.clear();
  useData.setState(initialData);
  useUi.setState(initialUi);
  vi.restoreAllMocks();
});

async function mount() {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  unmount = () => { act(() => root.unmount()); container.remove(); };
  await act(async () => { root.render(createElement(StrictMode, null, createElement(App))); });
  return container;
}

function click(container: HTMLElement, label: string) {
  const button = [...container.querySelectorAll("button")].find((element) => element.textContent === label);
  expect(button, label).toBeDefined();
  act(() => button!.click());
}

it("opens when the local backend is ready, then remembers completion across launches", async () => {
  useData.setState({ init: async () => {} });
  vi.spyOn(useChat.getState(), "loadSessions").mockResolvedValue(undefined);
  const container = await mount();
  expect(useUi.getState().dialog).toBeNull();

  const health: Health = { status: "ok", version: "0.1.0", contract_version: "1.5.0", workspace: "demo", llm_configured: true };
  await act(async () => { useData.setState({ health, online: true }); });
  expect(useUi.getState().dialog).toBe("onboarding");
  await act(async () => { await import("../dialogs/OnboardingDialog"); });
  expect(container.querySelector('[role="dialog"]')?.textContent).toContain("配置 Agent 大脑");

  click(container, "暂时跳过（使用本地规则兜底）");
  expect(container.querySelector("summary")?.textContent).toBe("如何获取授权码？");
  click(container, "完成");
  expect(hasCompletedOnboarding()).toBe(true);
  expect(useUi.getState().dialog).toBeNull();

  unmount?.();
  await mount();
  expect(useUi.getState().dialog).toBeNull();
});
