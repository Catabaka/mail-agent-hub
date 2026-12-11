import { useState } from "react";
import type { AccountProvider } from "../api/types";
import { ExtLink } from "../lib/markdown";

/** 两个真实邮箱入口共用的教程；原生 details 支持键盘展开与收起。 */
export function AuthCodeGuide({ provider }: { provider: AccountProvider }) {
  const [open, setOpen] = useState(true);
  const qq = provider === "qq";
  const preset = qq || provider === "163";
  return (
    <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)} className="rounded-lg border border-accent/30 bg-accent/5 text-xs leading-relaxed text-ink-2">
      <summary className="cursor-pointer rounded-lg px-3 py-2.5 font-semibold text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">如何获取授权码？</summary>
      <div className="space-y-2.5 px-3 pb-3">
        {preset ? <>
          <p className="font-medium text-ink">{qq ? "QQ 邮箱" : "163 邮箱"} · 在电脑浏览器中操作</p>
          <ol className="list-decimal space-y-1.5 pl-5">
            <li>登录网页版 <ExtLink href={qq ? "https://mail.qq.com" : "https://mail.163.com"}>{qq ? "mail.qq.com（打开 QQ 邮箱）" : "mail.163.com（打开 163 邮箱）"}</ExtLink>。</li>
            <li>{qq ? "点击「设置 → 账号」（新版界面可能叫「账号与安全」）。" : "点击「设置 → POP3/SMTP/IMAP」。"}</li>
            <li>{qq ? "下滑找到「POP3/IMAP/SMTP/...服务」，开启「IMAP/SMTP 服务」，按提示完成短信验证。" : "开启「IMAP/SMTP 服务」，在「授权密码管理」中点击「新增授权密码」，按提示完成身份验证。"}</li>
            <li>复制生成的 <strong className="text-ink">16 位{qq ? "授权码" : "授权密码"}</strong>{qq ? "（仅显示一次，请妥善保存）" : "（以网页实际生成的内容为准）"}，粘贴到上方输入框。</li>
          </ol>
          <p>接收服务器：<code>{qq ? "imap.qq.com" : "imap.163.com"}</code>，SSL 端口 <strong>993</strong>，本应用会自动填写。授权码丢失或失效时，请回网页端重新生成。</p>
        </> : <>
          <p className="font-medium text-ink">{provider === "school" ? "学校邮箱" : "学校邮箱 / 自定义 IMAP"} · 先确认客户端设置</p>
          <ol className="list-decimal space-y-1.5 pl-5">
            <li>登录学校或服务商的网页版邮箱，进入「设置 → 客户端设置 / 安全设置」，开启 IMAP 服务。</li>
            <li>查找 IMAP 服务器地址，填入下方表单；常见 SSL 端口为 <strong>993</strong>。不要把网页版邮箱网址填成 IMAP 地址。</li>
            <li>若启用了安全登录，请生成「客户端专用密码 / 授权码」，不要填写统一身份认证密码；用户名按学校要求填写，通常为完整邮箱地址。</li>
          </ol>
          <p>找不到入口或提示无权限？请联系学校信息中心 / 邮箱管理员，确认是否开放 IMAP、是否需要校园网或 VPN。若仅支持 OAuth 登录，当前应用暂不能接入。</p>
        </>}
        <p className="rounded-md bg-warn-soft px-2.5 py-2 font-medium text-warn">请勿填写邮箱登录密码；复制授权码时注意不要带入首尾空格。本应用提交时会自动去除首尾空白。</p>
      </div>
    </details>
  );
}
