import { useState } from "react";
import type { AccountProvider } from "../api/types";
import { errorMessage } from "../api/client";
import { useData } from "../store/data";
import { useUi } from "../store/ui";
import { Button, Checkbox, Field, Modal, Notice, Segmented } from "../components/ui";

const HINTS: Record<AccountProvider, string> = {
  qq: "QQ 邮箱：在「设置 → 账号 → POP3/IMAP/SMTP」开启 IMAP 服务，使用生成的授权码，不是登录密码。",
  "163": "163 邮箱：在「设置 → POP3/SMTP/IMAP」开启 IMAP，使用客户端授权码，不是登录密码。",
  school: "学校邮箱：填写学校提供的 IMAP 服务器地址（常见端口 993）。",
  custom: "其他邮箱：填写 IMAP 服务器地址与端口，凭据按服务商要求（授权码或应用专用密码）。",
};

/** 添加邮箱账号：授权码只用于登录，加密保存在本机；同步是只读的，不会改动服务器上的邮件。 */
export function AccountDialog() {
  const close = useUi((s) => s.closeDialog);
  const createAccount = useData((s) => s.createAccount);
  const saving = useUi((s) => s.busy["account-create"] === true);

  const [provider, setProvider] = useState<AccountProvider>("qq");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [secret, setSecret] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("993");
  const [username, setUsername] = useState("");
  const [useSsl, setUseSsl] = useState(true);
  const [verify, setVerify] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const needsHost = provider === "school" || provider === "custom";

  const submit = async () => {
    if (!/^[^@\s]+@[^@\s]+$/.test(email.trim())) return setError("请输入有效的邮箱地址");
    if (!secret) return setError("请输入授权码");
    if (needsHost && !host.trim()) return setError("请填写 IMAP 服务器地址");
    const portNumber = port.trim() ? Number(port) : null;
    if (portNumber !== null && (!Number.isInteger(portNumber) || portNumber < 1 || portNumber > 65535)) return setError("端口号不合法");
    setError(null);
    try {
      const account = await createAccount({
        email: email.trim(),
        display_name: displayName.trim() || null,
        provider,
        auth_secret: secret,
        imap_host: needsHost || host.trim() ? host.trim() : null,
        imap_port: needsHost || host.trim() ? portNumber : null,
        use_ssl: useSsl,
        username: username.trim() || null,
        verify_connection: verify,
      });
      if (account) close();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <Modal
      title="添加邮箱账号"
      subtitle="通过 IMAP 只读同步，不会修改、删除或移动服务器上的邮件。"
      width={520}
      onClose={close}
      footer={
        <>
          <Button onClick={close}>取消</Button>
          <Button variant="primary" busy={saving} onClick={() => void submit()}>
            {verify ? "验证并添加" : "添加"}
          </Button>
        </>
      }
    >
      <form
        className="space-y-3.5"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Segmented
          value={provider}
          onChange={(value) => {
            setProvider(value);
            setError(null);
          }}
          options={[
            { value: "qq", label: "QQ 邮箱" },
            { value: "163", label: "163 邮箱" },
            { value: "school", label: "学校邮箱" },
            { value: "custom", label: "其他 IMAP" },
          ]}
        />
        <Notice>{HINTS[provider]}</Notice>
        <div className="grid grid-cols-2 gap-3">
          <Field label="邮箱地址">
            <input className="field" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@qq.com" autoFocus autoComplete="off" />
          </Field>
          <Field label="显示名称（可选）">
            <input className="field" value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="例如：我的 QQ 邮箱" maxLength={100} />
          </Field>
        </div>
        <Field label="授权码" hint="加密保存在本机（Windows DPAPI），只用于登录你的邮箱。">
          <input className="field font-mono text-[12.5px]" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="new-password" spellCheck={false} />
        </Field>
        {needsHost && (
          <div className="grid grid-cols-[1fr_96px] gap-3">
            <Field label="IMAP 服务器">
              <input className="field font-mono text-[12.5px]" value={host} onChange={(e) => setHost(e.target.value)} placeholder="imap.school.edu.cn" spellCheck={false} />
            </Field>
            <Field label="端口">
              <input className="field" inputMode="numeric" value={port} onChange={(e) => setPort(e.target.value)} />
            </Field>
          </div>
        )}
        {needsHost && (
          <Field label="登录用户名（可选）" hint="留空则使用邮箱地址。">
            <input className="field" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
          </Field>
        )}
        <div className="space-y-2 border-t border-line pt-3">
          <Checkbox checked={useSsl} onChange={setUseSsl}>
            使用 SSL/TLS 加密连接
          </Checkbox>
          <Checkbox checked={verify} onChange={setVerify}>
            添加前先试登录
            <span className="mt-0.5 block text-[11px] text-ink-3">失败则不保存，避免存入错误的授权码。</span>
          </Checkbox>
        </div>
        {error && <Notice tone="danger">{error}</Notice>}
        <button type="submit" className="hidden" />
      </form>
    </Modal>
  );
}
