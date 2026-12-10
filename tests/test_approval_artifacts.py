"""Local artifact launching is restricted to a completed approval's result."""

import os

import pytest
from fastapi.testclient import TestClient

from backend.db import approvals, connect
from backend.main import create_app
from backend.schemas import ApprovalOrigin, ApprovalStatus, ToolResultPayload, Workspace
from backend.db.paths import use_workspace


def _approval(server, tool, result=None, *, workspace=Workspace.LIVE):
    with use_workspace(workspace), connect() as conn:
        approval = approvals.create_approval(
            conn, origin=ApprovalOrigin.MANUAL, server=server, tool=tool, arguments={}
        )
        assert approval is not None
        if result is not None:
            approvals.transition(conn, approval.id, ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
            approvals.transition(
                conn, approval.id, ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED,
                result=ToolResultPayload(text="", structured=result),
            )
    return f"/api/approvals/{approval.id}/artifacts/open"


@pytest.fixture
def browser(monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", lambda path, operation: opened.append((path, operation)), raising=False)
    with TestClient(create_app(), base_url="http://127.0.0.1:8000") as client:
        yield client, opened


def test_archive_and_calendar_use_the_completed_approval_results(browser, data_root):
    client, opened = browser
    archive = data_root / "live" / "archive" / "重要通知"
    archive.mkdir(parents=True)
    calendar = data_root / "live" / "calendar" / "会议 & 日程.ics"
    calendar.parent.mkdir()
    calendar.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    archive_url = _approval("file_archiver", "archive_attachments", {"directory": str(archive)})
    calendar_url = _approval("calendar_ics", "create_event", {"path": str(calendar)})
    assert client.post(archive_url).status_code == 204
    assert client.post(calendar_url).status_code == 204
    assert opened == [(str(archive), "explore"), (str(calendar), "open")]


def test_unknown_pending_unrelated_and_untrusted_origin_cannot_launch(browser, data_root):
    client, opened = browser
    archive = data_root / "live" / "archive" / "未分类"
    archive.mkdir(parents=True)
    actions = [
        ("/api/approvals/missing/artifacts/open", 404, "APPROVAL_NOT_FOUND", None),
        (_approval("file_archiver", "archive_attachments"), 409, "APPROVAL_INVALID_STATE", None),
        (_approval("remote", "archive_attachments", {"directory": str(archive)}), 409, "APPROVAL_INVALID_STATE", None),
        (_approval("file_archiver", "archive_attachments", {"directory": str(archive)}), 403, "FORBIDDEN_ORIGIN", {"Origin": "https://example.com"}),
        (_approval("file_archiver", "archive_attachments", {"directory": str(archive)}), 403, "FORBIDDEN_ORIGIN", {"Host": "example.com"}),
    ]
    for path, status, code, headers in actions:
        response = client.post(path, headers=headers)
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
    assert opened == []


def test_calendar_rejects_invalid_artifacts(browser, data_root):
    client, opened = browser
    calendar = data_root / "live" / "calendar"
    calendar.mkdir(parents=True)
    script = calendar / "run.cmd"
    script.touch()
    outside = data_root / "demo" / "calendar" / "different.ics"
    outside.parent.mkdir(parents=True)
    outside.touch()
    directory = calendar / "folder.ics"
    directory.mkdir()
    for raw in [str(script), str(outside), str(directory), str(calendar / "missing.ics"),
                str(calendar / "meeting.ics:stream"), str(calendar / ".." / "calendar" / "meeting.ics"),
                r"\\server\share\meeting.ics", "meeting.ics", {"path": "not a string"}]:
        response = client.post(_approval("calendar_ics", "create_event", {"path": raw}))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "ARTIFACT_NOT_FOUND"
    assert opened == []


def test_archive_rejects_reparse_point_in_artifact_root(browser, data_root):
    client, opened = browser
    live = data_root / "live"
    live.mkdir(parents=True, exist_ok=True)
    outside = data_root / "outside"
    (outside / "重要通知").mkdir(parents=True)
    archive = live / "archive"
    if os.name == "nt":
        import subprocess
        started = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(archive), str(outside)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if started.returncode:
            pytest.skip("junction creation unavailable")
    else:
        archive.symlink_to(outside, target_is_directory=True)
    try:
        response = client.post(_approval("file_archiver", "archive_attachments", {"directory": str(archive / "重要通知")}))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "ARTIFACT_NOT_FOUND"
        assert opened == []
    finally:
        if os.name == "nt":
            archive.rmdir()
        else:
            archive.unlink()


def test_open_failure_returns_actionable_error(browser, data_root, monkeypatch):
    client, _ = browser
    calendar = data_root / "live" / "calendar" / "meeting.ics"
    calendar.parent.mkdir(parents=True)
    calendar.touch()

    def unavailable(path, operation):
        raise OSError("association missing")

    monkeypatch.setattr(os, "startfile", unavailable)
    response = client.post(_approval("calendar_ics", "create_event", {"path": str(calendar)}))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "ARTIFACT_OPEN_FAILED"
