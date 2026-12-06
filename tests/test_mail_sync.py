"""数据库层、邮件解析、演示模式、IMAP/SMTP 与邮件接口。"""

from __future__ import annotations

import _winapi
import datetime as dt
import email
import hashlib
import itertools
import json
import socket
import sqlite3
import threading
from collections import Counter
from email import policy
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend import db
from backend.db import accounts, ai, approvals, chat, connect, dpapi, emails, rules
from backend.mail import demo, drafts, imap_sync, smtp
from backend.mail.accounts import add_account, remove_account
from backend.mail.filenames import safe_filename
from backend.mail.hooks import set_post_ingest_hook
from backend.mail.html_text import html_to_text
from backend.mail.parser import parse_bytes
from backend.mail.providers import SmtpSettings, resolve_smtp
from backend.mail.router import router
from backend.schemas import (
    APPROVAL_TRANSITIONS,
    AccountCreate,
    AccountProvider,
    AIExtraction,
    AISource,
    AIStatus,
    ApiError,
    ApprovalListQuery,
    ApprovalOrigin,
    ApprovalStatus,
    Category,
    CategoryStats,
    ChatRole,
    EmailAddress,
    EmailDetail,
    EmailList,
    EmailListQuery,
    ErrorCode,
    ParsedRule,
    SyncRequest,
    SyncState,
    TextEvent,
    ToolResultPayload,
    Urgency,
    Workspace,
)
from mcp_servers._common import safe_filename as server_safe_filename
from tests.conftest import classify_from_fixtures
from tests.fake_servers import FakeImap, FakeSmtp

FIXTURES = demo.FIXTURES_DIR
SECRET = "auth-code-Zx81QpL7"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def expect_error(code: ErrorCode, action) -> ApiError:
    with pytest.raises(ApiError) as caught:
        action()
    assert caught.value.code == code
    return caught.value


def make_account(conn, address="user@school.example", **overrides):
    values = dict(
        email=address, display_name="测试账号", provider=AccountProvider.SCHOOL,
        imap_host="imap.school.example", imap_port=993, username=address,
        secret_blob=dpapi.protect(SECRET),
    )
    values.update(overrides)
    return accounts.create_account(conn, **values)


def make_email(conn, account_id, email_id, subject="主题", body="正文", **overrides):
    values = dict(
        id=email_id, account_id=account_id, message_id=f"<{email_id}@t.example>",
        date=dt.datetime(2026, 12, 1, 9, tzinfo=dt.timezone.utc), subject=subject, body_text=body,
    )
    values.update(overrides)
    attachment = emails.NewAttachment(
        id=f"att_{email_id}", filename="a.txt", content_type="text/plain", size=1, rel_path=f"attachments/{email_id}"
    )
    assert emails.insert_email(conn, emails.NewEmail(**values), [attachment])


def extraction(**overrides) -> AIExtraction:
    values = dict(
        category="账单发票", summary="一句话摘要", urgency="medium", ddl="2026-12-20T18:00:00+08:00",
        action_links=[{"label": "支付", "url": "https://pay.example/x"}],
        amount={"value": 12.5, "currency": "CNY"}, needs_reply=False,
    )
    values.update(overrides)
    return AIExtraction.model_validate(values)


def snapshot(directory: Path) -> dict[str, str]:
    return {
        p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


# =========================================================================== 数据库层


def test_connection_uses_wal_foreign_keys_and_always_closes(data_root):
    with connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"accounts", "emails", "attachments", "email_ai", "rules", "approvals", "chat_sessions"} <= tables
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    db.init_db()  # 重复初始化无副作用
    (data_root / "live" / "mailagent.db").unlink()  # 没有残留句柄才能删掉


def test_transaction_rolls_back_on_error():
    with pytest.raises(RuntimeError):
        with connect() as conn:
            make_account(conn)
            raise RuntimeError("boom")
    with connect() as conn:
        assert accounts.list_accounts(conn) == []


