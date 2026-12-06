import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronRight, Plug, RotateCcw, Wand2 } from "lucide-react";
import { ApiError, api, errorMessage } from "../api/client";
import type { McpConfig, McpServerStatus, McpServerState, McpTool } from "../api/types";
import { cx } from "../lib/cx";
import { useData } from "../store/data";
import { report, toast, useUi } from "../store/ui";
import { Badge, Button, EmptyState, JsonBlock, Modal, Notice, Segmented, Spinner, Switch } from "../components/ui";

const STATE_TEXT: Record<McpServerState, { label: string; tone: "ok" | "warn" | "neutral" | "danger" }> = {
  connected: { label: "已连接", tone: "ok" },
  connecting: { label: "连接中", tone: "warn" },
  disabled: { label: "已停用", tone: "neutral" },
  error: { label: "连接失败", tone: "danger" },
};

function ToolList({ server }: { server: string }) {
  const [tools, setTools] = useState<McpTool[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setTools(null);
    setError(null);
    api
      .listMcpTools(server)
      .then((r) => alive && setTools(r.items))
      .catch((e) => alive && setError(errorMessage(e)));
    return () => {
      alive = false;
    };
  }, [server]);

  if (error) return <Notice tone="danger">{error}</Notice>;
  if (!tools) return <Spinner className="m-2 text-ink-3" />;
  if (tools.length === 0) return <p className="px-1 py-2 text-xs text-ink-3">该 Server 没有暴露工具。</p>;
  return (
    <ul className="divide-y divide-line rounded-md border border-line bg-surface">
      {tools.map((tool) => (
        <li key={tool.name}>
          <button type="button" aria-expanded={open === tool.name} onClick={() => setOpen(open === tool.name ? null : tool.name)} className="flex w-full items-start gap-2 px-3 py-2 text-left hover:bg-hover">
            <ChevronRight className={cx("mt-0.5 size-3.5 shrink-0 text-ink-3 transition-transform", open === tool.name && "rotate-90")} />
            <span className="min-w-0 flex-1">
              <code className="font-mono text-[12.5px] font-semibold text-ink">{tool.name}</code>
              <span className="mt-0.5 block text-xs leading-snug text-ink-3">{tool.description || "（无描述）"}</span>
            </span>
            <Badge tone={tool.requires_approval ? "warn" : "ok"}>{tool.requires_approval ? "需审批" : "自动执行"}</Badge>
          </button>
          {open === tool.name && (
            <div className="border-t border-line bg-panel px-3 py-2">
              <div className="mb-1 text-[11px] text-ink-3">参数结构（input_schema）</div>
              <JsonBlock value={tool.input_schema} maxHeight={200} className="bg-surface" />
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function ServerRow({ server, expanded, onToggleExpand, onChanged }: { server: McpServerStatus; expanded: boolean; onToggleExpand: () => void; onChanged: (s: McpServerStatus) => void }) {
  const [busy, setBusy] = useState(false);
  const state = STATE_TEXT[server.state];
  const toggle = async (enabled: boolean) => {
    setBusy(true);
    try {
      onChanged(await api.toggleMcpServer(server.name, enabled));
    } catch (e) {
      report(e, "切换失败");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rounded-lg border border-line bg-surface">
      <div className="flex items-center gap-3 px-3 py-2.5">
        <button type="button" onClick={onToggleExpand} aria-expanded={expanded} className="flex min-w-0 flex-1 items-center gap-2 text-left" disabled={server.state !== "connected"} title={server.state === "connected" ? "展开查看工具" : "连接后才能查看工具"}>
          <ChevronRight className={cx("size-3.5 shrink-0 text-ink-3 transition-transform", expanded && "rotate-90", server.state !== "connected" && "opacity-30")} />
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-1.5">
              <code className="font-mono text-[13px] font-semibold text-ink">{server.name}</code>
              <Badge>{server.transport}</Badge>
              <Badge tone={state.tone}>{state.label}</Badge>
              {server.state === "connected" && <span className="text-[11px] text-ink-3">{server.tool_count} 个工具</span>}
            </span>
            {server.description && <span className="mt-0.5 block truncate text-xs text-ink-3">{server.description}</span>}
          </span>
        </button>
        {busy && <Spinner className="text-ink-3" />}
        <Switch checked={server.enabled} disabled={busy} onChange={(v) => void toggle(v)} label={server.enabled ? `停用 ${server.name}` : `启用 ${server.name}`} />
      </div>
      {server.error && server.state === "error" && (
        <div className="px-3 pb-2.5">
          <Notice tone="danger">{server.error}</Notice>
        </div>
      )}
      {expanded && server.state === "connected" && (
        <div className="border-t border-line bg-panel px-3 py-2.5">
          <ToolList server={server.name} />
        </div>
      )}
    </div>
  );
}

function configIssues(error: unknown): string[] {
  if (error instanceof ApiError && error.details && Array.isArray((error.details as { errors?: unknown }).errors)) {
    return ((error.details as { errors: Array<{ loc?: unknown[]; msg?: string }> }).errors ?? []).map((item) => `${(item.loc ?? []).join(" › ") || "（根）"}：${item.msg ?? ""}`);
  }
  return [];
}

function ConfigEditor({ onSaved }: { onSaved: () => void }) {
  const [saved, setSaved] = useState("");
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issues, setIssues] = useState<string[]>([]);
  const dirty = text !== saved;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const pretty = JSON.stringify(await api.getMcpConfig(), null, 2);
      setSaved(pretty);
      setText(pretty);
      setError(null);
      setIssues([]);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const format = () => {
    try {
      setText(JSON.stringify(JSON.parse(text), null, 2));
      setError(null);
    } catch (e) {
      setError(`JSON 格式错误：${errorMessage(e)}`);
    }
  };

  const save = async () => {
    let parsed: McpConfig;
    try {
      parsed = JSON.parse(text) as McpConfig;
    } catch (e) {
      setError(`JSON 格式错误：${errorMessage(e)}`);
      setIssues([]);
      return;
    }
    setSaving(true);
    setError(null);
    setIssues([]);
    try {
      const result = await api.putMcpConfig(parsed);
      const pretty = JSON.stringify(result, null, 2);
      setSaved(pretty);
      setText(pretty);
      toast.ok("MCP 配置已保存，正在按新配置重连");
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
      setIssues(configIssues(e));
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <Spinner className="m-3 text-ink-3" />;
  return (
    <div className="space-y-3">
      <p className="text-xs leading-relaxed text-ink-3">
        对应本机的 <code className="font-mono">mcp_config.json</code>。支持 <code className="font-mono">stdio</code> / <code className="font-mono">http</code> / <code className="font-mono">sse</code>；
        变量占位符（<code className="font-mono">${"{PYTHON}"}</code>、<code className="font-mono">${"{DATA_DIR}"}</code>、<code className="font-mono">${"{env:NAME}"}</code>）原样保存。校验失败不会改动原文件。
      </p>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        spellCheck={false}
        aria-label="mcp_config.json"
        className="field h-[340px] resize-none whitespace-pre font-mono text-[12px] leading-[1.55]"
      />
      {error && (
        <Notice tone="danger">
          <div>{error}</div>
          {issues.length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-4">
              {issues.slice(0, 8).map((issue) => (
                <li key={issue} className="break-all font-mono text-[11.5px]">
                  {issue}
                </li>
              ))}
            </ul>
          )}
        </Notice>
      )}
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          <Button size="sm" icon={<Wand2 className="size-3.5" />} onClick={format}>
            格式化
          </Button>
          <Button size="sm" icon={<RotateCcw className="size-3.5" />} disabled={!dirty} onClick={() => (setText(saved), setError(null), setIssues([]))}>
            还原
          </Button>
        </div>
        <Button variant="primary" busy={saving} disabled={!dirty} onClick={() => void save()}>
          保存并重连
        </Button>
      </div>
    </div>
  );
}

/** MCP Server 配置管理：开关、查看工具列表、编辑并保存 mcp_config.json。 */
export function McpDialog() {
  const close = useUi((s) => s.closeDialog);
  const refreshAutomation = useData((s) => s.refreshAutomation);
  const [tab, setTab] = useState<"servers" | "config">("servers");
  const [servers, setServers] = useState<McpServerStatus[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [configKey, setConfigKey] = useState(0);

  const load = useCallback(async () => {
    try {
      setServers((await api.listMcpServers()).items);
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // 有 Server 正在连接时轮询，直到稳定
  const connecting = useMemo(() => servers?.some((s) => s.state === "connecting") ?? false, [servers]);
  useEffect(() => {
    if (!connecting) return;
    const timer = window.setInterval(() => void load(), 1200);
    return () => window.clearInterval(timer);
  }, [connecting, load]);

  const onClose = () => {
    void refreshAutomation();
    close();
  };

  return (
    <Modal title="MCP 插件配置" subtitle="MCP Server 为 Agent 与自动化规则提供工具；会改变外部状态的工具默认需要你审批。" width={720} onClose={onClose}>
      <div className="space-y-4">
        <Segmented
          value={tab}
          onChange={(value) => {
            setTab(value);
            if (value === "config") setConfigKey((k) => k + 1);
          }}
          options={[
            { value: "servers", label: "服务器与工具" },
            { value: "config", label: "配置文件（JSON）" },
          ]}
        />
        {tab === "servers" ? (
          <div className="space-y-2.5">
            {error && <Notice tone="danger">{error}</Notice>}
            {!servers && !error && <Spinner className="m-3 text-ink-3" />}
            {servers && servers.length === 0 && <EmptyState icon={<Plug className="size-6" />} title="还没有配置任何 MCP Server" hint="切到「配置文件」页签添加。" />}
            {servers?.map((server) => (
              <ServerRow
                key={server.name}
                server={server}
                expanded={expanded === server.name}
                onToggleExpand={() => setExpanded(expanded === server.name ? null : server.name)}
                onChanged={(next) => {
                  setServers((list) => list?.map((s) => (s.name === next.name ? next : s)) ?? list);
                  void load();
                  void refreshAutomation();
                }}
              />
            ))}
          </div>
        ) : (
          <ConfigEditor
            key={configKey}
            onSaved={() => {
              void load();
              void refreshAutomation();
            }}
          />
        )}
      </div>
    </Modal>
  );
}
