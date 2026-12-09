"""IMAP 增量同步（基于 imap-tools）。

只读：用 EXAMINE 打开文件夹并以 BODY.PEEK 拉取，不改变服务器端任何状态。
增量方式：先只取最新 ``limit`` 封的头部，按 Message-ID 与本地比对，仅下载本地没有的邮件。
这样即使服务器的 UIDVALIDITY 变化也不会漏收或重复。
"""

from __future__ import annotations

import imaplib
import logging
import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from imap_tools import AND, BaseMailBox, MailBox, MailBoxUnencrypted, MailMessageFlags
from imap_tools.errors import MailboxFolderSelectError, MailboxLoginError

from backend.db import accounts, active_workspace, connect, dpapi, use_workspace
from backend.db.connection import run_db
from backend.db.util import utcnow
from backend.mail.hooks import run_post_ingest_hook
from backend.mail.ingest import store_email
from backend.mail.parser import message_id_of, parse_message
from backend.mail.providers import needs_imap_id
from backend.schemas import AccountProvider, ApiError, ErrorCode, SyncRequest, SyncState, SyncStatus, Workspace

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30
HEADER_BATCH = 50
CLIENT_ID = '("name" "MailAgentHub" "version" "0.1.0")'

imaplib.Commands.setdefault("ID", ("AUTH", "SELECTED"))

_lock = threading.Lock()
_running: dict[tuple[Workspace, str], Optional[threading.Thread]] = {}

@contextmanager
def open_mailbox(
    host: str, port: int, use_ssl: bool, username: str, secret: str, provider: AccountProvider
) -> Iterator[BaseMailBox]:
    """登录后的邮箱连接；错误转换为契约错误码，且不携带凭证。"""
    details = {"host": host, "port": port}
    try:
        box = (MailBox if use_ssl else MailBoxUnencrypted)(host, port, timeout=TIMEOUT_SECONDS)
    except (OSError, imaplib.IMAP4.error) as exc:
        raise ApiError(ErrorCode.IMAP_CONNECTION_FAILED, "无法连接 IMAP 服务器", details) from exc
    try:
        try:
            box.login(username, secret, initial_folder=None)
        except MailboxLoginError:
            raise ApiError(ErrorCode.IMAP_AUTH_FAILED, "IMAP 登录失败，请检查账号和授权码", details) from None
        except (OSError, imaplib.IMAP4.error):
            raise ApiError(ErrorCode.IMAP_CONNECTION_FAILED, "IMAP 连接中断", details) from None
        if needs_imap_id(provider, host):
            box.client._simple_command("ID", CLIENT_ID)
        yield box
    finally:
        try:
            box.logout()
        except Exception:
            logger.debug("IMAP logout 失败", exc_info=True)

def _select_readonly(box: BaseMailBox, folder: str) -> None:
    try:
        box.folder.set(folder, readonly=True)
    except MailboxFolderSelectError:
        raise ApiError(ErrorCode.IMAP_CONNECTION_FAILED, f"无法打开文件夹 {folder}") from None

def _new_uids(box: BaseMailBox, account_id: str, uids: list[str]) -> list[str]:
    """从候选 UID 中挑出本地没有的邮件（只下载头部）。"""
    found: dict[str, str] = {}  # message_id -> uid
    for message in box.fetch(uid_list=uids, headers_only=True, mark_seen=False, bulk=HEADER_BATCH):
        if message.uid:
            found.setdefault(message_id_of(message.obj), message.uid)
    with connect() as conn:
        placeholders = ",".join("?" for _ in found)
        existing = {row[0] for row in conn.execute(
            f"SELECT message_id FROM emails WHERE account_id = ? AND message_id IN ({placeholders})",
            (account_id, *found),
        )}
    fresh = [uid for mid, uid in found.items() if mid not in existing]
    return sorted(fresh, key=int)

