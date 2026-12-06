"""三个本地 MCP Server：用官方 stdio_client 启动真实子进程，完成握手、list_tools 与 call_tool。

启动参数直接取自 contracts/mcp_config.example.json，只替换其中的占位符。
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable, Union

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend import db
from backend.db import accounts, connect, emails
from backend.mail import demo
from backend.schemas import AccountProvider, McpConfig, Workspace

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "contracts" / "mcp_config.example.json"
SERVERS = ("file_archiver", "calendar_ics", "mail_tools")
DEMO_ACCOUNTS = {"acc_demo_qq", "acc_demo_163", "acc_demo_school"}

Step = Union[tuple, Callable[[], Any]]


def server_config(name: str, data_root: Path):
    text = CONFIG.read_text(encoding="utf-8")
    for placeholder, value in (
        ("${PYTHON}", sys.executable),
        ("${APP_ROOT}", str(ROOT)),
        ("${DATA_DIR}", str(data_root)),
    ):
        text = text.replace(placeholder, json.dumps(value)[1:-1])
    return McpConfig.model_validate_json(text).mcpServers[name]


def talk(name: str, data_root: Path, log_dir: Path, *steps: Step):
    """启动一个 Server，在同一会话里依次执行步骤。

    步骤是 ``(工具名, 参数)``，或在两次调用之间执行的无参函数。返回 ``(握手结果, 工具列表, 调用结果)``。
    """
    config = server_config(name, data_root)
    params = StdioServerParameters(command=config.command, args=config.args, env=config.env, cwd=config.cwd)

    async def conversation():
        with open(log_dir / f"{name}.stderr.log", "a", encoding="utf-8") as errlog:
            async with stdio_client(params, errlog=errlog) as (read, write):
                timeout = dt.timedelta(seconds=config.timeout_seconds)
                async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                    init = await session.initialize()
                    tools = (await session.list_tools()).tools
                    results = []
                    for step in steps:
                        if callable(step):
                            step()
                        else:
                            results.append(await session.call_tool(*step))
                    return init, tools, results

    return asyncio.run(asyncio.wait_for(conversation(), 120))


def ok(result) -> dict[str, Any]:
    assert not result.isError, result.content[0].text
    payload = json.loads(result.content[0].text)
    if result.structuredContent is not None:
        assert result.structuredContent == payload
    return payload


def failed(result) -> str:
    assert result.isError, result.content[0].text
    return result.content[0].text


@pytest.fixture
def demo_data(data_root, classifier) -> Path:
    demo.import_demo()
    return data_root / "demo"


def email_of(email_id: str):
    with connect(Workspace.DEMO) as conn:
        detail = emails.get_email_detail(conn, email_id)
        return detail, [dict(row) for row in emails.list_attachment_rows(conn, email_id)]


def local_date(moment: dt.datetime) -> str:
    return moment.astimezone().date().isoformat()


def tree(directory: Path) -> list[str]:
    return sorted(p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file())


def database_dump() -> list[str]:
    with connect(Workspace.DEMO) as conn:
        return list(conn.iterdump())


def add_demo_email(demo_data: Path, email_id: str, date: dt.datetime, files: list[tuple]) -> None:
    """files 的元素是 (附件原名, rel_path, 内容)；内容为 None 时不写盘。"""
    rows = []
    for index, (filename, rel_path, content) in enumerate(files):
        if content is not None:
            target = demo_data / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        rows.append(
            emails.NewAttachment(
                id=f"att_{email_id}_{index}", filename=filename, content_type="application/octet-stream",
                size=len(content or b""), rel_path=rel_path,
            )
        )
    with connect(Workspace.DEMO) as conn:
        assert emails.insert_email(
            conn,
            emails.NewEmail(id=email_id, account_id="acc_demo_qq", message_id=f"<{email_id}@t.example>",
                            date=date, subject="同名附件"),
            rows,
        )


# =========================================================================== 握手


EXPECTED_TOOLS = {
    # 工具名: (全部参数, 必填参数)，与 SPEC §8.3 一致
    "file_archiver": {
        "archive_attachments": ({"email_id", "category"}, {"email_id"}),
        "list_archive": ({"category", "date_from", "date_to"}, set()),
    },
    "calendar_ics": {
        "create_event": (
            {"title", "start", "end", "description", "email_id", "reminder_minutes", "location", "url"},
            {"title", "start"},
        ),
        "list_events": ({"date_from", "date_to"}, set()),
    },
    "mail_tools": {
        "search_emails": ({"query", "account_id", "category", "urgency", "limit"}, set()),
        "get_email": ({"email_id"}, {"email_id"}),
        "summarize_emails": ({"email_ids"}, {"email_ids"}),
        "draft_reply": ({"email_id", "body", "tone"}, {"email_id"}),
    },
}


@pytest.mark.parametrize("name", SERVERS)
def test_handshake_lists_the_contracted_tools(name, data_root, tmp_path):
    init, tools, _ = talk(name, data_root, tmp_path)
    assert init.serverInfo.name == name and init.protocolVersion
    assert init.capabilities.tools is not None
    actual = {
        t.name: (set(t.inputSchema["properties"]), set(t.inputSchema.get("required", []))) for t in tools
    }
    assert actual == EXPECTED_TOOLS[name]
    assert all(t.description for t in tools)
    auto_approve = set(server_config(name, data_root).auto_approve)
    assert auto_approve <= set(actual)
    assert not auto_approve & {"archive_attachments", "create_event"}  # 写工具必须经人工批准
    assert not (data_root / "live").exists()  # 只握手不产生任何数据


# =========================================================================== file_archiver


def test_archiver_writes_attachments_and_summary_to_disk(demo_data, tmp_path):
    bill, bill_files = email_of("eml_demo_09")
    lab, _ = email_of("eml_demo_06")
    bill_day, lab_day = local_date(bill.date), local_date(lab.date)
    archive = demo_data / "archive"
    snapshots: list[list[str]] = []

    def take_snapshot():
        snapshots.append(tree(archive))

    _, _, results = talk(
        "file_archiver", demo_data.parent, tmp_path,
        ("archive_attachments", {"email_id": "eml_demo_09"}),
        take_snapshot,
        ("archive_attachments", {"email_id": "eml_demo_09"}),
        take_snapshot,
        ("archive_attachments", {"email_id": "eml_demo_06", "category": "重要通知"}),
        ("list_archive", {}),
        ("list_archive", {"category": "账单发票"}),
        ("list_archive", {"category": "账单发票", "date_from": bill_day, "date_to": bill_day}),
        ("list_archive", {"date_from": "2999-01-01"}),
    )
    first, again, moved, everything, bills, same_day, future = [ok(r) for r in results]

    assert Path(first["directory"]) == archive / "账单发票"
    assert len(first["files"]) == len(bill_files) >= 1
    for item, row in zip(first["files"], bill_files):
        path = Path(item["path"])
        assert path.parent == archive / "账单发票" and path.name == f"{bill_day}_{row['filename']}"
        assert path.read_bytes() == (demo_data / row["rel_path"]).read_bytes()
        assert path.read_bytes().startswith(b"%PDF")

    summary = Path(first["summary_path"])
    assert summary.is_file() and summary.parent == archive / "账单发票"
    assert summary.name.startswith(f"{bill_day}_") and summary.name.endswith("__eml_demo_09.summary.md")
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("<!-- mailagent-archive ")
    for fragment in ("- 分类：账单发票", "- 金额：128.50 CNY", "## 摘要", "## 附件", "## 正文摘录", "云杉云"):
        assert fragment in text

    assert again == first and snapshots[0] == snapshots[1]  # 重复归档幂等

    assert Path(moved["directory"]) == archive / "重要通知"
    docx = Path(moved["files"][0]["path"])
    assert docx.name == f"{lab_day}_实验报告模板_OS-Lab3_初版_.docx"
    assert docx.read_bytes().startswith(b"PK")

    assert {(f["category"], f["email_id"]) for f in everything["files"]} == {
        ("账单发票", "eml_demo_09"), ("重要通知", "eml_demo_06")
    }
    assert all(Path(f["path"]).is_file() for f in everything["files"])
    assert bills == same_day and {f["email_id"] for f in bills["files"]} == {"eml_demo_09"}
    assert future == {"files": []}
    assert not (demo_data.parent / "live").exists()


def test_archiver_never_overwrites_and_rejects_bad_input(demo_data, data_root, tmp_path):
    bill, bill_files = email_of("eml_demo_09")
    name, day = bill_files[0]["filename"], local_date(bill.date)
    forged = b'<!-- mailagent-archive {"email_id": "forged", "date": "2000-01-01", "files": []} -->\n'
    add_demo_email(
        demo_data, "eml_twin", bill.date,
        [(name, "attachments/twin/0.pdf", b"%PDF-other"), ("x.summary.md", "attachments/twin/1.md", forged)],
    )
    outside = data_root / "live" / "secret.txt"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"live secret")
    add_demo_email(demo_data, "eml_escape", bill.date, [("secret.txt", "../live/secret.txt", None)])

    _, _, results = talk(
        "file_archiver", data_root, tmp_path,
        ("archive_attachments", {"email_id": "eml_demo_09"}),
        ("archive_attachments", {"email_id": "eml_twin", "category": "账单发票"}),
        ("archive_attachments", {"email_id": "eml_escape"}),
        ("archive_attachments", {"email_id": "eml_demo_17"}),
        ("archive_attachments", {"email_id": "eml_missing"}),
        ("archive_attachments", {"email_id": "eml_demo_09", "category": "..\\..\\live"}),
        ("list_archive", {}),
        ("archive_attachments", {"email_id": "eml_twin"}),
    )
    original, twin = ok(results[0]), ok(results[1])
    stem, suffix = Path(name).stem, Path(name).suffix
    second = Path(twin["files"][0]["path"])
    assert second.name == f"{day}_{stem} (2){suffix}" and second.read_bytes() == b"%PDF-other"
    assert Path(original["files"][0]["path"]).read_bytes() == (demo_data / bill_files[0]["rel_path"]).read_bytes()
    assert Path(twin["files"][1]["path"]).name == f"{day}_x.attachment.md"  # 不能冒充摘要

    assert "拒绝访问" in failed(results[2])
    assert "没有附件" in failed(results[3])
    assert "邮件不存在" in failed(results[4])
    failed(results[5])
    assert {f["email_id"] for f in ok(results[6])["files"]} == {"eml_demo_09", "eml_twin"}
    assert Path(ok(results[7])["directory"]) == demo_data / "archive" / "未分类"
    assert not list((demo_data / "archive").rglob("*secret*"))
    assert tree(data_root / "live") == ["secret.txt"]


# =========================================================================== calendar_ics


def unfold(raw: bytes) -> list[str]:
    return raw.replace(b"\r\n ", b"").decode("utf-8").split("\r\n")


def test_calendar_writes_rfc5545_files_to_disk(demo_data, tmp_path):
    title = "秋招笔试; 机考, 路径 C:\\exam"
    description = "请提前 15 分钟进入考场。\n携带身份证; 关闭其他网页, 保持摄像头开启。" * 3
    url = "https://exam.example/start?ids=1,2;mode=a"
    written = {
        "title": title, "start": "2026-12-10T19:00:00+08:00", "end": "2026-12-10T21:00:00+08:00",
        "description": description, "email_id": "eml_demo_01", "location": "线上（牛客网）, 3 号考场", "url": url,
    }
    plain = {"title": "缴费截止", "start": "2026-12-20T09:30:00+08:00", "reminder_minutes": 0}

    _, _, results = talk(
        "calendar_ics", demo_data.parent, tmp_path,
        ("create_event", written),
        ("create_event", written),
        ("create_event", plain),
        ("create_event", {"title": "无时区", "start": "2026-12-10T19:00:00"}),
        ("create_event", {**plain, "end": "2026-12-19T09:30:00+08:00"}),
        ("create_event", {**plain, "url": "javascript:alert(1)"}),
        ("create_event", {**plain, "title": "   "}),
        ("create_event", {**plain, "email_id": "a\r\nATTENDEE:x"}),
        ("list_events", {}),
        ("list_events", {"date_from": "2026-12-15"}),
        ("list_events", {"date_to": "2026-12-15"}),
    )
    created, again, second = [ok(r) for r in results[:3]]
    calendar = demo_data / "calendar"
    path = Path(created["path"])
    assert path.is_file() and path.parent == calendar and path.suffix == ".ics"
    assert (again["uid"], again["path"]) == (created["uid"], created["path"])
    assert len(list(calendar.glob("*.ics"))) == 2

    raw = path.read_bytes()
    assert raw.startswith(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n") and raw.endswith(b"END:VCALENDAR\r\n")
    physical = raw[:-2].split(b"\r\n")
    assert all(len(line) <= 75 and b"\n" not in line and b"\r" not in line for line in physical)
    assert any(line.startswith(b" ") for line in physical)  # 确实发生了折行
    for line in physical:
        line.decode("utf-8")  # 折行不拆开多字节字符
    lines = unfold(raw)
    escaped_description = description.replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    for expected in (
        "BEGIN:VEVENT", f"UID:{created['uid']}", "DTSTART:20261210T110000Z", "DTEND:20261210T130000Z",
        "SUMMARY:秋招笔试\\; 机考\\, 路径 C:\\\\exam", f"DESCRIPTION:{escaped_description}",
        "LOCATION:线上（牛客网）\\, 3 号考场", f"URL:{url}", "X-MAILAGENT-EMAIL-ID:eml_demo_01",
        "BEGIN:VALARM", "TRIGGER:-PT60M", "END:VEVENT",
    ):
        assert expected in lines
    assert any(line.startswith("DTSTAMP:") for line in lines)

    other = unfold(Path(second["path"]).read_bytes())
    assert "BEGIN:VALARM" not in other
    assert "DTSTART:20261220T013000Z" in other and "DTEND:20261220T023000Z" in other  # 缺省时长 1 小时

    assert "时区" in failed(results[3])
    assert "晚于" in failed(results[4])
    assert "http" in failed(results[5])
    assert "title" in failed(results[6])
    failed(results[7])
    assert len(list(calendar.glob("*.ics"))) == 2

    everything, later, earlier = [ok(r)["events"] for r in results[8:]]
    assert [e["title"] for e in everything] == [title, "缴费截止"]
    assert [e["email_id"] for e in everything] == ["eml_demo_01", None]
    assert dt.datetime.fromisoformat(everything[0]["start"]) == dt.datetime.fromisoformat(written["start"])
    assert later == everything[1:] and earlier == everything[:1]


# =========================================================================== mail_tools


def test_mail_tools_search_read_summarize_and_draft(demo_data, tmp_path):
    interview, _ = email_of("eml_demo_02")
    before = database_dump()
    _, _, results = talk(
        "mail_tools", demo_data.parent, tmp_path,
        ("search_emails", {"limit": 100}),
        ("search_emails", {"category": "账单发票"}),
        ("search_emails", {"urgency": "high", "limit": 2}),
        ("search_emails", {"query": "云杉云 128.50"}),
        ("search_emails", {"account_id": "acc_demo_school", "category": "账单发票"}),
        ("search_emails", {"query": "%_不存在"}),
        ("get_email", {"email_id": "eml_demo_09"}),
        ("summarize_emails", {"email_ids": ["eml_demo_09", "eml_demo_01", "eml_demo_09"]}),
        ("draft_reply", {"email_id": "eml_demo_02"}),
        ("draft_reply", {"email_id": "eml_demo_02", "body": "我选 B 场次。", "tone": "concise"}),
        ("get_email", {"email_id": "eml_missing"}),
        ("summarize_emails", {"email_ids": []}),
        ("summarize_emails", {"email_ids": ["eml_demo_01", "eml_missing"]}),
        ("draft_reply", {"email_id": "eml_demo_02", "tone": "rude"}),
        ("search_emails", {"limit": 0}),
    )
    everything, bills, urgent, keyword, school, nothing, full, digest, templated, custom = [
        ok(r) for r in results[:10]
    ]

    assert everything["total"] == len(everything["items"]) == 20
    assert {i["account_id"] for i in everything["items"]} == DEMO_ACCOUNTS
    dates = [dt.datetime.fromisoformat(i["date"]) for i in everything["items"]]
    assert dates == sorted(dates, reverse=True)
    assert bills["total"] == 4 and {i["account_id"] for i in bills["items"]} == DEMO_ACCOUNTS  # 跨邮箱聚合
    assert (urgent["total"], len(urgent["items"])) == (6, 2)
    assert "eml_demo_09" in [i["email_id"] for i in keyword["items"]]
    assert [i["email_id"] for i in school["items"]] == ["eml_demo_11"]
    assert nothing == {"total": 0, "items": []}

    assert full["ai"]["amount"] == {"value": 128.5, "currency": "CNY"}
    assert full["attachments"][0]["filename"].endswith(".pdf") and "128.50" in full["body_text"]

    assert digest["count"] == 2
    assert [i["email_id"] for i in digest["items"]] == ["eml_demo_01", "eml_demo_09"]  # 紧急的排前面
    assert "金额：128.50 CNY" in digest["digest_markdown"]
    assert all(" ".join(i["subject"].split()) in digest["digest_markdown"] for i in digest["items"])

    assert templated["to"] == interview.sender.address
    assert templated["subject"] == "Re: " + " ".join(interview.subject.split())
    assert interview.sender.name in templated["body"] and "【" in templated["body"]
    assert custom["body"] == "我选 B 场次。"

    assert "邮件不存在" in failed(results[10])
    for result in results[11:]:
        failed(result)

    assert database_dump() == before  # 全部只读
    assert not (demo_data / "drafts").exists() or tree(demo_data / "drafts") == []


def test_mail_tools_reads_the_database_while_the_app_is_writing(demo_data, tmp_path):
    holder = sqlite3.connect(demo_data / "mailagent.db")
    try:
        holder.execute("UPDATE emails SET subject = '已提交的新主题' WHERE id = 'eml_demo_09'")
        holder.commit()
        assert (demo_data / "mailagent.db-wal").stat().st_size > 0  # 数据还只在 WAL 里
        holder.execute("UPDATE emails SET subject = '尚未提交' WHERE id = 'eml_demo_09'")
        _, _, results = talk("mail_tools", demo_data.parent, tmp_path, ("get_email", {"email_id": "eml_demo_09"}))
        assert ok(results[0])["subject"] == "已提交的新主题"
    finally:
        holder.close()


def test_mail_tools_without_a_database_fails_clearly(data_root, tmp_path):
    _, _, results = talk("mail_tools", data_root, tmp_path, ("search_emails", {}))
    assert "还没有邮件数据库" in failed(results[0])
    assert not (data_root / "live").exists()


# =========================================================================== 工作区


def test_servers_follow_a_workspace_switch_within_one_session(demo_data, data_root, tmp_path):
    with connect(Workspace.LIVE) as conn:
        account = accounts.create_account(
            conn, email="real@school.example", display_name="真实账号", provider=AccountProvider.SCHOOL,
            imap_host="imap.school.example", imap_port=993, username="real@school.example",
        )
        emails.insert_email(
            conn,
            emails.NewEmail(id="eml_real", account_id=account.id, message_id="<real@t.example>",
                            date=dt.datetime.now(dt.timezone.utc), subject="真实邮件"),
            [],
        )

    def to_live():
        db.set_active_workspace(Workspace.LIVE)

    def to_demo():
        db.set_active_workspace(Workspace.DEMO)

    _, _, results = talk(
        "mail_tools", data_root, tmp_path,
        ("search_emails", {}), to_live,
        ("search_emails", {}),
        ("get_email", {"email_id": "eml_demo_09"}), to_demo,
        ("search_emails", {}),
    )
    assert ok(results[0])["total"] == 20
    assert [i["email_id"] for i in ok(results[1])["items"]] == ["eml_real"]
    failed(results[2])
    assert ok(results[3])["total"] == 20

    event = {"title": "同一标题", "start": "2026-12-12T10:00:00+08:00"}
    _, _, results = talk(
        "calendar_ics", data_root, tmp_path,
        ("create_event", event), to_live,
        ("create_event", event),
        ("list_events", {}), to_demo,
    )
    in_demo, in_live = Path(ok(results[0])["path"]), Path(ok(results[1])["path"])
    assert in_demo.parent == demo_data / "calendar" and in_live.parent == data_root / "live" / "calendar"
    assert [e["path"] for e in ok(results[2])["events"]] == [str(in_live)]
