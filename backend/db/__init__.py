"""数据层。用法::

    from backend.db import connect, emails

    with connect() as conn:
        emails.list_emails(conn)
"""

from backend.db import accounts, ai, approvals, chat, dpapi, emails, rules
from backend.db.connection import connect, init_db
from backend.db.paths import (
    APP_ROOT, active_workspace, data_dir, db_path, resolve_in_workspace, set_active_workspace,
    stored_workspace, use_workspace, workspace_dir,
)

__all__ = [
    "APP_ROOT", "accounts", "active_workspace", "ai", "approvals", "chat", "connect", "data_dir",
    "db_path", "dpapi", "emails", "init_db", "resolve_in_workspace", "rules",
    "set_active_workspace", "stored_workspace", "use_workspace", "workspace_dir",
]
