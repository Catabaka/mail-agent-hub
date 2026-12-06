"""演示模式：导入 20 封 .eml、一键重置（SPEC §10）。

演示数据只写入 ``DATA_DIR\\demo``；本模块任何删除操作都限定在该目录内，
且不跟随符号链接或目录联接。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, Field

from backend.db import accounts, approvals, connect, emails, paths, use_workspace
from backend.mail.hooks import run_post_ingest_hook
from backend.mail.ingest import store_email
from backend.mail.parser import ParsedEmail, parse_bytes
from backend.mail.providers import IMAP_PORT, resolve_imap
from backend.schemas import (
    DEMO_EMAIL_COUNT,
    AccountProvider,
    AIExtraction,
    ApiError,
    DemoImportResponse,
    DemoResetResponse,
    DemoStatus,
    ErrorCode,
    Workspace,
)

FIXTURES_DIR = paths.APP_ROOT / "fixtures" / "demo"
_PLACEHOLDER = re.compile(r"\{\{D([+-])(\d{1,3})\}\}")
_FILE_NAME = re.compile(r"^(\d{2})_[A-Za-z0-9_-]+\.eml$")
_WIPED_DIRS = ("attachments", "archive", "calendar", "drafts")
_TABLES = ("approvals", "chat_messages", "chat_sessions", "rules", "email_ai", "attachments", "emails", "accounts")
_lock = threading.RLock()


class _ManifestAccount(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9]+$")
    email: str
    display_name: str
    provider: AccountProvider


class _ManifestEmail(BaseModel):
    file: str
    account: str
    date_offset_hours: float = Field(le=0)
    is_read: bool = False
    expected: dict


class _Manifest(BaseModel):
    accounts: list[_ManifestAccount]
    emails: list[_ManifestEmail]


@dataclass
class _Prepared:
    number: str
    account_key: str
    parsed: ParsedEmail
    date: datetime
    is_read: bool
    fixture_ai_json: str


def render(text: str, today) -> str:
    """把 {{D+N}} / {{D-N}} 替换为相对导入日的日期。"""

    def replace(match: re.Match) -> str:
        days = int(match.group(2)) * (1 if match.group(1) == "+" else -1)
        return (today + timedelta(days=days)).isoformat()

    return _PLACEHOLDER.sub(replace, text)


def _prepare(fixtures_dir: Path, now: Optional[datetime]) -> tuple[list[_ManifestAccount], list[_Prepared]]:
    """读取并校验全部夹具。任何问题都在改动数据之前报错。"""
    now = (now or datetime.now()).astimezone().replace(microsecond=0)
    today = now.date()
    try:
        manifest = _Manifest.model_validate_json((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
        if len(manifest.emails) != DEMO_EMAIL_COUNT:
            raise ValueError(f"manifest 应包含 {DEMO_EMAIL_COUNT} 封邮件，实际 {len(manifest.emails)}")
        keys = {a.key for a in manifest.accounts}
        prepared = []
        for entry in manifest.emails:
            name = _FILE_NAME.match(entry.file)
            if not name or entry.account not in keys:
                raise ValueError(f"manifest 条目不合法: {entry.file}")
            parsed = parse_bytes((fixtures_dir / entry.file).read_bytes())
            parsed.subject = render(parsed.subject, today)
            parsed.body_text = render(parsed.body_text, today)
            parsed.body_html = render(parsed.body_html, today) if parsed.body_html else None
            expected = AIExtraction.model_validate_json(
                render(json.dumps(entry.expected, ensure_ascii=False), today)
            )
            prepared.append(
                _Prepared(
                    number=name.group(1),
                    account_key=entry.account,
                    parsed=parsed,
                    date=now + timedelta(hours=entry.date_offset_hours),
                    is_read=entry.is_read,
                    fixture_ai_json=expected.model_dump_json(),
                )
            )
        if len({p.number for p in prepared}) != len(prepared):
            raise ValueError("夹具编号重复")
    except (OSError, ValueError) as exc:  # pydantic.ValidationError 是 ValueError 的子类
        raise ApiError(
            ErrorCode.DEMO_FIXTURES_MISSING, "演示邮件缺失或损坏", {"reason": str(exc)[:500]}
        ) from exc
    return manifest.accounts, prepared


def _load(demo_accounts: list[_ManifestAccount], prepared: list[_Prepared]) -> tuple[list[str], int, list[str]]:
    new_ids: list[str] = []
    skipped = 0
    account_ids: dict[str, str] = {}
    with use_workspace(Workspace.DEMO):
        with connect() as conn:
            for item in demo_accounts:
                existing = accounts.find_account_by_email(conn, item.email)
                if existing is None:
                    default_host = "imap." + item.email.rpartition("@")[2]
                    host, port = resolve_imap(item.provider, None, IMAP_PORT)
                    existing = accounts.create_account(
                        conn,
                        account_id=f"acc_demo_{item.key}",
                        email=item.email,
                        display_name=item.display_name,
                        provider=item.provider,
                        imap_host=host or default_host,
                        imap_port=port,
                        username=item.email,
                        is_demo=True,
                    )
                account_ids[item.key] = existing.id
        for item in prepared:
            with connect() as conn:
                email_id = store_email(
                    conn,
                    account_ids[item.account_key],
                    item.parsed,
                    date=item.date,
                    is_read=item.is_read,
                    email_id=f"eml_demo_{item.number}",
                    fixture_ai_json=item.fixture_ai_json,
                )
            if email_id:
                new_ids.append(email_id)
            else:
                skipped += 1
    return new_ids, skipped, list(account_ids.values())


def import_demo(fixtures_dir: Optional[Path] = None, now: Optional[datetime] = None) -> DemoImportResponse:
    """切换到演示工作区并导入；已导入的邮件跳过。"""
    demo_accounts, prepared = _prepare(fixtures_dir or FIXTURES_DIR, now)
    with _lock:
        paths.set_active_workspace(Workspace.DEMO)
        new_ids, skipped, account_ids = _load(demo_accounts, prepared)
        classification = run_post_ingest_hook(new_ids, Workspace.DEMO)
    return DemoImportResponse(
        workspace=Workspace.DEMO,
        imported=len(new_ids),
        skipped=skipped,
        account_ids=account_ids,
        classification=classification,
    )


def demo_status() -> DemoStatus:
    count = 0
    if paths.db_path(Workspace.DEMO).exists():
        with connect(Workspace.DEMO) as conn:
            count = emails.count_emails(conn)
    return DemoStatus(
        workspace=paths.stored_workspace(),
        imported_count=count,
        expected_count=DEMO_EMAIL_COUNT,
        data_dir=str(paths.data_dir()),
    )


def exit_demo() -> DemoStatus:
    paths.set_active_workspace(Workspace.LIVE)
    return demo_status()


# --- 重置 -------------------------------------------------------------------


def _is_link(path: Path) -> bool:
    """符号链接或 Windows 目录联接（重解析点）。"""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


def _retry(action: Callable[[], None], attempts: int = 10, delay: float = 0.1) -> bool:
    """Windows 上文件可能被短暂占用。成功返回 True。"""
    for _ in range(attempts):
        try:
            action()
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            time.sleep(delay)
    return False


def _in_use(path: Path) -> ApiError:
    return ApiError(ErrorCode.INTERNAL_ERROR, "演示文件被其他程序占用，请关闭后重试", {"path": str(path)})


def _remove_tree(path: Path) -> None:
    if _is_link(path):  # 只删链接本身，绝不进入目标
        try:
            os.rmdir(path)
        except OSError:
            os.unlink(path)
        return
    if path.is_dir():
        for entry in list(os.scandir(path)):
            _remove_tree(Path(entry.path))
        if not _retry(lambda: os.rmdir(path)):
            raise _in_use(path)
        return

    def unlink() -> None:
        try:
            os.unlink(path)
        except PermissionError:
            os.chmod(path, stat.S_IWRITE)  # 只读文件
            os.unlink(path)

    if not _retry(unlink):
        raise _in_use(path)


def _demo_root() -> Path:
    demo = paths.workspace_dir(Workspace.DEMO)
    live = paths.workspace_dir(Workspace.LIVE)
    if _is_link(demo) or (demo.exists() and live.exists() and os.path.samefile(demo, live)):
        raise ApiError(ErrorCode.INTERNAL_ERROR, "演示目录是链接或指向真实数据，已拒绝重置", {"path": str(demo)})
    return demo


def _counts() -> tuple[int, int]:
    if not paths.db_path(Workspace.DEMO).exists():
        return 0, 0
    try:
        with connect(Workspace.DEMO) as conn:
            return emails.count_emails(conn), approvals.count_approvals(conn)
    except sqlite3.DatabaseError:  # 损坏的演示库也应当能被重置
        return 0, 0


def _wipe(demo: Path) -> list[str]:
    removed: list[Path] = []
    database = demo / "mailagent.db"
    if database.exists():
        if _retry(database.unlink):
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = demo / (database.name + suffix)
                if not _retry(lambda p=sidecar: p.unlink()):
                    raise _in_use(sidecar)
        else:  # 仍有连接占着文件：改为清空全部表
            with connect(Workspace.DEMO) as conn:
                for table in _TABLES:
                    conn.execute(f"DELETE FROM {table}")
        removed.append(database)
    for name in _WIPED_DIRS:
        target = demo / name
        if target.exists() or _is_link(target):
            _remove_tree(target)
            removed.append(target)
    root = paths.data_dir()
    return [str(p.relative_to(root)) for p in removed]


def reset_demo(fixtures_dir: Optional[Path] = None, now: Optional[datetime] = None) -> DemoResetResponse:
    """清空演示工作区并重新导入；不切换当前工作区，不触碰 live。"""
    demo_accounts, prepared = _prepare(fixtures_dir or FIXTURES_DIR, now)
    with _lock:
        demo = _demo_root()
        deleted_emails, deleted_approvals = _counts()
        removed = _wipe(demo)
        new_ids, _, _ = _load(demo_accounts, prepared)
        run_post_ingest_hook(new_ids, Workspace.DEMO)
    return DemoResetResponse(
        workspace=paths.stored_workspace(),
        deleted_emails=deleted_emails,
        deleted_approvals=deleted_approvals,
        removed_paths=removed,
    )