def test_account_crud_cascade_and_encrypted_secret(data_root):
    with connect() as conn:
        account = make_account(conn)
        make_email(conn, account.id, "eml_a")
        ai.save_ai_result(conn, "eml_a", extraction(), AISource.LLM)
        assert accounts.get_account(conn, account.id).email_count == 1
        assert accounts.update_account(conn, account.id, display_name="新名字").display_name == "新名字"
        expect_error(ErrorCode.ACCOUNT_ALREADY_EXISTS, lambda: make_account(conn, "USER@school.example"))
        blob = accounts.get_account_row(conn, account.id)["secret_blob"]
    assert SECRET.encode() not in blob and dpapi.unprotect(blob) == SECRET
    assert SECRET.encode() not in (data_root / "live" / "mailagent.db").read_bytes()
    with connect() as conn:
        accounts.delete_account(conn, account.id)
        for table in ("emails", "attachments", "email_ai"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        expect_error(ErrorCode.ACCOUNT_NOT_FOUND, lambda: accounts.get_account(conn, account.id))


def test_email_queries_ai_results_and_stats():
    with connect() as conn:
        first = make_account(conn)
        second = make_account(conn, "other@school.example")
        make_email(conn, first.id, "eml_1", "100% 到账通知", "余额")
        make_email(conn, first.id, "eml_2", "1000 元账单", "请支付", is_read=True)
        make_email(conn, second.id, "eml_3", "课程作业", "作业说明")
        assert not emails.insert_email(  # 同一账号的同一 Message-ID 只入库一次
            conn,
            emails.NewEmail(id="eml_dup", account_id=first.id, message_id="<eml_1@t.example>",
                            date=dt.datetime.now(dt.timezone.utc)),
            [],
        )
        ai.save_ai_result(conn, "eml_1", extraction(urgency="high"), AISource.LLM, matched_rule_ids=["rule_x"])
        ai.save_ai_result(conn, "eml_3", extraction(category="学业科研", amount=None, needs_reply=True), AISource.HEURISTIC)

        def ids(**query):
            return sorted(i.id for i in emails.list_emails(conn, EmailListQuery(**query)).items)

        assert ids() == ["eml_1", "eml_2", "eml_3"]
        assert ids(account_id=first.id) == ["eml_1", "eml_2"]
        assert ids(category=Category.ACADEMIC) == ["eml_3"]
        assert ids(urgency=Urgency.HIGH) == ["eml_1"]
        assert ids(needs_reply=True) == ["eml_3"]
        assert ids(is_read=True) == ["eml_2"]
        assert ids(q="100%") == ["eml_1"]  # 通配符按字面匹配
        page = emails.list_emails(conn, EmailListQuery(page=2, page_size=2))
        assert (page.total, len(page.items)) == (3, 1)

        detail = emails.get_email_detail(conn, "eml_1")
        assert detail.ai_status == AIStatus.DONE and detail.ai.amount.value == 12.5
        assert detail.matched_rule_ids == ["rule_x"] and detail.ai_source == AISource.LLM
        assert emails.get_email_detail(conn, "eml_2").ai is None

        ai.override_ai_result(conn, "eml_1", category=Category.IMPORTANT)
        changed = emails.get_email_detail(conn, "eml_1")
        assert changed.ai.category == Category.IMPORTANT and changed.ai_source == AISource.MANUAL
        assert changed.ai.urgency == Urgency.HIGH
        expect_error(ErrorCode.EMAIL_NOT_CLASSIFIED,
                     lambda: ai.override_ai_result(conn, "eml_2", urgency=Urgency.LOW))
        ai.mark_ai_failed(conn, "eml_1", "超时")
        assert emails.get_email_detail(conn, "eml_1").ai_status == AIStatus.DONE
        ai.mark_ai_failed(conn, "eml_2", "超时")
        assert emails.get_email_detail(conn, "eml_2").ai_status == AIStatus.FAILED

        stats = emails.category_stats(conn)
        assert (stats.total, stats.unclassified) == (3, 1)
        assert [s.category for s in stats.items] == list(Category)
        expect_error(ErrorCode.EMAIL_NOT_FOUND, lambda: emails.get_email_detail(conn, "eml_missing"))


def test_rule_crud_and_execution_order():
    parsed = ParsedRule.model_validate(
        {"name": "n", "conditions": {"items": [{"field": "subject", "op": "contains", "value": "账单"}]},
         "overrides": {"urgency": "high"}}
    )
    with connect() as conn:
        low = rules.create_rule(conn, "后执行", parsed, priority=200)
        high = rules.create_rule(conn, "先执行", parsed, priority=10)
        assert [r.id for r in rules.list_rules(conn)] == [high.id, low.id]
        updated = rules.update_rule(conn, high.id, enabled=False)
        assert updated.enabled is False and updated.parsed == parsed
        assert [r.id for r in rules.list_rules(conn, enabled_only=True)] == [low.id]
        rules.delete_rule(conn, low.id)
        expect_error(ErrorCode.RULE_NOT_FOUND, lambda: rules.get_rule(conn, low.id))


_PATH_TO = {
    ApprovalStatus.PENDING: [],
    ApprovalStatus.APPROVED: [ApprovalStatus.APPROVED],
    ApprovalStatus.REJECTED: [ApprovalStatus.REJECTED],
    ApprovalStatus.EXECUTED: [ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED],
    ApprovalStatus.FAILED: [ApprovalStatus.APPROVED, ApprovalStatus.FAILED],
}


def new_approval(conn, **overrides):
    values = dict(origin=ApprovalOrigin.MANUAL, server="calendar_ics", tool="create_event", arguments={"title": "t"})
    values.update(overrides)
    return approvals.create_approval(conn, **values)


@pytest.mark.parametrize("source,target", list(itertools.product(ApprovalStatus, ApprovalStatus)))
def test_approval_state_machine_in_repository_and_schema(source, target):
    legal = target in APPROVAL_TRANSITIONS[source]
    with connect() as conn:
        ids = [new_approval(conn).id for _ in range(2)]
        for approval_id in ids:
            current = ApprovalStatus.PENDING
            for step in _PATH_TO[source]:
                approvals.transition(conn, approval_id, current, step)
                current = step
    through_repository, through_sql = ids

    def run_repository():
        with connect() as conn:
            return approvals.transition(conn, through_repository, source, target)

    def run_sql():
        with connect() as conn:  # 绕过仓储层，只靠 schema.sql 的触发器
            conn.execute("UPDATE approvals SET status = ? WHERE id = ?", (target.value, through_sql))

    if legal:
        assert run_repository().status == target
        run_sql()
    else:
        expect_error(ErrorCode.APPROVAL_INVALID_STATE, run_repository)
        with pytest.raises(sqlite3.IntegrityError, match="APPROVAL_INVALID_STATE"):
            run_sql()
        with connect() as conn:
            assert approvals.get_approval(conn, through_sql).status == source


def test_approval_records_dedupe_and_recovery():
    with connect() as conn:
        first = new_approval(conn, dedupe_key="rule:r:e:s.t")
        assert new_approval(conn, dedupe_key="rule:r:e:s.t") is None
        for statement in (
            "INSERT INTO approvals (id, status, origin, server, tool, arguments_json, created_at) "
            "VALUES ('x', 'executed', 'manual', 's', 't', '{}', 'now')",
            f"UPDATE approvals SET arguments_json = '{{}}' WHERE id = '{first.id}'",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="APPROVAL_INVALID_STATE"):
                conn.execute(statement)
        approved = approvals.approve(conn, first.id, note="可以")
        assert approved.decided_at and approved.note == "可以" and approved.executed_at is None
        done = approvals.mark_executed(conn, first.id, ToolResultPayload(text="ok", structured={"a": 1}))
        assert done.result.structured == {"a": 1} and done.executed_at
        stuck = new_approval(conn)
        approvals.approve(conn, stuck.id)
        waiting = new_approval(conn)
        assert approvals.fail_interrupted(conn) == 1
        assert approvals.get_approval(conn, stuck.id).error == "interrupted"
        assert approvals.get_approval(conn, waiting.id).status == ApprovalStatus.PENDING
        listing = approvals.list_approvals(conn, ApprovalListQuery(status=ApprovalStatus.EXECUTED))
        assert (listing.total, listing.pending_count) == (1, 1)
        expect_error(ErrorCode.APPROVAL_NOT_FOUND, lambda: approvals.approve(conn, "apr_missing"))


def test_concurrent_approval_succeeds_exactly_once():
    with connect() as conn:
        approval_id = new_approval(conn).id
    barrier = threading.Barrier(8)
    results: list[str] = []

    def attempt():
        barrier.wait()
        try:
            with connect() as conn:
                approvals.approve(conn, approval_id)
            results.append("ok")
        except ApiError as exc:
            results.append(exc.code.value)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert Counter(results) == {"ok": 1, "APPROVAL_INVALID_STATE": 7}


def test_chat_history_roundtrip_and_delete():
    with connect() as conn:
        session = chat.create_session(conn, "新对话")
        chat.add_message(conn, session.id, ChatRole.USER, "你好")
        chat.add_message(conn, session.id, ChatRole.ASSISTANT, "在",
                         events=[TextEvent(session_id=session.id, seq=0, delta="在")])
        approval = new_approval(conn, origin=ApprovalOrigin.AGENT, session_id=session.id)
        detail = chat.get_session_detail(conn, session.id)
        assert [m.role for m in detail.messages] == [ChatRole.USER, ChatRole.ASSISTANT]
        assert detail.messages[1].events[0].delta == "在"
        assert [s.id for s in chat.list_sessions(conn)] == [session.id]
        chat.delete_session(conn, session.id)
        assert conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0
        assert approvals.get_approval(conn, approval.id).session_id is None
        expect_error(ErrorCode.SESSION_NOT_FOUND, lambda: chat.get_session(conn, session.id))


# =========================================================================== 解析与文件名


def test_parser_handles_chinese_encodings_and_attachments():
    raw_gbk = parse_bytes(fixture_bytes("17_noise_otp.eml"))
    assert raw_gbk.subject == "【云门账号】登录验证码"
    assert raw_gbk.sender.name == "云门账号中心" and "482913" in raw_gbk.body_text

    lab = parse_bytes(fixture_bytes("06_acad_lab_report.eml"))
    assert lab.subject == "【操作系统】实验三报告提交提醒" and "进程调度" in lab.body_text
    assert lab.attachments[0].filename == "实验报告模板:OS-Lab3/初版?.docx"

    promo = parse_bytes(fixture_bytes("18_noise_promo.eml"))
    assert "全场满 300 减 50" in promo.body_text and "<table" in promo.body_html
    assert "预览占位" not in promo.body_text and "track()" not in promo.body_text
    assert "https://haowu-mall.example/sale?utm=mail" in promo.body_text


def test_parser_tolerates_unencoded_filenames_and_missing_headers():
    raw = (
        "From: 老系统 <old@t.example>\r\nSubject: 无编码附件\r\nMIME-Version: 1.0\r\n"
        'Content-Type: multipart/mixed; boundary="b"\r\n\r\n'
        "--b\r\nContent-Type: text/plain; charset=gb2312\r\n\r\n正文\r\n"
        '--b\r\nContent-Type: application/octet-stream; name="成绩单.xlsx"\r\n'
        'Content-Disposition: attachment; filename="成绩单.xlsx"\r\n\r\nDATA\r\n--b--\r\n'
    ).encode("gbk")
    parsed = parse_bytes(raw)
    assert parsed.attachments[0].filename == "成绩单.xlsx" and parsed.body_text == "正文"
    assert parsed.date is None
    assert parsed.message_id.endswith("@synthetic.mailagent>")
    assert parse_bytes(raw).message_id == parsed.message_id


def test_html_to_text_keeps_readable_content_only():
    text = html_to_text(
        "<head><style>p{}</style></head><p>A&amp;B</p><ul><li>一</li></ul>"
        '<a href="https://x.example/a">去看看</a><a href="javascript:x()">坏链接</a><script>bad()</script>'
    )
    assert text == "A&B\n\n- 一\n\n去看看 (https://x.example/a)坏链接"


@pytest.mark.parametrize(
    "unsafe",
    ["..\\..\\evil.exe", "../../etc/passwd", 'a<b>c:d"e|f?g*h.txt', "CON.txt", "lpt1", "报告. ", "...",
     "inv‮gpj.exe", "x" * 300 + ".pdf", "", "tab\tname\n.doc"],
)
def test_safe_filename_is_valid_on_windows(tmp_path, unsafe):
    name = safe_filename(unsafe)
    assert name == server_safe_filename(unsafe)  # MCP Server 内的实现保持一致
    assert 0 < len(name) <= 100
    assert not set(name) & set('<>:"/\\|?*\t\n‮')
    assert name not in (".", "..") and not name.endswith((" ", "."))
    assert name.split(".")[0].upper() not in {"CON", "LPT1"}
    (tmp_path / name).write_bytes(b"1")
    assert [p.name for p in tmp_path.iterdir()] == [name]


# =========================================================================== 演示模式


def test_demo_import_creates_twenty_realistic_emails(data_root):
    response = demo.import_demo()
    assert (response.imported, response.skipped, response.classification) == (20, 0, None)
    assert response.workspace == Workspace.DEMO and db.stored_workspace() == Workspace.DEMO
    assert len(response.account_ids) == 3
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    assert len(list(FIXTURES.glob("*.eml"))) == len(manifest["emails"]) == 20

    now = dt.datetime.now(dt.timezone.utc)
    with connect() as conn:
        listing = emails.list_emails(conn, EmailListQuery(page_size=100))
        details = [emails.get_email_detail(conn, item.id) for item in listing.items]
        expected = [
            AIExtraction.model_validate_json(row[0]) for row in conn.execute("SELECT fixture_ai_json FROM emails")
        ]
        attachment_rows = conn.execute("SELECT * FROM attachments").fetchall()
        assert all(a.is_demo for a in accounts.list_accounts(conn))
        assert all(accounts.get_account_row(conn, a)["secret_blob"] is None for a in response.account_ids)

    assert listing.total == 20 and all(d.ai_status == AIStatus.PENDING for d in details)
    for detail in details:
        assert detail.subject and detail.sender.name and len(detail.body_text) > 30
        assert "{{" not in detail.subject + detail.body_text + (detail.body_html or "")
        assert "�" not in detail.subject + detail.body_text + detail.sender.name
        assert dt.timedelta(0) <= now - detail.date < dt.timedelta(days=6)

    # SPEC §10.1 的内容要求
    assert Counter(e.category for e in expected) == {c: 4 for c in Category}
    assert sum(1 for d in details if d.attachments) >= 6
    assert sum(1 for a in attachment_rows if a["content_type"] == "application/pdf") >= 3
    assert sum(1 for e in expected if e.ddl) >= 8
    assert sum(1 for e in expected if e.amount) >= 4
    assert sum(1 for e in expected if e.needs_reply) >= 5
    assert sum(1 for e in expected if e.urgency == Urgency.HIGH) >= 4
    assert all(e.ddl > now for e in expected if e.ddl)


def test_demo_attachments_are_saved_and_pdf_text_extracted(data_root):
    demo.import_demo()
    with connect() as conn:
        rows = conn.execute("SELECT * FROM attachments").fetchall()
        invoice = emails.list_attachment_rows(conn, "eml_demo_09")[0]
        lab = emails.list_attachment_rows(conn, "eml_demo_06")[0]
    workspace = data_root / "demo"
    for row in rows:
        path = workspace / row["rel_path"]
        assert path.is_file() and path.stat().st_size == row["size"] > 0
        assert workspace in path.resolve().parents
    assert "128.50" in invoice["extracted_text"] and "云杉云" in invoice["extracted_text"]
    assert (workspace / invoice["rel_path"]).read_bytes().startswith(b"%PDF")
    assert lab["filename"] == "实验报告模板:OS-Lab3/初版?.docx"  # 原名保留在库里
    assert Path(lab["rel_path"]).name == "实验报告模板_OS-Lab3_初版_.docx"  # 落盘名已清洗
    assert (workspace / lab["rel_path"]).read_bytes().startswith(b"PK")


def test_demo_reimport_is_idempotent_and_runs_the_hook(classifier):
    first = demo.import_demo()
    assert first.classification.succeeded == 20
    second = demo.import_demo()
    assert (second.imported, second.skipped, second.classification.processed) == (0, 20, 0)
    with connect() as conn:
        stats = emails.category_stats(conn)
    assert (stats.total, stats.unclassified) == (20, 0)
    assert all(item.total == 4 for item in stats.items)


def seed_live_data(data_root: Path) -> None:
    with connect(Workspace.LIVE) as conn:
        account = make_account(conn, "real@school.example")
        make_email(conn, account.id, "eml_real", "真实邮件", "不能丢")
        new_approval(conn)
    for relative in ("attachments/acc/real.pdf", "archive/账单发票/keep.pdf", "calendar/keep.ics", "drafts/keep.eml"):
        target = data_root / "live" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(relative.encode("utf-8"))


def test_demo_reset_restores_demo_and_never_touches_live(data_root, classifier):
    seed_live_data(data_root)
    before = snapshot(data_root / "live")
    demo.import_demo()
    with connect() as conn:
        emails.set_read(conn, "eml_demo_01", True)
        emails.delete_email(conn, "eml_demo_02")
        new_approval(conn)
    for relative in ("archive/账单发票/old.pdf", "calendar/old.ics", "drafts/old.eml"):
        target = data_root / "demo" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"old")

    first = demo.reset_demo()
    assert (first.deleted_emails, first.deleted_approvals) == (19, 1)
    assert {"demo\\mailagent.db", "demo\\archive", "demo\\calendar", "demo\\drafts", "demo\\attachments"} <= set(
        first.removed_paths
    )
    after_first = {p for p in snapshot(data_root / "demo") if p.startswith("attachments/")}
    second = demo.reset_demo()
    assert (second.deleted_emails, second.deleted_approvals) == (20, 0)
    assert {p for p in snapshot(data_root / "demo") if p.startswith("attachments/")} == after_first
    with connect(Workspace.DEMO) as conn:
        assert emails.count_emails(conn) == 20
        assert emails.get_email_detail(conn, "eml_demo_01").is_read is False
        assert emails.get_email_detail(conn, "eml_demo_02").ai is not None
        assert approvals.count_approvals(conn) == 0
    assert not (data_root / "demo" / "archive").exists()
    assert snapshot(data_root / "live") == before


