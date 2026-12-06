"""账号与同步状态。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from backend.db.util import from_db_time, new_id, to_db_time, utcnow
from backend.schemas import Account, AccountProvider, ApiError, ErrorCode, SyncState, SyncStatus

_SELECT = """
SELECT a.*,
       (SELECT COUNT(*) FROM emails e WHERE e.account_id = a.id) AS email_count,
       (SELECT COUNT(*) FROM emails e WHERE e.account_id = a.id AND e.is_read = 0) AS unread_count
FROM accounts a
"""


def _to_model(row: sqlite3.Row) -> Account:
    return Account(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        provider=row["provider"],
        imap_host=row["imap_host"],
        imap_port=row["imap_port"],
        use_ssl=bool(row["use_ssl"]),
        username=row["username"],
        is_demo=bool(row["is_demo"]),
        created_at=from_db_time(row["created_at"]),
        last_synced_at=from_db_time(row["last_synced_at"]),
        sync_state=row["sync_state"],
        email_count=row["email_count"],
        unread_count=row["unread_count"],
    )


def _not_found(account_id: str) -> ApiError:
    return ApiError(ErrorCode.ACCOUNT_NOT_FOUND, "账号不存在", {"account_id": account_id})


def create_account(
    conn: sqlite3.Connection,
    *,
    email: str,
    display_name: str,
    provider: AccountProvider,
    imap_host: Optional[str],
    imap_port: Optional[int],
    use_ssl: bool = True,
    username: str,
    secret_blob: Optional[bytes] = None,
    is_demo: bool = False,
    account_id: Optional[str] = None,
    created_at: Optional[datetime] = None,
) -> Account:
    account_id = account_id or new_id("acc")
    try:
        conn.execute(
            """INSERT INTO accounts (id, email, display_name, provider, imap_host, imap_port,
                                     use_ssl, username, secret_blob, is_demo, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (account_id, email, display_name, provider.value, imap_host, imap_port, int(use_ssl),
             username, secret_blob, int(is_demo), to_db_time(created_at or utcnow())),
        )
    except sqlite3.IntegrityError as exc:
        if "accounts.email" in str(exc):
            raise ApiError(ErrorCode.ACCOUNT_ALREADY_EXISTS, "该邮箱地址已添加", {"email": email}) from exc
        raise
    return get_account(conn, account_id)


def get_account(conn: sqlite3.Connection, account_id: str) -> Account:
    row = conn.execute(_SELECT + " WHERE a.id = ?", (account_id,)).fetchone()
    if row is None:
        raise _not_found(account_id)
    return _to_model(row)


def get_account_row(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row:
    """内部使用：包含 secret_blob，不得进入任何响应。"""
    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if row is None:
        raise _not_found(account_id)
    return row


def find_account_by_email(conn: sqlite3.Connection, email: str) -> Optional[Account]:
    row = conn.execute(_SELECT + " WHERE a.email = ?", (email,)).fetchone()
    return _to_model(row) if row else None


def list_accounts(conn: sqlite3.Connection) -> list[Account]:
    return [_to_model(r) for r in conn.execute(_SELECT + " ORDER BY a.created_at, a.id")]


def update_account(conn: sqlite3.Connection, account_id: str, *, display_name: str) -> Account:
    get_account_row(conn, account_id)
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (display_name, account_id))
    return get_account(conn, account_id)


def delete_account(conn: sqlite3.Connection, account_id: str) -> None:
    if conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,)).rowcount == 0:
        raise _not_found(account_id)


def begin_sync(conn: sqlite3.Connection, account_id: str) -> None:
    conn.execute(
        """UPDATE accounts SET sync_state = 'running', sync_fetched = 0, sync_new = 0,
               sync_started_at = ?, sync_finished_at = NULL, sync_error = NULL
           WHERE id = ?""",
        (to_db_time(utcnow()), account_id),
    )


def update_sync_progress(conn: sqlite3.Connection, account_id: str, fetched: int, new: int) -> None:
    conn.execute("UPDATE accounts SET sync_fetched = ?, sync_new = ? WHERE id = ?", (fetched, new, account_id))


def finish_sync(conn: sqlite3.Connection, account_id: str, state: SyncState, error: Optional[str] = None) -> None:
    now = to_db_time(utcnow())
    conn.execute(
        """UPDATE accounts SET sync_state = ?, sync_error = ?, sync_finished_at = ?,
               last_synced_at = CASE WHEN ? = 'succeeded' THEN ? ELSE last_synced_at END
           WHERE id = ?""",
        (state.value, error, now, state.value, now, account_id),
    )


def get_sync_status(conn: sqlite3.Connection, account_id: str) -> SyncStatus:
    row = get_account_row(conn, account_id)
    return SyncStatus(
        account_id=account_id,
        state=row["sync_state"],
        fetched=row["sync_fetched"],
        new=row["sync_new"],
        started_at=from_db_time(row["sync_started_at"]),
        finished_at=from_db_time(row["sync_finished_at"]),
        error=row["sync_error"],
    )
