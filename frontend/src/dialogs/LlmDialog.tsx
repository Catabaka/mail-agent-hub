import { useState } from "react";
import { KeyRound } from "lucide-react";
import { api, errorMessage } from "../api/client";
import { useData } from "../store/data";
import { toast, useUi } from "../store/ui";
import { Button, Checkbox, Field, Modal, Notice } from "../components/ui";

const PRESETS: Array<{ name: string; base_url: string; model: string }> = [
  { name: "OpenAI", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { name: "DeepSeek", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { name: "通义千问", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { name: "Ollama 本地", base_url: "http://127.0.0.1:11434/v1", model: "qwen2.5:7b" },
];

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
              }}
              className="rounded border border-line-strong bg-surface px-2 py-0.5 text-xs text-ink-2 hover:bg-hover hover:text-ink"
            >
              {preset.name}
            </button>
          ))}
        </div>
        <Field label="Base URL" hint="填到 /v1 为止，不要带 /chat/completions。">
          <input className="field font-mono text-[12.5px]" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.example.com/v1" spellCheck={false} autoFocus />
        </Field>
        <Field label="模型名称（model）">
          <input className="field font-mono text-[12.5px]" value={model} onChange={(e) => setModel(e.target.value)} placeholder="例如 gpt-4o-mini / deepseek-chat / qwen-plus" spellCheck={false} />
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
