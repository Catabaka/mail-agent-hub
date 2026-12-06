import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Bot, ChevronDown, Cpu, Download, Inbox, LogOut, Plug, Plus, RefreshCw, Sparkles, Trash2, Workflow } from "lucide-react";
import { CATEGORIES } from "../api/types";
import type { Account } from "../api/types";
import { cx } from "../lib/cx";
import { formatShort } from "../lib/format";
import { useData } from "../store/data";
import { useUi } from "../store/ui";
import { Spinner } from "./ui";
import { CategoryDot } from "./tags";

function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-1 mt-4 flex items-center justify-between px-2 first:mt-0">
      <span className="text-[11px] font-medium tracking-wide text-ink-3">{children}</span>
      {action}
    </div>
  );
}

function Row({
  active,
  onClick,
  icon,
  label,
  sub,
  right,
  title,
}: {
  active?: boolean;
  onClick: () => void;
  icon: ReactNode;
  label: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-current={active ? "true" : undefined}
      className={cx(
        "group flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors",
        active ? "bg-active text-ink" : "text-ink-2 hover:bg-hover hover:text-ink",
      )}
    >
      <span className="flex size-4 shrink-0 items-center justify-center">{icon}</span>
      <span className="min-w-0 flex-1">
        <span className={cx("block truncate text-[13px] leading-tight", active && "font-medium")}>{label}</span>
        {sub && <span className="block truncate text-[11px] leading-tight text-ink-3">{sub}</span>}
      </span>
      {right}
    </button>
  );
}

function Count({ total, unread, urgent }: { total: number; unread: number; urgent?: number }) {
  return (
    <span className="flex shrink-0 items-center gap-1.5 tabular">
      {urgent ? (
        <span className="rounded bg-danger-soft px-1 text-[10.5px] font-medium leading-4 text-danger" title={`${urgent} 封紧急邮件`}>
          急 {urgent}
        </span>
      ) : null}
      {unread > 0 ? (
        <span className="text-[11px] font-semibold text-ink" title={`${unread} 封未读`}>
          {unread}
        </span>
      ) : null}
      <span className="min-w-4 text-right text-[11px] text-ink-3" title={`共 ${total} 封`}>
        {total}
      </span>
    </span>
  );
}

const PROVIDER_LABEL: Record<Account["provider"], string> = { qq: "QQ", "163": "163", school: "校", custom: "IMAP" };

function AccountRow({ account }: { account: Account }) {
  const active = useData((s) => s.filter.accountId === account.id);
  const syncing = useData((s) => s.syncing[account.id]);
  const setFilter = useData((s) => s.setFilter);
  const syncAccount = useData((s) => s.syncAccount);
  const deleteAccount = useData((s) => s.deleteAccount);
  const ask = useUi((s) => s.ask);
  const running = Boolean(syncing) || account.sync_state === "running";

  const onDelete = async () => {
    const ok = await ask({
      title: `删除账号 ${account.email}？`,
      body: "将删除该账号在本机的邮件、附件文件、AI 结果与已保存的授权码；不会删除邮箱服务器上的任何邮件。",
      confirmLabel: "删除账号",
      danger: true,
    });
    if (ok) await deleteAccount(account.id);
  };

  return (
    <div className="group relative">
      <Row
        active={active}
        onClick={() => setFilter({ accountId: active ? null : account.id })}
        title={account.last_synced_at ? `最近同步：${formatShort(account.last_synced_at)}` : "尚未同步"}
        icon={
          <span className="flex size-4 items-center justify-center rounded bg-active text-[8.5px] font-semibold text-ink-2 group-hover:bg-line">
            {PROVIDER_LABEL[account.provider]}
          </span>
        }
        label={
          <span className="flex items-center gap-1.5">
            <span className="truncate">{account.display_name}</span>
            {account.sync_state === "failed" && !running && <span className="size-1.5 shrink-0 rounded-full bg-danger" title="上次同步失败" />}
          </span>
        }
        sub={account.email}
        right={
          <span className="flex shrink-0 items-center gap-1 group-hover:invisible">
            {running ? <Spinner className="text-ink-3" /> : null}
            {account.unread_count > 0 && <span className="text-[11px] font-semibold tabular text-ink">{account.unread_count}</span>}
          </span>
        }
      />
      {!account.is_demo && (
        <span className="absolute right-1 top-1/2 hidden -translate-y-1/2 items-center gap-0.5 group-hover:flex">
          <button
            type="button"
            title="同步最新邮件（只读，不改变服务器状态）"
            aria-label={`同步 ${account.email}`}
            disabled={running}
            onClick={() => void syncAccount(account.id)}
            className="rounded p-1 text-ink-3 hover:bg-line hover:text-ink disabled:opacity-50"
          >
            <RefreshCw className="size-3.5" />
          </button>
          <button
            type="button"
            title="删除账号"
            aria-label={`删除 ${account.email}`}
            onClick={() => void onDelete()}
            className="rounded p-1 text-ink-3 hover:bg-danger-soft hover:text-danger"
          >
            <Trash2 className="size-3.5" />
          </button>
        </span>
      )}
    </div>
  );
}

