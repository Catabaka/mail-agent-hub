"""数据层。用法::

    from backend.db import connect, emails

    with connect() as conn:
        emails.list_emails(conn)
"""

from backend.db import accounts, ai, approvals, chat, dpapi, emails, rules
from backend.db.connection import connect, init_db
from backend.db.paths import (
    APP_ROOT,
    active_workspace,
    archive_dir,
    attachments_dir,
    calendar_dir,
    data_dir,
    db_path,
    drafts_dir,
    resolve_in_workspace,
    set_active_workspace,
    stored_workspace,
    use_workspace,
    workspace_dir,
)

__all__ = [
    "APP_ROOT",
    "accounts",
    "active_workspace",
    "ai",
    "approvals",
    "archive_dir",
    "attachments_dir",
    "calendar_dir",
    "chat",
    "connect",
    "data_dir",
    "db_path",
    "dpapi",
    "drafts_dir",
    "emails",
    "init_db",
    "resolve_in_workspace",
    "rules",
    "set_active_workspace",
    "stored_workspace",
    "use_workspace",
    "workspace_dir",
]