def test_demo_reset_from_live_workspace_keeps_it_active(data_root):
    seed_live_data(data_root)
    before = snapshot(data_root / "live")
    seen: list[Workspace] = []

    def hook(ids):
        seen.append(db.active_workspace())
        return classify_from_fixtures(ids)

    set_post_ingest_hook(hook)
    response = demo.reset_demo()  # 当前在 live，从未导入过
    assert response.workspace == Workspace.LIVE and db.stored_workspace() == Workspace.LIVE
    assert (response.deleted_emails, response.removed_paths) == (0, [])
    assert seen == [Workspace.DEMO]
    assert demo.demo_status().imported_count == 20
    assert snapshot(data_root / "live") == before


def test_demo_reset_does_not_follow_junctions_into_live(data_root):
    seed_live_data(data_root)
    before = snapshot(data_root / "live")
    demo.import_demo()
    link_parent = data_root / "demo" / "archive"
    link_parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(data_root / "live"), str(link_parent / "sneaky"))
    _winapi.CreateJunction(str(data_root / "live" / "calendar"), str(data_root / "demo" / "calendar"))
    demo.reset_demo()
    assert snapshot(data_root / "live") == before
    assert not link_parent.exists() and not (data_root / "demo" / "calendar").exists()


def test_demo_reset_refuses_when_demo_dir_is_a_link_to_live(data_root):
    seed_live_data(data_root)
    before = snapshot(data_root / "live")
    _winapi.CreateJunction(str(data_root / "live"), str(data_root / "demo"))
    expect_error(ErrorCode.INTERNAL_ERROR, demo.reset_demo)
    assert snapshot(data_root / "live") == before


