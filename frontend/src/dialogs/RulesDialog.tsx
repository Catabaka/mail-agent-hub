import { useEffect, useState } from "react";
import { Play, Sparkles, Trash2, Workflow } from "lucide-react";
import { api, errorMessage } from "../api/client";
import type { ParsedRule, Rule, RuleCondition, RuleField, RuleOperator, RuleParseResponse } from "../api/types";
import { cx } from "../lib/format";
import { useData } from "../store/data";
import { toast, useBusy, useUi } from "../store/ui";
import { Badge, Button, EmptyState, JsonBlock, Modal, Notice, Spinner, Switch, URGENCY_TEXT, useAction, useLoad } from "../components/ui";

const FIELD_LABEL: Record<RuleField, string> = { from: "发件人", to: "收件人", subject: "主题", body: "正文", attachment_name: "附件名", has_attachment: "是否有附件", account_id: "账号", amount: "金额" };

const OP_LABEL: Record<RuleOperator, string> = { contains: "包含", not_contains: "不包含", equals: "等于", starts_with: "开头是", ends_with: "结尾是", regex: "匹配正则", gt: "大于", gte: "不小于", lt: "小于", lte: "不大于" };

const EXAMPLES = ["主题里带“面试”、发件人含 hr 的邮件，归到求职实习并标为高紧急，帮我建一个日程提醒", "金额超过 500 的账单标为高紧急", "带附件的课程邮件帮我归档"];

const { ask, closeDialog } = useUi.getState();

export function conditionText(c: RuleCondition): string {
  const value = typeof c.value === "boolean" ? (c.value ? "是" : "否") : String(c.value);
  return `${FIELD_LABEL[c.field]} ${OP_LABEL[c.op]} ${c.field === "has_attachment" ? value : `“${value}”`}`;
}