function ClassifyButton() {
  const busy = useUi((s) => s.busy["classify"] === true);
  const classifyAll = useData((s) => s.classifyAll);
  const ask = useUi((s) => s.ask);
  const [menu, setMenu] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menu) return;
    const close = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setMenu(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);

  const forceAll = async () => {
    setMenu(false);
    const ok = await ask({
      title: "强制重新分类？",
      body: "将对当前范围内的全部邮件重新分类，包括你手动修改过分类的邮件，原有结果会被覆盖。",
      confirmLabel: "强制重新分类",
    });
    if (ok) await classifyAll(true);
  };

  return (
    <div ref={box} className="relative flex">
      <button
        type="button"
        disabled={busy}
        onClick={() => void classifyAll(false)}
        className="inline-flex h-8 flex-1 items-center justify-center gap-1.5 rounded-l-md bg-accent px-3 text-[13px] font-medium text-white transition-colors hover:bg-accent-hover disabled:bg-ink-3"
      >
        {busy ? <Spinner /> : <Sparkles className="size-3.5" />}
        {busy ? "分类中…" : "一键 AI 分类"}
      </button>
      <button
        type="button"
        aria-label="更多分类选项"
        aria-expanded={menu}
        disabled={busy}
        onClick={() => setMenu((v) => !v)}
        className="inline-flex h-8 w-7 items-center justify-center rounded-r-md border-l border-white/20 bg-accent text-white transition-colors hover:bg-accent-hover disabled:bg-ink-3"
      >
        <ChevronDown className="size-3.5" />
      </button>
      {menu && (
        <div className="ma-fade-in absolute left-0 right-0 top-9 z-20 rounded-md border border-line bg-surface p-1 shadow-[0_6px_20px_rgba(0,0,0,0.10)]">
          <button type="button" onClick={() => void forceAll()} className="w-full rounded px-2 py-1.5 text-left text-xs text-ink hover:bg-hover">
            强制重新分类全部
            <span className="block text-[11px] text-ink-3">含手动修改的邮件</span>
          </button>
        </div>
      )}
    </div>
  );
}