def _sync(account_id: str, request: SyncRequest) -> tuple[list[str], int, list[str]]:
    row = run_db(accounts.get_account_row, account_id)
    secret = dpapi.unprotect(row["secret_blob"])
    new_ids: list[str] = []
    problems: list[str] = []
    with open_mailbox(
        row["imap_host"], row["imap_port"], bool(row["use_ssl"]), row["username"], secret,
        AccountProvider(row["provider"]),
    ) as box:
        _select_readonly(box, request.folder)
        criteria = AND(date_gte=request.since) if request.since else "ALL"
        candidates = sorted(box.uids(criteria), key=int)[-request.limit:]
        fetched = len(candidates)
        if not candidates:
            return new_ids, fetched, problems
        wanted = _new_uids(box, account_id, candidates)
        run_db(accounts.update_sync_progress, account_id, fetched, 0)
        for uid in wanted:
            for message in box.fetch(uid_list=[uid], mark_seen=False):
                try:
                    parsed = parse_message(message.obj)
                    with connect() as conn:
                        email_id = store_email(
                            conn,
                            account_id,
                            parsed,
                            date=parsed.date or utcnow(),
                            folder=request.folder,
                            imap_uid=int(uid),
                            is_read=MailMessageFlags.SEEN in message.flags,
                        )
                        if email_id:
                            accounts.update_sync_progress(conn, account_id, fetched, len(new_ids) + 1)
                    if email_id:
                        new_ids.append(email_id)
                except Exception:
                    logger.exception("邮件入库失败 uid=%s", uid)
                    problems.append(uid)
    return new_ids, fetched, problems

def run_sync(account_id: str, request: SyncRequest, workspace: Workspace) -> SyncStatus:
    """同步执行一次同步（后台线程和测试共用）。工作区在整个过程中固定。"""
    with use_workspace(workspace):
        run_db(accounts.begin_sync, account_id)
        new_ids: list[str] = []
        try:
            new_ids, fetched, problems = _sync(account_id, request)
        except ApiError as exc:
            state, error = SyncState.FAILED, exc.message
        except Exception as exc:
            logger.exception("同步失败")
            state, error = SyncState.FAILED, f"同步失败: {type(exc).__name__}"
        else:
            state = SyncState.SUCCEEDED
            error = f"{len(problems)} 封邮件解析失败，已跳过" if problems else None
            run_db(accounts.update_sync_progress, account_id, fetched, len(new_ids))
        # 分类回调结束后才宣告完成，调用方看到 succeeded 时结果已就绪
        if new_ids:
            run_post_ingest_hook(new_ids, workspace)
        with connect() as conn:
            accounts.finish_sync(conn, account_id, state, error)
            return accounts.get_sync_status(conn, account_id)

def is_syncing(account_id: str, workspace: Optional[Workspace] = None) -> bool:
    with _lock:
        return (workspace or active_workspace(), account_id) in _running

def start_sync(account_id: str, request: Optional[SyncRequest] = None) -> SyncStatus:
    """触发后台同步，立即返回 running 状态。"""
    request = request or SyncRequest()
    workspace = active_workspace()
    key = (workspace, account_id)
    with connect(workspace) as conn:
        row = accounts.get_account_row(conn, account_id)
    if row["is_demo"]:
        raise ApiError(ErrorCode.DEMO_ACCOUNT_NOT_SYNCABLE, "演示账号不可同步", {"account_id": account_id})
    with _lock:
        if key in _running:
            raise ApiError(ErrorCode.SYNC_ALREADY_RUNNING, "该账号正在同步", {"account_id": account_id})
        _running[key] = None

    def worker() -> None:
        try:
            run_sync(account_id, request, workspace)
        finally:
            with _lock:
                _running.pop(key, None)

    try:
        with connect(workspace) as conn:
            accounts.begin_sync(conn, account_id)
            status = accounts.get_sync_status(conn, account_id)
        thread = threading.Thread(target=worker, name=f"sync-{account_id}", daemon=True)
        with _lock:
            _running[key] = thread
        thread.start()
    except Exception:
        with _lock:
            _running.pop(key, None)
        raise
    return status

def wait_for_sync(account_id: str, timeout: float = 60, workspace: Optional[Workspace] = None) -> None:
    with _lock:
        thread = _running.get((workspace or active_workspace(), account_id))
    if thread is not None:
        thread.join(timeout)

def get_sync_status(account_id: str) -> SyncStatus:
    with connect() as conn:
        status = accounts.get_sync_status(conn, account_id)
        if status.state == SyncState.RUNNING and not is_syncing(account_id):
            # 上次进程中途退出遗留的状态
            accounts.finish_sync(conn, account_id, SyncState.FAILED, "interrupted")
            status = accounts.get_sync_status(conn, account_id)
    return status
