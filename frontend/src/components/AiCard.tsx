import { AlertTriangle, CalendarPlus, Link2, ListChecks, Reply, Wallet } from "lucide-react";
import type { AISource, EmailDetail } from "../api/types";
import { formatFull, formatMoney, hostOf } from "../lib/format";
import { ExtLink } from "../lib/markdown";
import { CategoryTag, DdlTag, UrgencyTag } from "./tags";
import { Badge } from "./ui";

const SOURCE_TEXT: Record<AISource, { label: string; title: string }> = {
  llm: { label: "LLM 抽取", title: "由已配置的大模型抽取" },
  heuristic: { label: "规则兜底", title: "未配置模型或模型调用失败，使用本地规则得出" },
  fixture: { label: "演示数据", title: "演示邮件自带的预置结果" },
  manual: { label: "手动修改", title: "你手动调整过分类" },
};

function Item({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 items-start gap-2">
      <span className="mt-0.5 text-ink-3">{icon}</span>
      <div className="min-w-0">
        <div className="text-[11px] text-ink-3">{label}</div>
        <div className="mt-0.5 text-[13px] text-ink">{children}</div>
      </div>
    </div>
  );
}

/** 详情顶部的 AI 结构化信息卡片：摘要 / DDL / 金额 / 关键链接。 */
export function AiCard({ email }: { email: EmailDetail }) {
  const ai = email.ai;

  if (!ai) {
    return (
      <div className="rounded-lg border border-dashed border-line-strong bg-panel px-3.5 py-3 text-xs text-ink-2">
        {email.ai_status === "failed" ? (
          <span className="flex items-start gap-2 text-danger">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <span>AI 分类失败：{email.ai_error ?? "未知原因"}。可点击上方「重新分类」重试。</span>
          </span>
        ) : (
          "这封邮件还没有 AI 结果。点击上方「重新分类」，或使用左栏「一键 AI 分类」。"
        )}
      </div>
    );
  }

  const source = email.ai_source ? SOURCE_TEXT[email.ai_source] : null;

  return (
    <div className="rounded-lg border border-line bg-panel">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3.5 py-2">
        <span className="mr-1 text-[11px] font-medium tracking-wide text-ink-3">AI 结构化信息</span>
        <CategoryTag category={ai.category} />
        <UrgencyTag urgency={ai.urgency} />
        {ai.needs_reply && (
          <Badge tone="info">
            <Reply className="size-3" />
            需要回复
          </Badge>
        )}
        <span className="flex-1" />
        {email.matched_rule_ids.length > 0 && (
          <Badge tone="neutral" title={`命中规则：${email.matched_rule_ids.join("、")}`}>
            <ListChecks className="size-3" />
            命中 {email.matched_rule_ids.length} 条规则
          </Badge>
        )}
        {source && (
          <span title={source.title}>
            <Badge tone={email.ai_source === "heuristic" ? "warn" : "neutral"}>{source.label}</Badge>
          </span>
        )}
      </div>
      <div className="space-y-3 px-3.5 py-3">
        <p className="text-[13.5px] font-medium leading-relaxed text-ink">{ai.summary}</p>
        {(ai.ddl || ai.amount) && (
          <div className="grid grid-cols-2 gap-x-6 gap-y-3">
            {ai.ddl && (
              <Item icon={<CalendarPlus className="size-3.5" />} label="截止 / 关键时间">
                <div className="tabular">{formatFull(ai.ddl)}</div>
                <div className="mt-1">
                  <DdlTag ddl={ai.ddl} />
                </div>
              </Item>
            )}
            {ai.amount && (
              <Item icon={<Wallet className="size-3.5" />} label="涉及金额">
                <span className="text-[15px] font-semibold tabular">{formatMoney(ai.amount)}</span>
              </Item>
            )}
          </div>
        )}
        {ai.action_links.length > 0 && (
          <Item icon={<Link2 className="size-3.5" />} label="关键链接">
            <ul className="space-y-1">
              {ai.action_links.map((link) => (
                <li key={link.url} className="flex min-w-0 items-baseline gap-2">
                  <ExtLink href={link.url}>{link.label}</ExtLink>
                  <span className="min-w-0 truncate text-[11px] text-ink-3" title={link.url}>
                    {hostOf(link.url)}
                  </span>
                </li>
              ))}
            </ul>
          </Item>
        )}
      </div>
    </div>
  );
}