def test_demo_reset_survives_an_open_connection(data_root):
    demo.import_demo()
    holder = sqlite3.connect(data_root / "demo" / "mailagent.db")
    try:
        holder.execute("SELECT COUNT(*) FROM emails").fetchone()
        assert demo.reset_demo().deleted_emails == 20
        assert holder.execute("SELECT COUNT(*) FROM emails").fetchone()[0] == 20
    finally:
        holder.close()


def test_demo_reset_with_broken_fixtures_deletes_nothing(data_root, tmp_path):
    demo.import_demo()
    before = snapshot(data_root / "demo")
    empty = tmp_path / "no-fixtures"
    empty.mkdir()
    expect_error(ErrorCode.DEMO_FIXTURES_MISSING, lambda: demo.reset_demo(fixtures_dir=empty))
    assert snapshot(data_root / "demo") == before


# =========================================================================== IMAP 同步


@pytest.fixture
def imap_server():
    server = FakeImap("user@school.example", SECRET)
    yield server
    server.close()


def imap_account(server, **overrides) -> AccountCreate:
    values = dict(
        email=server.username, provider="custom", auth_secret=SECRET,
        imap_host="127.0.0.1", imap_port=server.port, use_ssl=False,
    )
    values.update(overrides)
    return AccountCreate(**values)


