"""邮件模块的 HTTP 接口（contracts/api.md #4–#18、#41–#45）。

错误以 ApiError 抛出，由应用层（backend/main.py）的异常处理器格式化。
"""

from datetime import datetime
from typing import Annotated, Optional
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from fastapi.responses import FileResponse

from backend.db import accounts as account_store
from backend.db import ai, connect, emails, resolve_in_workspace
from backend.mail import demo, drafts, imap_sync, smtp
from backend.mail.accounts import add_account, remove_account
from backend.mail.filenames import safe_filename
from backend.schemas import (
    Account,
    AccountCreate,
    AccountList,
    ApiError,
    CategoryStats,
    CategoryStatsQuery,
    DemoImportResponse,
    DemoResetResponse,
    DemoStatus,
    Draft,
    DraftCreate,
    DraftList,
    DraftListQuery,
    EmailDetail,
    EmailList,
    EmailListQuery,
    EmailUpdate,
    ErrorCode,
    SyncRequest,
    SyncStatus,
)

router = APIRouter(prefix="/api")


@router.get("/accounts", response_model=AccountList)
def get_accounts():
    with connect() as conn:
        return AccountList(items=account_store.list_accounts(conn))


@router.post("/accounts", response_model=Account, status_code=201)
def post_account(payload: AccountCreate):
    return add_account(payload)


@router.get("/accounts/{account_id}", response_model=Account)
def get_account(account_id: str):
    with connect() as conn:
        return account_store.get_account(conn, account_id)


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: str):
    remove_account(account_id)
    return Response(status_code=204)


@router.post("/accounts/{account_id}/sync", response_model=SyncStatus, status_code=202)
def post_sync(account_id: str, payload: Optional[SyncRequest] = None):
    return imap_sync.start_sync(account_id, payload)


@router.get("/accounts/{account_id}/sync", response_model=SyncStatus)
def get_sync(account_id: str):
    return imap_sync.get_sync_status(account_id)


@router.get("/emails", response_model=EmailList)
def get_emails(query: Annotated[EmailListQuery, Query()]):
    with connect() as conn:
        return emails.list_emails(conn, query)


@router.get("/emails/{email_id}", response_model=EmailDetail)
def get_email(email_id: str):
    with connect() as conn:
        return emails.get_email_detail(conn, email_id)


@router.patch("/emails/{email_id}", response_model=EmailDetail)
def patch_email(email_id: str, payload: EmailUpdate):
    with connect() as conn:  # 同一事务：任一部分失败则全部回滚
        if payload.is_read is not None:
            emails.set_read(conn, email_id, payload.is_read)
        if any(v is not None for v in (payload.category, payload.urgency, payload.needs_reply)):
            ai.override_ai_result(
                conn,
                email_id,
                category=payload.category,
                urgency=payload.urgency,
                needs_reply=payload.needs_reply,
            )
        return emails.get_email_detail(conn, email_id)


@router.get("/emails/{email_id}/attachments/{attachment_id}")
def get_attachment(email_id: str, attachment_id: str):
    with connect() as conn:
        row = emails.get_attachment_row(conn, email_id, attachment_id)
    missing = ApiError(ErrorCode.ATTACHMENT_NOT_FOUND, "附件文件丢失", {"attachment_id": attachment_id})
    try:
        path = resolve_in_workspace(row["rel_path"])
    except ValueError:
        raise missing from None
    if not path.is_file():
        raise missing
    download_name = quote(safe_filename(row["filename"], default="attachment"), safe="")
    return FileResponse(
        path,
        media_type=row["content_type"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{download_name}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/categories", response_model=CategoryStats)
def get_categories(query: Annotated[CategoryStatsQuery, Query()]):
    with connect() as conn:
        return emails.category_stats(conn, query.account_id)


def _draft(draft: drafts.Draft) -> Draft:
    created = draft.created_at
    if created is None or created.tzinfo is None:  # 草稿被其他程序改写过
        created = datetime.fromtimestamp(draft.path.stat().st_mtime).astimezone()
    return Draft(
        id=draft.id,
        account_id=draft.account_id,
        email_id=draft.email_id,
        to=draft.to,
        cc=draft.cc,
        subject=draft.subject,
        body=draft.body,
        created_at=created,
        sent=draft.sent,
        path=str(draft.path),
    )


def _draft_missing(draft_id: str) -> ApiError:
    return ApiError(ErrorCode.DRAFT_NOT_FOUND, "草稿不存在", {"draft_id": draft_id})


@router.get("/drafts", response_model=DraftList)
def get_drafts(query: Annotated[DraftListQuery, Query()]):
    return DraftList(items=[_draft(d) for d in drafts.list_drafts(sent=query.sent)])


@router.post("/drafts", response_model=Draft, status_code=201)
def post_draft(payload: DraftCreate):
    try:
        saved = drafts.save_reply_draft(
            payload.email_id, payload.body, subject=payload.subject, to=payload.to, cc=payload.cc
        )
    except drafts.DraftError as exc:
        error = {"loc": ["body"], "msg": str(exc), "type": "value_error"}
        raise ApiError(ErrorCode.VALIDATION_ERROR, str(exc), {"errors": [error]}) from None
    return _draft(saved)


@router.get("/drafts/{draft_id}", response_model=Draft)
def get_draft(draft_id: str):
    try:
        return _draft(drafts.load_draft(draft_id))
    except drafts.DraftNotFound:
        raise _draft_missing(draft_id) from None


@router.delete("/drafts/{draft_id}", status_code=204)
def delete_draft(draft_id: str):
    try:
        drafts.delete_draft(draft_id)
    except drafts.DraftNotFound:
        raise _draft_missing(draft_id) from None
    return Response(status_code=204)


@router.post("/drafts/{draft_id}/send", response_model=Draft)
def send_draft(draft_id: str):
    """只能由用户在界面上显式发起（SPEC §13）。"""
    try:
        return _draft(smtp.send_draft(draft_id))
    except drafts.DraftNotFound:
        raise _draft_missing(draft_id) from None
    except smtp.SendNotAllowed as exc:
        raise ApiError(ErrorCode.WORKSPACE_IS_DEMO, str(exc)) from None
    except smtp.DraftAlreadySent as exc:
        raise ApiError(ErrorCode.DRAFT_ALREADY_SENT, str(exc), {"draft_id": draft_id}) from None
    except smtp.MailSendError as exc:
        raise ApiError(ErrorCode.MAIL_SEND_FAILED, str(exc), {"draft_id": draft_id}) from None


@router.get("/demo/status", response_model=DemoStatus)
def get_demo_status():
    return demo.demo_status()


@router.post("/demo/import", response_model=DemoImportResponse)
def post_demo_import():
    return demo.import_demo()


@router.post("/demo/reset", response_model=DemoResetResponse)
def post_demo_reset():
    return demo.reset_demo()


@router.post("/demo/exit", response_model=DemoStatus)
def post_demo_exit():
    return demo.exit_demo()
