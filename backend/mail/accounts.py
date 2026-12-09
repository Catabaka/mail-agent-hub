"""账号增删（含凭证加密与连接校验）。"""

from __future__ import annotations

import shutil

from backend.db import accounts, active_workspace, connect, dpapi, paths
from backend.mail.imap_sync import is_syncing, open_mailbox
from backend.mail.providers import resolve_imap
from backend.schemas import Account, AccountCreate, ApiError, ErrorCode, Workspace

def add_account(payload: AccountCreate) -> Account:
    if active_workspace() == Workspace.DEMO:
        raise ApiError(ErrorCode.WORKSPACE_IS_DEMO, "演示模式下不能添加账号，请先退出演示")
    host, port = resolve_imap(payload.provider, payload.imap_host, payload.imap_port)
    username = payload.username or payload.email
    secret = payload.auth_secret.get_secret_value()
    with connect() as conn:
        if accounts.find_account_by_email(conn, payload.email):
            raise ApiError(ErrorCode.ACCOUNT_ALREADY_EXISTS, "该邮箱地址已添加", {"email": payload.email})
    if payload.verify_connection:
        with open_mailbox(host, port, payload.use_ssl, username, secret, payload.provider):
            pass
    with connect() as conn:
        return accounts.create_account(
            conn,
            email=payload.email,
            display_name=payload.display_name or payload.email,
            provider=payload.provider,
            imap_host=host,
            imap_port=port,
            use_ssl=payload.use_ssl,
            username=username,
            secret_blob=dpapi.protect(secret),
        )

def remove_account(account_id: str) -> None:
    """删除本地账号、邮件与附件；不触碰服务器上的邮件，已归档文件保留。"""
    with connect() as conn:
        accounts.get_account_row(conn, account_id)
    if is_syncing(account_id):
        raise ApiError(ErrorCode.SYNC_ALREADY_RUNNING, "账号正在同步，请稍后再删除", {"account_id": account_id})
    with connect() as conn:
        accounts.delete_account(conn, account_id)
    workspace = paths.workspace_dir()
    folder = workspace / "attachments" / account_id
    if folder.resolve() == workspace.resolve() / "attachments" / account_id:
        shutil.rmtree(folder, ignore_errors=True)