def plain_mail(number: int, subject: str = "普通邮件", message_id: bool = True) -> bytes:
    header = f"Message-ID: <m{number}@t.example>\r\n" if message_id else ""
    return (
        f"From: a@t.example\r\nTo: user@school.example\r\n{header}"
        f"Subject: {subject} {number}\r\nDate: Tue, 01 Dec 2026 0{number % 9}:00:00 +0800\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\nbody {number}\r\n"
    ).encode("utf-8")


def test_imap_incremental_sync_is_readonly_and_deduplicated(data_root, imap_server, classifier):
    seen = imap_server.deliver(fixture_bytes("06_acad_lab_report.eml"), "\\Seen")
    imap_server.deliver(fixture_bytes("09_bill_cloud.eml"))
    imap_server.deliver(fixture_bytes("17_noise_otp.eml"))
    imap_server.deliver(plain_mail(1, message_id=False))
    set_post_ingest_hook(None)
    account = add_account(imap_account(imap_server))

    first = imap_sync.run_sync(account.id, SyncRequest(), Workspace.LIVE)
    assert (first.state, first.fetched, first.new, first.error) == (SyncState.SUCCEEDED, 4, 4, None)
    assert len(imap_server.full_fetches()) == 4
    with connect() as conn:
        stored = {i.subject: i for i in emails.list_emails(conn).items}
        lab = stored["【操作系统】实验三报告提交提醒"]
        assert lab.is_read and lab.has_attachments
        assert stored["【云门账号】登录验证码"].is_read is False
        invoice = stored["【云杉云】本月账单已出，应付 128.50 元（附电子发票）"]
        row = emails.list_attachment_rows(conn, invoice.id)[0]
        assert "128.50" in row["extracted_text"] and (data_root / "live" / row["rel_path"]).is_file()
        assert accounts.get_account(conn, account.id).last_synced_at

    again = imap_sync.run_sync(account.id, SyncRequest(), Workspace.LIVE)
    assert (again.state, again.new) == (SyncState.SUCCEEDED, 0)
    assert len(imap_server.full_fetches()) == 4  # 已有邮件不再下载正文

    imap_server.deliver(plain_mail(2))
    assert imap_sync.run_sync(account.id, SyncRequest(), Workspace.LIVE).new == 1
    assert len(imap_server.full_fetches()) == 5

    for offset, mail in enumerate(imap_server.mails):  # UIDVALIDITY 变化后 UID 全部重排
        mail.uid = 1000 + offset
    imap_server.deliver(plain_mail(3))
    assert imap_sync.run_sync(account.id, SyncRequest(), Workspace.LIVE).new == 1
    with connect() as conn:
        assert emails.count_emails(conn) == 6

    commands = [c.upper() for c in imap_server.log]
    assert any(c.startswith("EXAMINE") for c in commands)
    assert not any(c.startswith(("SELECT", "UID STORE", "UID COPY", "EXPUNGE")) for c in commands)
    assert all("BODY.PEEK[" in c for c in commands if c.startswith("UID FETCH"))
    assert not any(c.startswith("ID ") for c in commands)
    assert seen.flags == {"\\Seen"}


