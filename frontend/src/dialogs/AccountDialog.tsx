import { useState } from "react";
import type { AccountCreate, AccountProvider } from "../api/types";
import { useData } from "../store/data";
import { useBusy, useUi } from "../store/ui";
import { Button, Checkbox, Field, Modal, Notice, Segmented } from "../components/ui";

const HINTS: Record<AccountProvider, string> = {
  qq: "QQ 邮箱：在「设置 → 账号 → POP3/IMAP/SMTP」开启 IMAP 服务，使用生成的授权码，不是登录密码。",
  "163": "163 邮箱：在「设置 → POP3/SMTP/IMAP」开启 IMAP，使用客户端授权码，不是登录密码。",
  school: "学校邮箱：填写学校提供的 IMAP 服务器地址（常见端口 993）。",
  custom: "其他邮箱：填写 IMAP 服务器地址与端口，凭据按服务商要求（授权码或应用专用密码）。",
};

const INITIAL = { email: "", displayName: "", secret: "", host: "", port: "993", username: "", useSsl: true, verify: true };

/** 校验表单；返回错误文案，或可直接提交的请求体。 */
export function accountRequest(provider: AccountProvider, form: typeof INITIAL) {
  const needsHost = provider === "school" || provider === "custom";
  const host = form.host.trim();
  if (!/^[^@\s]+@[^@\s]+$/.test(form.email.trim())) return "请输入有效的邮箱地址";
  if (!form.secret) return "请输入授权码";
  if (needsHost && !host) return "请填写 IMAP 服务器地址";
  const port = form.port.trim() ? Number(form.port) : null;
  if (port !== null && (!Number.isInteger(port) || port < 1 || port > 65535)) return "端口号不合法";
  return {
    email: form.email.trim(),
    display_name: form.displayName.trim() || null,
    provider,
    auth_secret: form.secret,
    imap_host: needsHost || host ? host : null,
    imap_port: needsHost || host ? port : null,
    use_ssl: form.useSsl,
    username: form.username.trim() || null,
    verify_connection: form.verify,
  };
}

/** 添加邮箱账号：授权码只用于登录，加密保存在本机；同步是只读的，不会改动服务器上的邮件。 */
export function AccountForm({ onSubmit, busy, onboarding = false }: { onSubmit: (body: AccountCreate) => Promise<boolean>; busy: boolean; onboarding?: boolean }) {
  const [provider, setProvider] = useState<AccountProvider>("qq");
  const [form, setForm] = useState(INITIAL);
  const [error, setError] = useState<string | null>(null);
  const needsHost = provider === "school" || provider === "custom";
  const text = (key: "email" | "displayName" | "secret" | "host" | "port" | "username") => ({ value: form[key], onChange: (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value })) });
  const flag = (key: "useSsl" | "verify") => ({ checked: form[key], onChange: (value: boolean) => setForm((f) => ({ ...f, [key]: value })) });

  const submit = async () => {
    const body = accountRequest(provider, form);
    if (typeof body === "string") return setError(body);
    setError(null);
    if (busy) return;
    await onSubmit(body);
  };

  return (
      <form className="space-y-3.5" onSubmit={(e) => (e.preventDefault(), void submit())}>
        <Segmented
          value={provider}
          onChange={(value) => (setProvider(value), setError(null))}
          options={[
            { value: "qq", label: "QQ 邮箱" },
            { value: "163", label: "163 邮箱" },
            { value: "school", label: "学校邮箱" },
            { value: "custom", label: "其他 IMAP" },
          ]}
        />
        <Notice>{HINTS[provider]}</Notice>
        {onboarding && <><Notice tone="warn">请填写网页端生成的 IMAP 授权码，而非邮箱登录密码。</Notice><details className="rounded border border-line p-2 text-xs text-ink-2"><summary className="cursor-pointer">如何获取 QQ / 163 授权码</summary><p className="mt-2">{HINTS.qq}</p><p className="mt-1">{HINTS["163"]}</p></details></>}
        <div className="grid grid-cols-2 gap-3">
          <Field label="邮箱地址">
            <input className="field" type="email" {...text("email")} placeholder="name@qq.com" autoFocus autoComplete="off" />
          </Field>
          <Field label="显示名称（可选）">
            <input className="field" {...text("displayName")} placeholder="例如：我的 QQ 邮箱" maxLength={100} />
          </Field>
        </div>
        <Field label="授权码" hint="加密保存在本机（Windows DPAPI），只用于登录你的邮箱。">
          <input className="field font-mono text-[12.5px]" type="password" {...text("secret")} autoComplete="new-password" spellCheck={false} />
        </Field>
        {needsHost && (
          <>
            <div className="grid grid-cols-[1fr_96px] gap-3">
              <Field label="IMAP 服务器">
                <input className="field font-mono text-[12.5px]" {...text("host")} placeholder="imap.school.edu.cn" spellCheck={false} />
              </Field>
              <Field label="端口">
                <input className="field" inputMode="numeric" {...text("port")} />
              </Field>
            </div>
            <Field label="登录用户名（可选）" hint="留空则使用邮箱地址。">
              <input className="field" {...text("username")} autoComplete="off" />
            </Field>
          </>
        )}
        <div className="space-y-2 border-t border-line pt-3">
          <Checkbox {...flag("useSsl")}>使用 SSL/TLS 加密连接</Checkbox>
          <Checkbox {...flag("verify")}>
            添加前先试登录
            <span className="mt-0.5 block text-[11px] text-ink-3">失败则不保存，避免存入错误的授权码。</span>
          </Checkbox>
        </div>
        {error && <Notice tone="danger">{error}</Notice>}
        <Button variant="primary" busy={busy} onClick={() => void submit()}>{form.verify ? "验证并添加" : "添加"}</Button>
      </form>
  );
}

export default function AccountDialog() {
  const close = useUi((s) => s.closeDialog);
  const busy = useBusy("account-create");
  return (
    <Modal title="添加邮箱账号" subtitle="通过 IMAP 只读同步，不会修改、删除或移动服务器上的邮件。" width={520} onClose={close}>
      <AccountForm busy={busy} onSubmit={async (body) => {
            if (useData.getState().health?.workspace === "demo" && !await useData.getState().exitDemo()) return false;
        if (!await useData.getState().createAccount(body)) return false;
        close();
        return true;
      }} />
    </Modal>
  );
}