function RuleSummary({ parsed }: { parsed: ParsedRule }) {
  const { overrides } = parsed;
  const effects = [
    overrides.category && `分类 → ${overrides.category}`,
    overrides.urgency && `紧急度 → ${URGENCY_TEXT[overrides.urgency]}`,
    overrides.needs_reply !== null && (overrides.needs_reply ? "标记为需要回复" : "标记为无需回复"),
  ].filter((e): e is string => Boolean(e));
  return (
    <div className="space-y-1.5 text-xs">
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-ink-3">当</span>
        {parsed.conditions.items.map((c, i) => (
          <span key={i} className="inline-flex items-center gap-1">
            {i > 0 && <span className="text-ink-3">{parsed.conditions.logic === "all" ? "且" : "或"}</span>}
            <Badge>{conditionText(c)}</Badge>
          </span>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-ink-3">则</span>
        {effects.map((e) => <Badge key={e} tone="info">{e}</Badge>)}
        {parsed.mcp_actions.map((a, i) => (
          <Badge key={i} tone="warn" title={a.reason}>提议动作 {a.server}.{a.tool}</Badge>
        ))}
      </div>
    </div>
  );
}

function Preview({ result, onSaved, onDiscard }: { result: RuleParseResponse; onSaved: () => void; onDiscard: () => void }) {
  const [name, setName] = useState(result.parsed.name);
  const [editJson, setEditJson] = useState(false);
  const [json, setJson] = useState(() => JSON.stringify(result.parsed, null, 2));
  const saving = useAction<boolean>();
  const llm = result.source === "llm";

  // JSON 模式下展示最后一次可解析的结果
  let shown: ParsedRule = { ...result.parsed, name };
  if (editJson) {
    try {
      shown = JSON.parse(json) as ParsedRule;
    } catch {
      // 保持原样
    }
  }

  const save = async () => {
    let parsed: ParsedRule = { ...result.parsed, name: name.trim() || result.parsed.name };
    if (editJson) {
      try {
        parsed = JSON.parse(json) as ParsedRule;
      } catch (e) {
        return saving.reset(`JSON 格式错误：${errorMessage(e)}`);
      }
    }
    const ok = await saving.run(async () => (await api.createRule({ natural_text: result.natural_text, parsed, enabled: true, priority: 100 }), true));
    if (!ok) return;
    toast.ok("规则已保存。新入库的邮件会自动应用；对现有邮件请点「应用到现有邮件」");
    onSaved();
  };

  return (
    <div className="ma-fade-in space-y-3 rounded-lg border border-line-strong bg-panel p-3.5">
      <div className="flex items-center gap-2">
        <span className="text-[11px] font-medium tracking-wide text-ink-3">解析预览</span>
        <Badge tone={llm ? "ok" : "warn"} title={llm ? "由大模型解析" : "未配置模型，使用本地模板解析（能力有限）"}>{llm ? "LLM 解析" : "本地规则解析"}</Badge>
      </div>
      {result.warnings.length > 0 && (
        <Notice tone="warn">
          <ul className="space-y-0.5">{result.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </Notice>
      )}
      <input className="field font-medium" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} aria-label="规则名称" disabled={editJson} />
      <RuleSummary parsed={shown} />
      {editJson && <textarea className="field h-56 resize-none whitespace-pre font-mono text-[12px] leading-[1.55]" value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} aria-label="规则 JSON" />}
      {!editJson && shown.mcp_actions.length > 0 && (
        <details className="text-xs text-ink-3">
          <summary className="cursor-pointer select-none">查看动作参数（含占位符）</summary>
          <JsonBlock value={shown.mcp_actions} className="mt-1.5 bg-surface" maxHeight={180} />
        </details>
      )}
      {saving.error && <Notice tone="danger">{saving.error}</Notice>}
      <div className="flex items-center justify-between">
        <Button size="sm" variant="ghost" onClick={() => setEditJson((v) => !v)}>{editJson ? "返回可视预览" : "编辑 JSON"}</Button>
        <div className="flex gap-2">
          <Button onClick={onDiscard}>放弃</Button>
          <Button variant="primary" busy={Boolean(saving.busy)} onClick={() => void save()}>保存规则</Button>
        </div>
      </div>
    </div>
  );
}

function RuleRow({ rule, onChanged }: { rule: Rule; onChanged: () => void }) {
  const updating = useAction<boolean>("更新规则失败");
  const removing = useAction<boolean>("删除失败");
  const busy = Boolean(updating.busy || removing.busy);
  const [priority, setPriority] = useState(String(rule.priority));
  useEffect(() => {
    setPriority(String(rule.priority));
  }, [rule.priority]);

  const patch = async (body: { enabled?: boolean; priority?: number }) => {
    if (await updating.run(async () => (await api.updateRule(rule.id, body), true))) onChanged();
    else setPriority(String(rule.priority));
  };

  const remove = async () => {
    if (!(await ask({ title: `删除规则「${rule.parsed.name}」？`, body: "已由该规则产生的审批记录会保留。", confirmLabel: "删除规则", danger: true }))) return;
    if (await removing.run(async () => (await api.deleteRule(rule.id), true))) onChanged();
  };

  const commitPriority = () => {
    const value = Number(priority);
    if (priority !== "" && value !== rule.priority && value <= 1000) void patch({ priority: value });
    else setPriority(String(rule.priority));
  };

  return (
    <div className={cx("rounded-lg border border-line bg-surface p-3", !rule.enabled && "opacity-60")}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium text-ink">{rule.parsed.name}</div>
          <div className="mt-0.5 line-clamp-2 text-xs text-ink-3">“{rule.natural_text}”</div>
        </div>
        <label className="flex shrink-0 items-center gap-1 text-[11px] text-ink-3" title="数字越小越先执行">
          优先级
          <input className="field h-6 w-14 px-1.5 py-0 text-center text-xs tabular" inputMode="numeric" value={priority} disabled={busy} onChange={(e) => setPriority(e.target.value.replace(/\D/g, ""))} onBlur={commitPriority} />
        </label>
        {busy && <Spinner className="mt-1 text-ink-3" />}
        <Switch checked={rule.enabled} disabled={busy} onChange={(enabled) => void patch({ enabled })} label={rule.enabled ? "停用规则" : "启用规则"} />
        <button type="button" aria-label="删除规则" title="删除规则" disabled={busy} onClick={() => void remove()} className="rounded p-1 text-ink-3 hover:bg-danger-soft hover:text-danger">
          <Trash2 className="size-3.5" />
        </button>
      </div>
      <div className="mt-2.5 border-t border-line pt-2.5">
        <RuleSummary parsed={rule.parsed} />
      </div>
    </div>
  );
}

/** 自然语言自动化规则：一句话 → 解析预览 → 保存；管理已有规则。 */
export default function RulesDialog() {
  const classifying = useBusy("classify");
  const rules = useLoad(async () => (await api.listRules()).items, []);
  const parsing = useAction<RuleParseResponse>();
  const [text, setText] = useState("");
  const list = rules.data;
  const refreshAutomation = () => void useData.getState().refreshAutomation();
  const changed = () => (void rules.reload(), refreshAutomation());

  const parse = () => {
    const natural = text.trim();
    if (natural) void parsing.run(() => api.parseRule({ natural_text: natural }));
  };

  const applyAll = async () => {
    const ok = await ask({ title: "把规则应用到现有邮件？", body: "将对当前范围内的全部邮件重新分类（含手动修改过的），分类时命中的规则会覆盖结果并生成待审批动作。", confirmLabel: "重新分类并应用" });
    if (!ok) return;
    closeDialog();
    await useData.getState().classifyAll(true);
  };

  return (
    <Modal title="自然语言规则" subtitle="用一句话描述自动化：命中条件时覆盖分类 / 紧急度，并提议 MCP 动作（动作仍需你审批）。" width={720} onClose={() => (refreshAutomation(), closeDialog())}>
      <div className="space-y-5">
        <div className="space-y-2">
          <textarea
            className="field min-h-16 resize-none leading-relaxed"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => (e.ctrlKey || e.metaKey) && e.key === "Enter" && parse()}
            maxLength={500}
            placeholder="例如：主题含“面试”的邮件标为高紧急，并帮我建日程提醒"
            aria-label="自然语言规则描述"
            autoFocus
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-ink-3">试试：</span>
              {EXAMPLES.map((example) => (
                <button key={example} type="button" onClick={() => setText(example)} className="max-w-[200px] truncate rounded border border-line-strong bg-surface px-2 py-0.5 text-xs text-ink-2 hover:bg-hover hover:text-ink" title={example}>
                  {example}
                </button>
              ))}
            </div>
            <Button variant="primary" busy={Boolean(parsing.busy)} disabled={!text.trim()} icon={<Sparkles className="size-3.5" />} onClick={parse} title="Ctrl+Enter">解析预览</Button>
          </div>
          {parsing.error && <Notice tone="danger">{parsing.error}</Notice>}
        </div>

        {parsing.value && <Preview result={parsing.value} onDiscard={() => parsing.reset()} onSaved={() => (parsing.reset(), setText(""), changed())} />}

        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-[11px] font-medium tracking-wide text-ink-3">已有规则{list ? `（${list.length}）` : ""}</h3>
            {list && list.length > 0 && <Button size="sm" busy={classifying} icon={<Play className="size-3.5" />} onClick={() => void applyAll()}>应用到现有邮件</Button>}
          </div>
          {rules.error && <Notice tone="danger">{rules.error}</Notice>}
          {!list && !rules.error && <Spinner className="m-2 text-ink-3" />}
          {list && list.length === 0 && <EmptyState icon={<Workflow className="size-6" />} title="还没有规则" hint="在上方用一句话描述，解析后保存即可。" />}
          {list?.map((rule) => <RuleRow key={rule.id} rule={rule} onChanged={changed} />)}
        </div>
      </div>
    </Modal>
  );
}