def test_imap_limit_since_and_netease_id(imap_server):
    for number in range(1, 6):
        imap_server.deliver(plain_mail(number))
    account = add_account(imap_account(imap_server, provider="163"))
    imap_server.log.clear()
    status = imap_sync.run_sync(account.id, SyncRequest(limit=2, since=dt.date(2026, 11, 1)), Workspace.LIVE)
    assert (status.fetched, status.new) == (2, 2)
    with connect() as conn:
        assert sorted(i.subject for i in emails.list_emails(conn).items) == ["普通邮件 4", "普通邮件 5"]
    verbs = [c.split()[0].upper() for c in imap_server.log]
    assert verbs.index("ID") < verbs.index("EXAMINE")  # 网易要求先发 ID
    assert any("SINCE 1-Nov-2026" in c for c in imap_server.log)


def test_imap_errors_never_leak_the_secret(imap_server):
    wrong = imap_account(imap_server, auth_secret="wrong-secret-123")
    error = expect_error(ErrorCode.IMAP_AUTH_FAILED, lambda: add_account(wrong))
    assert "wrong-secret-123" not in f"{error.message} {error.details}"
    with connect() as conn:
        assert accounts.list_accounts(conn) == []
    account = add_account(imap_account(imap_server, auth_secret="wrong-secret-123", verify_connection=False))
    status = imap_sync.run_sync(account.id, SyncRequest(), Workspace.LIVE)
    assert status.state == SyncState.FAILED and "wrong-secret-123" not in status.error
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    expect_error(
        ErrorCode.IMAP_CONNECTION_FAILED,
        lambda: add_account(imap_account(imap_server, email="b@t.example", imap_port=closed_port)),
    )


