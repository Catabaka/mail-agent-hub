import { useState } from "react";
import { ArrowLeft, ArrowRight, Brain, Mail, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { LLMSettingsUpdate } from "../api/types";
import { useData } from "../store/data";
import { completeOnboarding } from "../store/layout";
import { useBusy, useUi } from "../store/ui";
import { AccountForm } from "./AccountDialog";
import { Button, Field, Modal, Notice } from "../components/ui";

const HTTP_URL = /^https?:\/\/\S+$/i;

export default function OnboardingDialog() {
  const close = useUi((s) => s.closeDialog);

  const llmBaseUrl = useData((s) => s.llm?.base_url ?? null);
  const llmModel = useData((s) => s.llm?.model ?? null);
  const llmKeySet = useData((s) => s.llm?.api_key_set ?? false);
  const llmAttachmentText = useData((s) => s.llm?.send_attachment_text ?? false);

  const busy = useBusy("onboarding");
  const [step, setStep] = useState(1);
  const [baseUrl, setBaseUrl] = useState(llmBaseUrl ?? "https://api.deepseek.com/v1");
  const [model, setModel] = useState(llmModel ?? "deepseek-chat");
  const [apiKey, setApiKey] = useState("");
  const [testStatus, setTestStatus] = useState<{ ok: boolean; message: string } | null>(null);

  const finish = () => { completeOnboarding(); close(); };
  const testConnection = async () => {
    if (!HTTP_URL.test(baseUrl.trim()) || !model.trim()) return setTestStatus({ ok: false, message: "请填写有效的 Base URL 和模型名。" });
    try {
      useUi.getState().setBusy("onboarding", true);
      const result = await api.testLlmToolCalling({ base_url: baseUrl.trim(), api_key: apiKey.trim() || null, model: model.trim() });
      setTestStatus({ ok: true, message: result.tool_calls_supported ? "连接成功，模型支持工具调用。" : "连接成功，但该模型未返回工具调用。" });
    } catch (error) {
      setTestStatus({ ok: false, message: error instanceof Error ? `连接失败：${error.message}` : "连接失败，请检查地址、Key 和模型名称。" });
    } finally { useUi.getState().setBusy("onboarding", false); }
  };
  const saveAndContinue = async () => {
    if (baseUrl.trim() && !HTTP_URL.test(baseUrl.trim())) return setTestStatus({ ok: false, message: "Base URL 必须以 http:// 或 https:// 开头。" });
    const body: LLMSettingsUpdate = { base_url: baseUrl.trim() || null, model: model.trim() || null, api_key: apiKey.trim() || null, send_attachment_text: llmAttachmentText ?? false };
    useUi.getState().setBusy("onboarding", true);
    try {
      const llm = await api.putLlmSettings(body);
      useData.setState({ llm });
      await Promise.allSettled([useData.getState().refreshLlm(), useData.getState().refreshHealth()]);
      setStep(2);
    } catch (error) {
      setTestStatus({ ok: false, message: error instanceof Error ? `保存失败：${error.message}` : "保存失败。" });
    } finally { useUi.getState().setBusy("onboarding", false); }
  };
  const skipLlm = () => setStep(2);
  const importDemo = async () => {
    useUi.getState().setBusy("onboarding", true);
    try { if (await useData.getState().importDemo()) finish(); } finally { useUi.getState().setBusy("onboarding", false); }
  };
  const title = step === 1 ? "新手引导 · 配置 Agent 大脑" : "新手引导 · 选择工作区";
  return (
    <Modal title={title} subtitle={step === 1 ? "两步完成设置，也可以先跳过模型配置。" : "连接自己的邮箱，或导入演示邮件立即体验。"} width={640} onClose={() => { if (!busy) finish(); }}>
      <div className="mb-4 flex items-center gap-2 text-xs text-ink-3"><span className={step === 1 ? "font-semibold text-accent" : ""}>1 · 配置模型</span><span className="h-px flex-1 bg-line"/><span className={step === 2 ? "font-semibold text-accent" : ""}>2 · 选择工作区</span></div>
      {step === 1 ? <div className="space-y-3.5">
        <div className="flex items-start gap-3 rounded-lg border border-line bg-panel p-3"><Brain className="mt-0.5 size-5 text-accent"/><p className="text-xs leading-relaxed text-ink-2">配置兼容 OpenAI 协议的模型，Agent 将可使用自然语言理解邮件并调用工具；暂时没有 Key 也可使用本地规则。</p></div>
        <Field label="Base URL"><input className="field font-mono text-[12.5px]" disabled={busy} value={baseUrl} onChange={(e) => (setBaseUrl(e.target.value), setTestStatus(null))} placeholder="https://api.example.com/v1" spellCheck={false}/></Field>
        <Field label="模型名"><input className="field font-mono text-[12.5px]" disabled={busy} value={model} onChange={(e) => (setModel(e.target.value), setTestStatus(null))} placeholder="deepseek-chat" spellCheck={false}/></Field>
        <Field label="API Key" hint="仅保存在本机并加密；连接测试会实时使用填写的 Key。"><input className="field font-mono text-[12.5px]" type="password" autoComplete="off" disabled={busy} value={apiKey} onChange={(e) => (setApiKey(e.target.value), setTestStatus(null))} placeholder={llmKeySet ? "已配置 Key，留空沿用" : "填写 API Key"}/></Field>
        <Button size="sm" busy={busy} icon={<Sparkles className="size-3.5"/>} onClick={() => void testConnection()}>测试连接</Button>
        {testStatus && <Notice tone={testStatus.ok ? "ok" : "danger"}>{testStatus.message}</Notice>}
        <div className="flex flex-wrap justify-between gap-2 border-t border-line pt-3"><Button disabled={busy} onClick={skipLlm}>暂时跳过（使用本地规则兜底）</Button><Button variant="primary" busy={busy} icon={<ArrowRight className="size-3.5"/>} onClick={() => void saveAndContinue()}>保存并下一步</Button></div>
      </div> : <div className="space-y-4">
        <div className="rounded-lg border border-line bg-surface p-4"><div className="mb-3 flex items-center gap-2 font-medium text-ink"><Mail className="size-4 text-accent"/>接入我的真实邮箱</div><p className="mb-3 text-xs text-ink-3">添加后会切换到真实工作区并自动开始首次同步。</p><AccountForm onboarding busy={busy} onSubmit={async (body) => {
          useUi.getState().setBusy("onboarding", true);
          try {
            if (useData.getState().health?.workspace === "demo" && !await useData.getState().exitDemo()) return false;
            const account = await useData.getState().createAccount(body);
            if (!account) return false;
            await useData.getState().refreshHealth();
            finish();
            return true;
          } finally { useUi.getState().setBusy("onboarding", false); }
        }}/></div>
        <div className="rounded-lg border border-accent/40 bg-accent/5 p-4"><div className="mb-2 flex items-center gap-2 font-medium text-ink"><Sparkles className="size-4 text-accent"/>先体验演示模式（推荐赛场演示）</div><p className="mb-3 text-xs text-ink-3">一键导入 20 封仿真邮件并进入三栏主界面，随时可从顶部重置演示数据。</p><Button variant="primary" busy={busy} icon={<Sparkles className="size-3.5"/>} onClick={() => void importDemo()}>导入演示邮件并开始</Button></div>
        <div className="flex justify-between border-t border-line pt-3"><Button disabled={busy} icon={<ArrowLeft className="size-3.5"/>} onClick={() => setStep(1)}>返回上一步</Button><Button disabled={busy} onClick={finish}>完成</Button></div>
      </div>}
    </Modal>
  );
}
