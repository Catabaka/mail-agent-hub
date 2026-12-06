// 外部链接：桌面端经 pywebview 的 js_api 交给系统浏览器；网页端用 noopener 新标签页。

interface PywebviewBridge {
  api?: { open_external?: (url: string) => Promise<unknown> | unknown };
}

const SAFE_URL = /^(?:https?:\/\/|mailto:)\S+$/i;

export function isSafeExternalUrl(url: string): boolean {
  return SAFE_URL.test(url);
}

export function openExternal(url: string): void {
  if (!isSafeExternalUrl(url)) return;
  const bridge = (window as unknown as { pywebview?: PywebviewBridge }).pywebview;
  const open = bridge?.api?.open_external;
  if (typeof open === "function") {
    void Promise.resolve(open(url)).catch(() => undefined);
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}