def test_background_sync_stays_in_its_workspace(imap_server):
    imap_server.deliver(plain_mail(1))
    account = add_account(imap_account(imap_server))
    entered, release = threading.Event(), threading.Event()
    seen: list[Workspace] = []

    def blocking_hook(ids):
        seen.append(db.active_workspace())
        entered.set()
        assert release.wait(30)
        seen.append(db.active_workspace())
        return None

    set_post_ingest_hook(blocking_hook)
    assert imap_sync.start_sync(account.id).state == SyncState.RUNNING
    assert entered.wait(30)
    expect_error(ErrorCode.SYNC_ALREADY_RUNNING, lambda: imap_sync.start_sync(account.id))
    expect_error(ErrorCode.SYNC_ALREADY_RUNNING, lambda: remove_account(account.id))
    db.set_active_workspace(Workspace.DEMO)  # 同步进行中切换工作区
    release.set()
    imap_sync.wait_for_sync(account.id, workspace=Workspace.LIVE)
    assert seen == [Workspace.LIVE, Workspace.LIVE]
    db.set_active_workspace(Workspace.LIVE)
    assert imap_sync.get_sync_status(account.id).state == SyncState.SUCCEEDED
    with connect() as conn:
        assert emails.count_emails(conn) == 1


def test_stale_running_state_is_reported_as_interrupted():
    with connect() as conn:
        account = make_account(conn)
        accounts.begin_sync(conn, account.id)
    status = imap_sync.get_sync_status(account.id)
    assert (status.state, status.error) == (SyncState.FAILED, "interrupted")


# =========================================================================== 草稿与 SMTP


@pytest.fixture
def smtp_server():
    server = FakeSmtp("user@school.example", SECRET)
    yield server
    server.close()


def test_reply_draft_is_saved_locally_then_sent(data_root, smtp_server):
    with connect() as conn:
        account = make_account(conn)
        make_email(conn, account.id, "eml_q", "请确认时间\r\nBcc: x@evil.example", "几点方便？",
                   sender=EmailAddress(name="王老师", address="teacher@t.example"))
    draft = drafts.save_reply_draft("eml_q", "周三下午可以。")
    assert draft.path.parent == data_root / "live" / "drafts"
    assert draft.to == ["teacher@t.example"] and draft.subject == "Re: 请确认时间 Bcc: x@evil.example"
    saved = email.message_from_bytes(draft.path.read_bytes(), policy=policy.default)
    assert saved["X-Unsent"] == "1" and saved["In-Reply-To"] == "<eml_q@t.example>" and saved["Bcc"] is None
    assert [d.id for d in drafts.list_drafts()] == [draft.id]
    with pytest.raises(drafts.DraftError):
        drafts.save_reply_draft("eml_q", "x", to=["a@b.example\r\nBcc: c@d.example"])
    with pytest.raises(drafts.DraftError):
        drafts.load_draft("..\\..\\mailagent")

    settings = SmtpSettings("127.0.0.1", smtp_server.port)
    smtp_server.password = "changed"
    with pytest.raises(smtp.MailSendError) as caught:
        smtp.send_draft(draft.id, settings)
    assert SECRET not in str(caught.value) and drafts.load_draft(draft.id).sent is False

    smtp_server.password = SECRET
    sent = smtp.send_draft(draft.id, settings)
    assert sent.sent and sent.path.parent.name == "sent" and drafts.list_drafts() == []
    delivered = email.message_from_bytes(smtp_server.messages[0], policy=policy.default)
    assert delivered["To"] == "teacher@t.example" and "周三下午可以。" in delivered.get_content()
    assert delivered["X-Unsent"] is None and delivered["X-MailAgent-Account-ID"] is None
    with pytest.raises(smtp.MailSendError):
        smtp.send_draft(draft.id, settings)
    assert len(smtp_server.messages) == 1


def test_smtp_refuses_cleartext_to_remote_hosts_and_demo(smtp_server, monkeypatch):
    with connect() as conn:
        account = make_account(conn)
        make_email(conn, account.id, "eml_q", sender=EmailAddress(name="", address="t@t.example"))
    monkeypatch.setattr(smtp, "is_loopback", lambda host: False)
    with pytest.raises(smtp.MailSendError, match="STARTTLS"):
        smtp.send_reply("eml_q", "内容", smtp=SmtpSettings("127.0.0.1", smtp_server.port))
    assert "AUTH" not in smtp_server.log and smtp_server.messages == []

    demo.import_demo()
    draft = drafts.save_reply_draft("eml_demo_02", "我选 B 场次。")
    assert draft.path.is_file()
    with pytest.raises(smtp.MailSendError, match="演示"):
        smtp.send_draft(draft.id)