export function Sidebar() {
  const accounts = useData((s) => s.accounts);
  const stats = useData((s) => s.stats);
  const filter = useData((s) => s.filter);
  const setFilter = useData((s) => s.setFilter);
  const automation = useData((s) => s.automation);
  const llm = useData((s) => s.llm);
  const workspace = useData((s) => s.health?.workspace);
  const importDemo = useData((s) => s.importDemo);
  const exitDemo = useData((s) => s.exitDemo);
  const openDialog = useUi((s) => s.openDialog);
  const importing = useUi((s) => s.busy["import"] === true);
  const exiting = useUi((s) => s.busy["exit-demo"] === true);
  const inDemo = workspace === "demo";

  const doImport = async () => {
    await importDemo();
  };

  return (
    <aside className="flex min-h-0 flex-col border-r border-line bg-panel">
      <div className="space-y-2 px-3 pb-3 pt-3">
        <button
          type="button"
          disabled={importing}
          onClick={() => void doImport()}
          className="inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-md border border-line-strong bg-surface text-[13px] font-medium text-ink transition-colors hover:bg-hover disabled:text-ink-3"
        >
          {importing ? <Spinner /> : <Download className="size-3.5" />}
          {importing ? "导入中…" : "导入演示邮件"}
        </button>
        <ClassifyButton />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        <SectionTitle
          action={
            <button
              type="button"
              title={inDemo ? "演示工作区内不能添加真实账号，请先回到真实邮箱" : "添加邮箱账号"}
              aria-label="添加邮箱账号"
              disabled={inDemo}
              onClick={() => openDialog("account")}
              className="rounded p-0.5 text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent"
            >
              <Plus className="size-3.5" />
            </button>
          }
        >
          邮箱账号
        </SectionTitle>
        <Row
          active={filter.accountId === null}
          onClick={() => setFilter({ accountId: null })}
          icon={<Inbox className="size-3.5" />}
          label="全部账号"
          right={<span className="text-[11px] tabular text-ink-3">{accounts.length}</span>}
        />
        {accounts.map((account) => (
          <AccountRow key={account.id} account={account} />
        ))}
        {accounts.length === 0 && (
          <div className="px-2 py-2 text-xs leading-relaxed text-ink-3">
            还没有邮箱账号。点击右上方 + 添加（QQ / 163 / 学校邮箱），或直接导入演示邮件体验。
          </div>
        )}
        {inDemo && (
          <button
            type="button"
            disabled={exiting}
            onClick={() => void exitDemo()}
            className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-60"
          >
            {exiting ? <Spinner /> : <LogOut className="size-3.5" />}
            退出演示，回到真实邮箱
          </button>
        )}

        <SectionTitle>AI 分类</SectionTitle>
        <Row
          active={filter.category === null}
          onClick={() => setFilter({ category: null })}
          icon={<Inbox className="size-3.5" />}
          label="全部邮件"
          right={stats ? <Count total={stats.total} unread={stats.unread} /> : null}
        />
        {CATEGORIES.map((category) => {
          const stat = stats?.items.find((item) => item.category === category);
          return (
            <Row
              key={category}
              active={filter.category === category}
              onClick={() => setFilter({ category: filter.category === category ? null : category })}
              icon={<CategoryDot category={category} className="size-2.5" />}
              label={category}
              right={stat ? <Count total={stat.total} unread={stat.unread} urgent={stat.high_urgency} /> : null}
            />
          );
        })}
        {stats && stats.unclassified > 0 && (
          <div className="px-2 pt-1 text-[11px] text-ink-3">另有 {stats.unclassified} 封待分类，点击上方「一键 AI 分类」</div>
        )}
      </div>

      <div className="border-t border-line px-2 py-2">
        <SectionTitle>自动化与模型</SectionTitle>
        <Row
          onClick={() => openDialog("rules")}
          icon={<Workflow className="size-3.5" />}
          label="自然语言规则"
          sub={automation.rulesTotal ? `${automation.rulesEnabled}/${automation.rulesTotal} 条已启用` : "用一句话创建自动化"}
        />
        <Row
          onClick={() => openDialog("mcp")}
          icon={<Plug className="size-3.5" />}
          label="MCP 插件配置"
          sub={automation.mcpTotal ? `${automation.mcpConnected}/${automation.mcpTotal} 个已连接` : "未加载"}
        />
        <Row
          onClick={() => openDialog("llm")}
          icon={<Cpu className="size-3.5" />}
          label="LLM 模型配置"
          sub={
            llm?.configured ? (
              <span className="inline-flex items-center gap-1">
                <Bot className="size-3" />
                {llm.model}
              </span>
            ) : (
              "未配置（使用规则兜底）"
            )
          }
          right={llm && !llm.configured ? <span className="size-1.5 shrink-0 rounded-full bg-warn" title="尚未配置模型" /> : null}
        />
      </div>
    </aside>
  );
}
