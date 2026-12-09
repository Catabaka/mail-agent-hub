
"""Finite-state checks and concrete regression cases for backend invariants."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from mcp import types

from backend.agent import llm, mcp_manager, pipeline
from backend.db import ai, approvals, connect, emails, paths
from backend.db.connection import SCHEMA_PATH
from backend.db.util import like_pattern
from backend.mail import accounts as mail_accounts, parser
from backend.mail.ingest import store_email
from backend.main import create_app
from backend.schemas import (
    AIExtraction, AISource, ApiError, ApprovalOrigin, ApprovalStatus, Category, EmailListQuery,
    ErrorCode, ToolResultPayload, Workspace,
)
from mcp_servers import _common, calendar_ics, mail_tools

NOW = dt.datetime(2025, 4, 5, 12, tzinfo=dt.timezone.utc)
RESULT = ToolResultPayload(text="ok", structured=None)


def _approval(conn):
    return approvals.create_approval(conn, origin=ApprovalOrigin.MANUAL,
                                     server="mail_tools", tool="search_emails", arguments={"query": "x"})


def _account(conn, account_id="acc_test"):
    conn.execute(
        """INSERT INTO accounts (id, email, display_name, provider, username, created_at)
           VALUES (?, ?, 'Test', 'custom', 'test', ?)""",
        (account_id, f"{account_id}@example.org", NOW.isoformat()),
    )


def _mail(conn, email_id="eml_test", account_id="acc_test", **kwargs):
    return emails.insert_email(conn, emails.NewEmail(email_id, account_id, email_id, NOW, **kwargs), [])


def test_approval_transition_matrix_and_immutable_identity():
    accepted = {("pending", "approved"), ("pending", "rejected"),
                ("approved", "executed"), ("approved", "failed")}
    with connect() as conn:
        for before in ApprovalStatus:
            for after in ApprovalStatus:
                item = _approval(conn)
                if before is ApprovalStatus.REJECTED:
                    item = approvals.reject(conn, item.id)
                elif before is not ApprovalStatus.PENDING:
                    item = approvals.approve(conn, item.id)
                    if before is ApprovalStatus.EXECUTED:
                        item = approvals.mark_executed(conn, item.id, RESULT)
                    elif before is ApprovalStatus.FAILED:
                        item = approvals.mark_failed(conn, item.id, "failure")
                if (before.value, after.value) in accepted:
                    changed = approvals.transition(
                        conn, item.id, before, after,
                        result=RESULT if after is ApprovalStatus.EXECUTED else None,
                        error="failure" if after is ApprovalStatus.FAILED else None,
                    )
                    assert changed.status is after and changed.decided_at is not None
                    assert (changed.executed_at is not None) == (before is ApprovalStatus.APPROVED)
                else:
                    with pytest.raises(ApiError) as error:
                        approvals.transition(conn, item.id, before, after)
                    assert error.value.code is ErrorCode.APPROVAL_INVALID_STATE
                    assert approvals.get_approval(conn, item.id) == item
                with pytest.raises(sqlite3.IntegrityError):
                    conn.execute("UPDATE approvals SET tool='different' WHERE id=?", (item.id,))
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


@given(operations=st.lists(st.sampled_from(["approve", "reject", "execute", "fail"]), max_size=15))
def test_approval_sequences_follow_the_same_state_model(operations):
    # Independent in-memory database per generated case.
    with sqlite3.connect(":memory:") as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        item = _approval(conn)
        actions = {
            "approve": ("pending", "approved", lambda: approvals.approve(conn, item.id)),
            "reject": ("pending", "rejected", lambda: approvals.reject(conn, item.id)),
            "execute": ("approved", "executed", lambda: approvals.mark_executed(conn, item.id, RESULT)),
            "fail": ("approved", "failed", lambda: approvals.mark_failed(conn, item.id, "failure")),
        }
        for operation in operations:
            source, target, act = actions[operation]
            if item.status.value == source:
                item = act()
                assert item.status.value == target
            else:
                with pytest.raises(ApiError):
                    act()
                assert approvals.get_approval(conn, item.id) == item
    conn.close()


def test_competing_workspace_writes_report_no_errors_and_leave_one_valid_document(data_root):
    # A fixed workspace.json.tmp can be removed by one writer while another replaces it.
    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(paths.set_active_workspace, [Workspace.LIVE, Workspace.DEMO] * 12))
    persisted = json.loads((data_root / "workspace.json").read_bytes())
    assert persisted["workspace"] in ("live", "demo")
    assert sorted(p.name for p in data_root.iterdir()) == ["workspace.json"]


def test_repeated_workspace_switches_keep_database_and_mcp_results_isolated():
    for workspace in Workspace:
        with connect(workspace) as conn:
            _account(conn)
            _mail(conn, subject=workspace.value)
    for workspace in [Workspace.LIVE, Workspace.DEMO] * 4:
        paths.set_active_workspace(workspace)
        with connect() as conn:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert [item.subject for item in emails.list_emails(conn).items] == [workspace.value]
        assert [item["subject"] for item in mail_tools.search_emails()["items"]] == [workspace.value]
        with _common.open_database(_common.workspace_dir()) as conn:
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                conn.execute("DELETE FROM emails")


def test_mcp_rechecks_expected_workspace_inside_the_tool():
    for workspace in Workspace:
        with connect(workspace) as conn:
            _account(conn)
            _mail(conn, subject=workspace.value)

    async def check():
        manager = mcp_manager.McpManager()
        await manager.start()
        try:
            paths.set_active_workspace(Workspace.LIVE)
            with paths.use_workspace(Workspace.DEMO):
                result = await manager.call_tool("mail_tools", "search_emails", {})
            assert not result.ok
            assert "工作区已切换" in result.error
            result = await manager.call_tool("mail_tools", "search_emails", {})
            assert result.ok
            assert result.result.structured["items"][0]["subject"] == "live"
        finally:
            await manager.stop()

    asyncio.run(check())


def test_explicit_connection_workspace_controls_attachment_storage(data_root):
    raw = (b"Message-ID: <x@example.org>\r\nContent-Type: application/octet-stream\r\n"
           b"Content-Disposition: attachment; filename=note.bin\r\n\r\npayload")
    parsed = parser.parse_bytes(raw)
    paths.set_active_workspace(Workspace.LIVE)
    with connect(Workspace.DEMO) as conn:
        _account(conn)
        email_id = store_email(conn, "acc_test", parsed, date=NOW)
        row = emails.list_attachment_rows(conn, email_id)[0]
        assert store_email(conn, "acc_test", parsed, date=NOW) is None
        assert emails.count_emails(conn) == 1
    assert (data_root / "demo" / row["rel_path"]).read_bytes() == b"payload"
    assert not (data_root / "live" / "attachments").exists()


def _link_directory(linked, target):
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(linked), str(target)],
                       check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        linked.symlink_to(target, target_is_directory=True)


def test_calendar_refuses_linked_output_directory(data_root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = data_root / "live" / "calendar"
    linked.parent.mkdir(parents=True)
    _link_directory(linked, outside)
    with pytest.raises(ValueError):
        calendar_ics.create_event("Meeting", NOW.isoformat())
    assert not list(outside.iterdir())


def test_account_deletion_leaves_other_accounts_attachments_behind_a_junction(data_root):
    with connect() as conn:
        _account(conn, "acc_a")
        _account(conn, "acc_b")
    root = data_root / "live" / "attachments"
    other = root / "acc_b"
    other.mkdir(parents=True)
    attachment = other / "saved.txt"
    attachment.write_text("other account", encoding="utf-8")
    _link_directory(root / "acc_a", other)
    mail_accounts.remove_account("acc_a")
    assert attachment.read_text(encoding="utf-8") == "other account"
    with connect() as conn:
        assert conn.execute("SELECT id FROM accounts").fetchone()[0] == "acc_b"


def test_probe_redacts_success_and_rejects_unrelated_function_names(monkeypatch):
    key = "example-testing-key"

    class Stream(list):
        closed = False

        def close(self):
            self.closed = True

    def chunk(name=None, text=None, finish=None):
        calls = [SimpleNamespace(index=0, function=SimpleNamespace(name=name))] if name else []
        return SimpleNamespace(choices=[SimpleNamespace(
            delta=SimpleNamespace(tool_calls=calls, content=text), finish_reason=finish,
        )])

    def probe(stream):
        class Provider:
            def __enter__(self):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: stream))
                return self

            def __exit__(self, *_):
                pass

        monkeypatch.setattr(llm.openai, "OpenAI", lambda **kwargs: Provider())
        result = llm.test_tool_calling("http://127.0.0.1:8000/v1", key, "test")
        assert stream.closed
        return result

    bad = probe(Stream([chunk("unrelated"), chunk(text=f"echo {key}", finish="stop")]))
    assert not bad.tool_calls_supported and bad.reply_excerpt == "echo ***"
    good = probe(Stream([chunk("mail_tools__"), chunk("search_emails", finish="tool_calls")]))
    assert good.tool_calls_supported and good.reply_excerpt is None
    models = llm._model_entries({"data": [{"id": f"model-{key}", "owned_by": key}]}, key)
    assert key not in models[0].model_dump_json()


def test_mcp_result_redaction_precedes_truncation(monkeypatch):
    monkeypatch.setattr(mcp_manager, "RESULT_LIMIT", 9)
    token = "literal-example-key"
    raw = types.CallToolResult(content=[types.TextContent(type="text", text=f"abc {token}")],
                               structuredContent={"a": token})
    assert mcp_manager.to_payload(raw, [token]).text == "abc ***"
    assert token not in mcp_manager.to_payload(raw, [token]).model_dump_json()


def test_local_only_guard_rejects_malformed_authority_and_duplicate_origins():
    client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
    assert client.get("/api/health").status_code == 200
    for host in ["evil.example", "user@localhost", "localhost:bad", "localhost/path"]:
        assert client.get("/api/health", headers={"Host": host}).status_code == 403
    response = client.get("/api/health", headers=[
        ("Origin", "http://127.0.0.1:8000"), ("Origin", "http://evil.example"),
    ])
    assert response.status_code == 403


def test_classification_rolls_back_only_the_email_whose_save_fails(monkeypatch):
    with connect() as conn:
        _account(conn)
        for index in range(3):
            _mail(conn, f"eml_{index}")
    original = pipeline._persist

    def save(conn, view, outcome, active_rules):
        result = original(conn, view, outcome, active_rules)
        if view.id == "eml_1":
            raise RuntimeError("test rollback")
        return result

    monkeypatch.setattr(pipeline, "_persist", save)
    result = pipeline.classify_emails(["eml_0", "eml_1", "eml_2", "eml_0"], force=True)
    assert (result.processed, result.succeeded, result.failed) == (3, 2, 1)
    with connect() as conn:
        assert {item.id: item.ai_status.value for item in emails.list_emails(conn).items} == {
            "eml_0": "done", "eml_1": "pending", "eml_2": "done",
        }


@settings(max_examples=35, deadline=None)
@given(term=st.text(alphabet='aAzZ_\\%" 中.-', min_size=1, max_size=14),
       texts=st.lists(st.text(alphabet='aAzZ_\\%" 中.-\x00', max_size=16), min_size=1, max_size=8))
def test_indexed_search_agrees_with_escaped_like_and_reacts_to_mutations(term, texts):
    with connect() as conn:
        conn.execute("SAVEPOINT example")
        try:
            _account(conn)
            for index, subject in enumerate([*texts, f"prefix {term} suffix"]):
                _mail(conn, f"eml_{index}", subject=subject)
            query = EmailListQuery(q=term)
            def check():
                if term.strip():
                    expected = [row[0] for row in conn.execute(
                        "SELECT id FROM emails WHERE subject LIKE ? ESCAPE '\\' ORDER BY date DESC, id",
                        (like_pattern(term.strip()),),
                    )]
                else:
                    expected = [row[0] for row in conn.execute("SELECT id FROM emails ORDER BY date DESC, id")]
                result = emails.list_emails(conn, query)
                assert [item.id for item in result.items] == expected
                assert result.total == len(expected)

            check()
            conn.execute("UPDATE emails SET subject=? WHERE id='eml_0'", (term,))
            conn.execute("DELETE FROM emails WHERE id = ?", (f"eml_{len(texts)}",))
            check()
        finally:
            conn.execute("ROLLBACK TO example")
            conn.execute("RELEASE example")


def test_migration_indexes_existing_rows_and_keeps_account_stats_consistent():
    db_file = paths.db_path()
    db_file.parent.mkdir(parents=True)
    with sqlite3.connect(db_file) as legacy:
        legacy.row_factory = sqlite3.Row
        legacy.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _account(legacy)
        _account(legacy, "acc_other")
        _mail(legacy, subject="Receipt from Legacy")
        _mail(legacy, "eml_other", "acc_other", subject="Other", is_read=True)
        ai.save_ai_result(legacy, "eml_test", AIExtraction(
            category=Category.BILLING, summary="Invoice", urgency="high",
            ddl=None, action_links=[], amount=None, needs_reply=False,
        ), AISource.MANUAL)
    legacy.close()

    with connect() as conn:
        assert emails.list_emails(conn, EmailListQuery(q="legacy")).total == 1
        all_mail = emails.category_stats(conn)
        account = emails.category_stats(conn, "acc_test")
        assert (all_mail.total, all_mail.unread, all_mail.unclassified) == (2, 1, 1)
        assert (account.total, account.unread, account.unclassified) == (1, 1, 0)
        billing = next(item for item in account.items if item.category == Category.BILLING)
        assert (billing.total, billing.unread, billing.high_urgency) == (1, 1, 1)
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
