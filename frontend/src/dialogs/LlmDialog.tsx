import { useId, useMemo, useRef, useState } from "react";
import { Check, KeyRound, ListChecks, Wrench } from "lucide-react";
import { api, errorMessage } from "../api/client";
import type { LLMModel, LLMTestResult } from "../api/types";
import { cx } from "../lib/cx";
import { useData } from "../store/data";
import { toast, useUi } from "../store/ui";
import { Button, Checkbox, Field, Modal, Notice } from "../components/ui";

const PRESETS: Array<{ name: string; base_url: string; model: string }> = [
  { name: "OpenAI", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { name: "DeepSeek", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { name: "通义千问", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { name: "Ollama 本地", base_url: "http://127.0.0.1:11434/v1", model: "qwen2.5:7b" },
];

/** 「获取模型」的结果：可筛选的单选列表，点一下就把模型 ID 填进输入框。 */
function ModelPicker({ models, selected, onPick }: { models: LLMModel[]; selected: string; onPick: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? models.filter((m) => m.id.toLowerCase().includes(q)) : models;
  }, [models, query]);
  return (
    <div className="ma-fade-in mt-2 overflow-hidden rounded-md border border-line bg-surface">
      <div className="flex items-center gap-2 border-b border-line bg-panel px-2.5 py-1.5">
        <span className="text-[11px] text-ink-3">可用模型 {models.length} 个，点击选用</span>
        {models.length > 8 && (
          <input
            className="field ml-auto h-6 w-40 py-0 text-xs"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="筛选…"
            aria-label="筛选模型"
            spellCheck={false}
          />
        )}
      </div>
      <ul aria-label="可用模型" className="max-h-44 overflow-y-auto py-1">
        {shown.map((m) => {
          const active = m.id === selected;
          return (
            <li key={m.id}>
              <button
                type="button"
                aria-pressed={active}
                onClick={() => onPick(m.id)}
                className={cx("flex w-full items-center gap-2 px-2.5 py-1 text-left text-[12.5px] hover:bg-hover", active && "bg-active")}
              >
                <Check className={cx("size-3.5 shrink-0", active ? "text-ink" : "invisible")} />
                <span className="min-w-0 flex-1 truncate font-mono text-ink" title={m.id}>
                  {m.id}
                </span>
                {m.owned_by && <span className="max-w-[120px] shrink-0 truncate text-[11px] text-ink-3">{m.owned_by}</span>}
              </button>
            </li>
          );
        })}
        {shown.length === 0 && <li className="px-3 py-2 text-xs text-ink-3">没有匹配的模型</li>}
      </ul>
    </div>
  );
}

/** 大模型 API 设置：base_url / api_key / model 直接在界面填写并保存到本机。 */
export function LlmDialog() {
  const close = useUi((s) => s.closeDialog);
  const current = useData((s) => s.llm);
  const refreshLlm = useData((s) => s.refreshLlm);
  const refreshHealth = useData((s) => s.refreshHealth);

  const [baseUrl, setBaseUrl] = useState(current?.base_url ?? "");
  const [model, setModel] = useState(current?.model ?? "");
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [sendText, setSendText] = useState(current?.send_attachment_text ?? false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState<LLMModel[] | null>(null);
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const probe = useRef(0);
  const modelInputId = useId();
  const [check, setCheck] = useState<LLMTestResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const checkTicket = useRef(0);

  /** 地址、Key 或模型变了：之前的检测结果不再适用，作废它和还没返回的请求。 */
  const forgetCheck = () => {
    checkTicket.current += 1;
    setCheck(null);
    setCheckError(null);
    setChecking(false);
  };

  const runCheck = async () => {
    const url = baseUrl.trim();
    const name = model.trim();
    if (!/^https?:\/\/\S+$/i.test(url)) return setCheckError("请先填写以 http:// 或 https:// 开头的 Base URL。");
    if (!name) return setCheckError("请先填写模型名称，或点「获取模型」从列表里选一个。");
    const ticket = ++checkTicket.current;
    setChecking(true);
    setCheck(null);
    setCheckError(null);
    try {
      const result = await api.testLlmToolCalling({ base_url: url, api_key: clearKey ? null : apiKey.trim() || null, model: name });
      if (ticket !== checkTicket.current) return;
      setCheck(result);
      // 记在内存里：保存后若这个模型不支持，Agent 面板会提前提醒
      useData.setState({ toolCheck: { key: `${url}|${name}`, supported: result.tool_calls_supported } });
    } catch (e) {
      if (ticket !== checkTicket.current) return;
      setCheckError(errorMessage(e));
    } finally {
      if (ticket === checkTicket.current) setChecking(false);
    }
  };

  /** Base URL 换了（或套用预设）后，旧列表属于另一个服务商：作废它和还没返回的请求。 */
  const forgetModels = () => {
    probe.current += 1;
    setModels(null);
    setModelsError(null);
    setLoadingModels(false);
  };

  const fetchModels = async () => {
    const url = baseUrl.trim();
    if (!/^https?:\/\/\S+$/i.test(url)) return setModelsError("请先填写以 http:// 或 https:// 开头的 Base URL，例如 https://api.openai.com/v1");
    const ticket = ++probe.current;
    setLoadingModels(true);
    setModelsError(null);
    try {
      // 用输入框里当前的值（不必先保存）；Key 留空则由后端沿用已保存的 Key
      const { items } = await api.listLlmModels({ base_url: url, api_key: clearKey ? null : apiKey.trim() || null });
      if (ticket !== probe.current) return;
      setModels(items);
      if (items.length === 0) setModelsError("该服务没有返回任何模型，请手动填写模型名称。");
    } catch (e) {
      if (ticket !== probe.current) return;
      setModels(null);
      setModelsError(errorMessage(e));
    } finally {
      if (ticket === probe.current) setLoadingModels(false);
    }
  };

  const save = async () => {
    const url = baseUrl.trim();
    if (url && !/^https?:\/\/\S+$/i.test(url)) return setError("Base URL 必须以 http:// 或 https:// 开头，例如 https://api.openai.com/v1");
    setSaving(true);
    setError(null);
    try {
      const saved = await api.putLlmSettings({
        base_url: url || null,
        model: model.trim() || null,
        api_key: clearKey ? "" : apiKey.trim() || null,
        send_attachment_text: sendText,
      });
      useData.setState({ llm: saved });
      await Promise.allSettled([refreshLlm(), refreshHealth()]);
      toast.ok(saved.configured ? `模型已配置：${saved.model}` : "已保存；Base URL、模型、API Key 三项齐备后才会启用");
      close();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title="LLM 模型配置"
      subtitle="兼容 OpenAI Chat Completions 协议的任意服务。用于邮件抽取、自然语言规则解析与内置 Agent。"
      width={560}
      onClose={close}
      footer={
        <>
          <Button onClick={close}>取消</Button>
          <Button variant="primary" busy={saving} onClick={() => void save()}>
            保存
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {current?.source === "env" && (
          <Notice tone="warn">
            部分配置来自环境变量（<code className="font-mono">MAILAGENT_LLM_*</code>），环境变量优先于这里保存的值；若修改后没有生效，请检查环境变量。
          </Notice>
        )}
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-ink-3">快速填入：</span>
          {PRESETS.map((preset) => (
            <button
              key={preset.name}
              type="button"
              onClick={() => {
                setBaseUrl(preset.base_url);
                setModel(preset.model);
                forgetModels();
                forgetCheck();
              }}
              className="rounded border border-line-strong bg-surface px-2 py-0.5 text-xs text-ink-2 hover:bg-hover hover:text-ink"
            >
              {preset.name}
            </button>
          ))}
        </div>
        <Field label="Base URL" hint="填到 /v1 为止，不要带 /chat/completions。">
          <input
            className="field font-mono text-[12.5px]"
            value={baseUrl}
            onChange={(e) => {
              setBaseUrl(e.target.value);
              if (models || modelsError) forgetModels();
              forgetCheck();
            }}
            placeholder="https://api.example.com/v1"
            spellCheck={false}
            autoFocus
          />
        </Field>
        <Field
          label="API Key"
          hint={
            <span className="inline-flex items-center gap-1">
              <KeyRound className="size-3" />
              {current?.api_key_set ? "已保存一个 Key（不会回显）；留空表示保持不变。" : "尚未保存 Key。"} 保存到本机并用 Windows DPAPI 加密，不会出现在界面或日志里。
            </span>
          }
        >
          <input
            className="field font-mono text-[12.5px]"
            type="password"
            autoComplete="off"
            value={apiKey}
            onChange={(e) => {
              setApiKey(e.target.value);
              if (e.target.value) setClearKey(false);
              forgetCheck();
            }}
            disabled={clearKey}
            placeholder={current?.api_key_set ? "••••••••（留空保持不变）" : "sk-…"}
            spellCheck={false}
          />
        </Field>
        {current?.api_key_set && (
          <Checkbox
            checked={clearKey}
            onChange={(value) => {
              setClearKey(value);
              if (value) setApiKey("");
            }}
          >
            清除已保存的 API Key
          </Checkbox>
        )}
        <div>
          <label htmlFor={modelInputId} className="mb-1 block text-xs font-medium text-ink-2">
            模型名称（model）
          </label>
          <div className="flex items-center gap-2">
            <input
              id={modelInputId}
              className="field min-w-0 flex-1 font-mono text-[12.5px]"
              value={model}
              onChange={(e) => {
                setModel(e.target.value);
                forgetCheck();
              }}
              placeholder="例如 gpt-4o-mini / deepseek-chat / qwen-plus"
              spellCheck={false}
            />
            <Button
              busy={loadingModels}
              disabled={!baseUrl.trim()}
              icon={<ListChecks className="size-3.5" />}
              onClick={() => void fetchModels()}
              title={baseUrl.trim() ? "用上面填写的 Base URL 和 API Key 向服务商查询可用模型（不会保存设置）" : "先填写 Base URL"}
            >
              获取模型
            </Button>
          </div>
          {modelsError && (
            <Notice tone="warn" className="mt-2">
              {modelsError}
            </Notice>
          )}
          {models && models.length > 0 && (
            <ModelPicker
              models={models}
              selected={model.trim()}
              onPick={(id) => {
                setModel(id);
                forgetCheck();
              }}
            />
          )}
          <p className="mt-1 text-[11px] leading-snug text-ink-3">
            填好 Base URL 和 API Key 后点「获取模型」，从列表里直接选；服务商不提供列表时手动输入即可。Key 留空会沿用已保存的 Key（Base URL 没改时）。
          </p>
          <div className="mt-2.5 flex items-center gap-2">
            <Button
              size="sm"
              busy={checking}
              disabled={!baseUrl.trim() || !model.trim()}
              icon={<Wrench className="size-3.5" />}
              onClick={() => void runCheck()}
              title="让这个模型试着调用一次假工具，确认它支持函数调用（不会保存设置）"
            >
              {checking ? "检测中…" : "检测工具调用"}
            </Button>
            <span className="text-[11px] leading-snug text-ink-3">Agent 读邮件、用 MCP 都靠工具调用；个别中转端点的模型会忽略它。</span>
          </div>
          {check?.tool_calls_supported && (
            <Notice tone="ok" className="mt-2">
              <span className="font-mono">{check.model}</span> 支持工具调用（用时 {(check.latency_ms / 1000).toFixed(1)} 秒）：Agent 可以读邮件、调用 MCP 工具。
            </Notice>
          )}
          {check && !check.tool_calls_supported && (
            <Notice tone="warn" className="mt-2">
              <div>
                <span className="font-mono">{check.model}</span> 没有发起工具调用（用时 {(check.latency_ms / 1000).toFixed(1)} 秒）。选它的话，Agent 只能聊天，读不了邮件也用不了 MCP；邮件分类与规则解析不依赖工具调用，不受影响。建议换一个支持函数调用的模型，如 gpt-4o。
              </div>
              {check.reply_excerpt && <div className="mt-1 break-words text-[11.5px] opacity-80">它的回复：「{check.reply_excerpt}」</div>}
            </Notice>
          )}
          {checkError && (
            <Notice tone="danger" className="mt-2">
              检测失败：{checkError}
            </Notice>
          )}
        </div>
        <div className="border-t border-line pt-3">
          <Checkbox checked={sendText} onChange={setSendText}>
            允许把附件的提取文本一并发给模型
            <span className="mt-0.5 block text-[11px] text-ink-3">默认关闭：仅发送邮件正文与元数据，附件内容不离开本机。</span>
          </Checkbox>
        </div>
        {error && <Notice tone="danger">{error}</Notice>}
      </div>
    </Modal>
  );
}