def test_smtp_presets():
    assert resolve_smtp(AccountProvider.QQ, "imap.qq.com") == SmtpSettings("smtp.qq.com", 465)
    assert resolve_smtp(AccountProvider.NETEASE_163, None).host == "smtp.163.com"
    assert resolve_smtp(AccountProvider.SCHOOL, "imap.u.example").host == "smtp.u.example"
    assert resolve_smtp(AccountProvider.CUSTOM, "mail.u.example").host == "mail.u.example"


# =========================================================================== HTTP 接口


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)

    @app.exception_handler(ApiError)
    def api_error(_: Request, exc: ApiError):
        return JSONResponse(exc.to_response().model_dump(mode="json"), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    def validation_error(_: Request, exc: RequestValidationError):
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        body = {"error": {"code": "VALIDATION_ERROR", "message": "参数不合法", "details": {"errors": errors}}}
        return JSONResponse(body, status_code=422)

    with TestClient(app) as test_client:
        yield test_client


def code_of(response) -> str:
    return response.json()["error"]["code"]


def test_account_api_never_returns_secrets(client):
    body = {"email": "me@qq.example", "provider": "qq", "auth_secret": SECRET, "verify_connection": False}
    created = client.post("/api/accounts", json=body)
    assert created.status_code == 201
    account = created.json()
    assert (account["imap_host"], account["imap_port"], account["email_count"]) == ("imap.qq.com", 993, 0)
    duplicate = client.post("/api/accounts", json=body)
    assert (duplicate.status_code, code_of(duplicate)) == (409, "ACCOUNT_ALREADY_EXISTS")
    texts = [created.text, duplicate.text, client.get("/api/accounts").text,
             client.get(f"/api/accounts/{account['id']}").text,
             client.get(f"/api/accounts/{account['id']}/sync").text,
             client.post("/api/accounts", json={**body, "unknown": 1}).text]
    assert all(SECRET not in text and "secret_blob" not in text for text in texts)
    assert client.delete(f"/api/accounts/{account['id']}").status_code == 204
    assert code_of(client.get(f"/api/accounts/{account['id']}")) == "ACCOUNT_NOT_FOUND"


def test_demo_and_email_api(client):
    imported = client.post("/api/demo/import")
    assert imported.status_code == 200 and imported.json()["imported"] == 20
    assert client.get("/api/demo/status").json()["imported_count"] == 20

    listing = EmailList.model_validate(client.get("/api/emails", params={"page_size": 100}).json())
    assert listing.total == 20
    assert client.get("/api/emails", params={"q": "发票", "account_id": "acc_demo_qq"}).json()["total"] >= 1
    detail = EmailDetail.model_validate(client.get("/api/emails/eml_demo_09").json())

    attachment = detail.attachments[0]
    download = client.get(f"/api/emails/{detail.id}/attachments/{attachment.id}")
    assert download.status_code == 200 and download.content.startswith(b"%PDF")
    assert download.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert code_of(client.get(f"/api/emails/eml_demo_01/attachments/{attachment.id}")) == "ATTACHMENT_NOT_FOUND"

    pending = client.patch(f"/api/emails/{detail.id}", json={"is_read": True, "urgency": "low"})
    assert (pending.status_code, code_of(pending)) == (409, "EMAIL_NOT_CLASSIFIED")
    assert client.get(f"/api/emails/{detail.id}").json()["is_read"] is False  # 整体回滚
    classify_from_fixtures([detail.id])
    patched = client.patch(f"/api/emails/{detail.id}", json={"urgency": "low"}).json()
    assert (patched["ai_source"], patched["ai"]["urgency"]) == ("manual", "low")

    assert client.get("/api/emails", params={"category": "账单发票"}).json()["total"] == 1
    stats = CategoryStats.model_validate(client.get("/api/categories").json())
    assert (stats.total, stats.unclassified) == (20, 19)

    blocked = client.post("/api/accounts", json={"email": "x@qq.example", "provider": "qq", "auth_secret": "a"})
    assert code_of(blocked) == "WORKSPACE_IS_DEMO"
    assert code_of(client.post("/api/accounts/acc_demo_qq/sync")) == "DEMO_ACCOUNT_NOT_SYNCABLE"
    assert code_of(client.get("/api/emails", params={"bogus": 1})) == "VALIDATION_ERROR"
    assert code_of(client.get("/api/emails/nope")) == "EMAIL_NOT_FOUND"

    reset = client.post("/api/demo/reset").json()
    assert reset["deleted_emails"] == 20 and reset["workspace"] == "demo"
    assert client.post("/api/demo/exit").json()["workspace"] == "live"
    assert client.get("/api/emails").json()["total"] == 0
