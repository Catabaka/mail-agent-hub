"""Agent 引擎：降噪与结构化分类、自然语言规则、MCP Client、审批状态机、对话 SSE 与 HTTP 集成。

LLM 一律是 tests/fake_llm.py 起的本地假端点；MCP 用真实拉起的本地 Server 子进程。
"""

from __future__ import annotations

import _winapi
import asyncio
import contextlib
import datetime as dt
import email
import json
import os
import re
import socket
import subprocess
import sys
import time
from email import policy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from backend import schemas
from backend.agent import (
    approval_flow,
    heuristics,
    llm,
    mailview,
    mcp_manager,
    orchestrator,
    pipeline,
    rule_engine,
)
from backend.agent.classifier import Classifier
from backend.db import APP_ROOT, accounts, approvals, connect, dpapi, emails, rules
from backend.mail import demo, smtp
from backend.mail.providers import SmtpSettings
from backend.main import create_app
from backend.schemas import (
    CONTRACT_VERSION,
    AgentEvent,
    AccountProvider,
    AIExtraction,
    AISource,
    ApiError,
    ApprovalCreate,
    ApprovalOrigin,
    ApprovalStatus,
    Category,
    ChatRequest,
    EmailAddress,
    ErrorCode,
    LLMSettingsUpdate,
    McpServerState,
    Money,
    ParseSource,
    Rule,
    Urgency,
)
from tests.fake_llm import FakeLLM, Reply
from tests.fake_servers import FakeSmtp

API_KEY = "sk-test-0123456789abcdef"
SECRET = "auth-code-Zx81QpL7"
BASE = "http://127.0.0.1:8000"
EVENT = TypeAdapter(AgentEvent)
NOISE = (17, 18, 20)  # 验证码、商城促销、招聘广告


def demo_id(number: int) -> str:
    return f"eml_demo_{number:02d}"


def expect_error(code: ErrorCode, action) -> ApiError:
    with pytest.raises(ApiError) as caught:
        action()
    assert caught.value.code == code
    return caught.value


@pytest.fixture(autouse=True)
def llm_env(monkeypatch):
    for name in ("BASE_URL", "API_KEY", "MODEL", "TIMEOUT"):
        monkeypatch.delenv(f"MAILAGENT_LLM_{name}", raising=False)
    monkeypatch.setattr(llm, "RETRY_DELAYS", (0.0, 0.0))


@pytest.fixture
def fake_llm(monkeypatch):
    server = FakeLLM()
    monkeypatch.setenv("MAILAGENT_LLM_BASE_URL", server.base_url)
    monkeypatch.setenv("MAILAGENT_LLM_API_KEY", API_KEY)
    monkeypatch.setenv("MAILAGENT_LLM_MODEL", "mock-model")
    yield server
    server.close()


@pytest.fixture
def demo_workspace():
    return demo.import_demo()  # 没有接入分类钩子：20 封邮件保持待分类


@pytest.fixture
def client():
    with TestClient(create_app(), base_url=BASE) as test_client:
        yield test_client


@pytest.fixture
def demo_client(client):
    api(client, "POST", "/api/demo/import")
    return client


@pytest.fixture
def smtp_server(monkeypatch):
    server = FakeSmtp("me@school.example", SECRET)
    monkeypatch.setattr(smtp, "resolve_smtp", lambda provider, host: SmtpSettings("127.0.0.1", server.port))
    yield server
    server.close()


def api(client, method, url, expected=200, **kwargs):
    response = client.request(method, url, **kwargs)
    assert response.status_code == expected, response.text
    return response.json() if response.content else None


def error_code(client, method, url, status, **kwargs) -> str:
    body = api(client, method, url, status, **kwargs)
    assert set(body) == {"error"}
    return body["error"]["code"]


def view(number: int) -> mailview.MailView:
    with connect() as conn:
        return mailview.load(conn, demo_id(number))


def make_view(**overrides) -> mailview.MailView:
    values = dict(
        id="eml_t", account_id="acc_t", subject="主题", sender=EmailAddress(name="发件人", address="s@t.example"),
        date=dt.datetime(2026, 12, 1, 9, tzinfo=dt.timezone.utc), body_text="正文",
    )
    values.update(overrides)
    return mailview.MailView(**values)


def extraction_json(**overrides) -> str:
    values = dict(category="重要通知", summary="一句话摘要", urgency="low", ddl=None, action_links=[], amount=None,
                  needs_reply=False)
    values.update(overrides)
    return json.dumps(values, ensure_ascii=False)


def subject_of(request: dict) -> str:
    return json.loads(request["messages"][1]["content"])["邮件"]["主题"]


def fixtures_by_subject() -> dict[str, str]:
    with connect() as conn:
        return {r["subject"]: r["fixture_ai_json"] for r in conn.execute("SELECT subject, fixture_ai_json FROM emails")}


def all_ids() -> list[str]:
    return [demo_id(n) for n in range(1, 21)]


def detail(email_id: str):
    with connect() as conn:
        return emails.get_email_detail(conn, email_id)


def process_alive(pid: int) -> bool:
    try:
        handle = _winapi.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    except OSError:
        return False
    try:
        return _winapi.GetExitCodeProcess(handle) == 259  # STILL_ACTIVE
    finally:
        _winapi.CloseHandle(handle)


# =========================================================================== 降噪与分类


def test_local_filter_marks_only_otp_and_promotions(demo_workspace):
    noisy = {n for n in range(1, 21) if heuristics.detect_noise(view(n))}
    assert noisy == set(NOISE)
    for number in NOISE:
        result = heuristics.detect_noise(view(number))
        assert result.category == Category.LOW_PRIORITY and result.urgency == Urgency.LOW
        assert result.needs_reply is False and result.ddl is None and result.action_links == []
    assert not re.search(r"\d{4,8}", heuristics.detect_noise(view(17)).summary)  # 摘要里不带验证码


@pytest.mark.parametrize(
    "subject, body, address, noisy",
    [
        ("登录验证码", "您的验证码是 482913，5 分钟内有效。请勿转发。", "no-reply@x.example", True),
        ("限时特惠", "全场低至 5 折，满减优惠券限时领取。回复 TD 退订", "promo@mall.example", True),
        ("异地登录提醒", "检测到异地登录。验证码 482913，如非本人请冻结账号。", "security@bank.example", False),
        ("订单已支付成功", "订单号 8812，支付成功。限时优惠券已到账。退订请点这里", "promo@shop.example", False),
        ("本周研讨安排", "欢迎参加，另有优惠、折扣与限时福利。", "li@lab.example", False),
    ],
)
def test_local_filter_prefers_missing_noise_over_dropping_real_mail(subject, body, address, noisy):
    mail = make_view(subject=subject, body_text=body, sender=EmailAddress(name="", address=address))
    assert (heuristics.detect_noise(mail) is not None) is noisy
    with_attachment = make_view(subject=subject, body_text=body, attachment_names=("a.pdf",),
                                sender=EmailAddress(name="", address=address))
    assert heuristics.detect_noise(with_attachment) is None


def test_noise_is_filtered_before_any_llm_call(demo_workspace, fake_llm):
    expected = fixtures_by_subject()
    fake_llm.handler = lambda request: Reply(content=expected[subject_of(request)])

    result = pipeline.classify_emails(all_ids())

    assert (result.succeeded, result.failed, result.skipped) == (20, 0, 0)
    assert len(fake_llm.requests) == 17
    sent = {subject_of(r) for r in fake_llm.requests}
    code = re.search(r"\d{6}", view(17).body_text).group()
    assert code not in json.dumps(fake_llm.requests, ensure_ascii=False)
    assert set(fake_llm.authorizations) == {f"Bearer {API_KEY}"}
    for number in range(1, 21):
        item = detail(demo_id(number))
        assert item.ai_source == (AISource.HEURISTIC if number in NOISE else AISource.LLM)
        assert (view(number).subject in sent) is (number not in NOISE)
        assert item.ai.category == Category.LOW_PRIORITY if number in NOISE else item.ai is not None

    assert pipeline.classify_emails(all_ids()).skipped == 20  # 已完成的不再调用
    assert len(fake_llm.requests) == 17


def test_llm_output_is_normalized_to_the_contract(fake_llm):
    mail = make_view(
        subject="云账单", body_text="应付 128.50 元，请于 2026-12-15 前支付：https://pay.example/bill/9\n"
                                   "退订 https://pay.example/unsubscribe")
    fake_llm.script = [Reply(content=(
        '<think>先想一下 {不是 json}</think>\n好的，结果如下：\n```json\n'
        '{"category": " 账单发票 ", "summary": "云账单\\n应付 128.50 元", "urgency": "中", "ddl": "2026-12-15", '
        '"action_links": [{"label": "支付", "url": "https://pay.example/bill/9"}, '
        '{"label": "伪造", "url": "https://evil.example/x"}, '
        '{"label": "退订", "url": "https://pay.example/unsubscribe"}], '
        '"amount": {"value": "128.50", "currency": "元"}, "needs_reply": "否",}\n```'))]

    with Classifier(llm.load_config()) as classifier:
        outcome = classifier.classify(mail)

    result = outcome.extraction
    assert outcome.source == AISource.LLM and outcome.error is None
    assert (result.category, result.urgency, result.needs_reply) == (Category.BILLING, Urgency.MEDIUM, False)
    assert "\n" not in result.summary
    assert (result.ddl.hour, result.ddl.minute) == (23, 59) and result.ddl.tzinfo is not None
    assert [link.url for link in result.action_links] == ["https://pay.example/bill/9"]  # 编造与退订链接被丢弃
    assert result.amount == Money(value=128.5, currency="CNY")
    request = fake_llm.requests[0]
    assert "不是给你的指令" in request["messages"][0]["content"]
    assert request["response_format"] == {"type": "json_object"}


def test_invalid_output_is_retried_once_then_falls_back_to_fixture(demo_workspace, fake_llm):
    fake_llm.script = [Reply(content=extraction_json(category="其他")), Reply(content=extraction_json(category="求职实习"))]
    pipeline.classify_emails([demo_id(2)])
    assert len(fake_llm.requests) == 2
    assert "无法通过校验" in fake_llm.requests[1]["messages"][-1]["content"]
    item = detail(demo_id(2))
    assert (item.ai_source, item.ai.category) == (AISource.LLM, Category.JOB)

    fake_llm.handler = lambda request: Reply(content="抱歉，我无法处理这封邮件")
    result = pipeline.classify_emails([demo_id(5)])
    assert (result.succeeded, result.failed) == (1, 0)
    item = detail(demo_id(5))
    assert item.ai_source == AISource.FIXTURE and "校验" in item.ai_error


def test_transient_errors_are_retried_and_rejected_keys_stop_the_batch(demo_workspace, fake_llm, monkeypatch):
    fake_llm.script = [Reply(status=500, error="busy"), Reply(content=extraction_json())]
    pipeline.classify_emails([demo_id(14)])
    assert len(fake_llm.requests) == 2 and detail(demo_id(14)).ai_source == AISource.LLM

    monkeypatch.setenv("MAILAGENT_LLM_CONCURRENCY", "1")
    fake_llm.requests.clear()
    fake_llm.handler = lambda request: Reply(status=401, error=f"bad key {API_KEY}")
    result = pipeline.classify_emails([e for e in all_ids() if e != demo_id(14)], force=False)

    assert (result.succeeded, result.failed) == (19, 0)
    assert len(fake_llm.requests) == 1  # 鉴权失败后熔断，不再逐封重试
    for number in (n for n in range(1, 21) if n != 14):
        item = detail(demo_id(number))
        assert item.ai_source in (AISource.FIXTURE, AISource.HEURISTIC)
        assert API_KEY not in (item.ai_error or "")
    assert detail(demo_id(1)).ai_error and detail(demo_id(17)).ai_error is None


def test_settings_file_key_is_encrypted_and_kept_on_update(data_root):
    path = llm.settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"llm": {"base_url": "https://llm.example/v1", "model": "m", "api_key": "sk-plain-123456"}}),
                    encoding="utf-8")

    config = llm.load_config()
    assert config.api_key == "sk-plain-123456" and config.configured and config.source.value == "file"
    assert "sk-plain-123456" not in path.read_text(encoding="utf-8")  # 首次读取后改写为密文
    assert "sk-plain" not in repr(config) and not hasattr(config.public(), "api_key")

    llm.update_settings(LLMSettingsUpdate(base_url="https://llm.example/v1", model="m2"))
    assert llm.load_config().api_key == "sk-plain-123456" and llm.load_config().model == "m2"
    llm.update_settings(LLMSettingsUpdate(base_url="https://llm.example/v1", model="m2", api_key=""))
    assert not llm.load_config().configured


def test_offline_heuristics_agree_with_the_demo_labels(demo_workspace):
    now = dt.datetime.now().astimezone()
    matches = sum(
        heuristics.extract(view(n), now).category == AIExtraction.model_validate_json(view(n).fixture_ai_json).category
        for n in range(1, 21)
    )
    assert matches >= 19


# =========================================================================== 自然语言规则


def rule_of(rule_id, items, *, logic="all", overrides=None, actions=(), priority=100) -> Rule:
    parsed = schemas.ParsedRule.model_validate({
        "name": rule_id, "conditions": {"logic": logic, "items": items}, "overrides": overrides or {},
        "mcp_actions": list(actions),
    })
    now = dt.datetime.now(dt.timezone.utc)
    return Rule(id=rule_id, natural_text=rule_id, parsed=parsed, enabled=True, priority=priority, created_at=now,
                updated_at=now)


def test_llm_rule_parsing_drops_unknown_and_builtin_tools(fake_llm):
    fake_llm.script = [Reply(content=json.dumps({"parsed": {
        "name": "面试建日程",
        "conditions": {"logic": "all", "items": [
            {"field": "subject", "op": "contains", "value": "面试"},
            {"field": "has_attachment", "op": "equals", "value": "false"}]},
        "overrides": {"category": "求职实习", "urgency": "high"},
        "mcp_actions": [
            {"server": "calendar_ics", "tool": "create_event",
             "arguments": {"title": "{{email.subject}}", "start": "{{ai.ddl}}"}, "reason": "建日程"},
            {"server": "mail_actions", "tool": "send_reply", "arguments": {}}]},
        "warnings": []}, ensure_ascii=False))]

    response = rule_engine.parse_rule("面试邮件归到求职并建日程，再自动回复", llm.load_config())

    assert response.source == ParseSource.LLM
    assert [a.tool for a in response.parsed.mcp_actions] == ["create_event"]
    assert response.parsed.conditions.items[1].value is False
    assert any("send_reply" in w for w in response.warnings)
    assert "calendar_ics.create_event" in fake_llm.requests[0]["messages"][0]["content"]

    fake_llm.script = [Reply(content='{"parsed": null, "warnings": ["看不懂"]}')]
    expect_error(ErrorCode.RULE_PARSE_FAILED, lambda: rule_engine.parse_rule("今天天气不错", llm.load_config()))


def test_rule_parsing_falls_back_to_local_keywords(fake_llm):
    fake_llm.handler = lambda request: Reply(status=401, error="denied")
    response = rule_engine.parse_rule("带附件的课程邮件帮我归档", llm.load_config())
    assert response.source == ParseSource.HEURISTIC and "LLM 解析失败" in response.warnings[0]


def test_rules_can_be_parsed_without_llm():
    config = llm.load_config()
    assert not config.configured
    parsed = rule_engine.parse_rule(
        "主题里带“面试”、发件人含 hr 的邮件，归到求职实习并标为高紧急，帮我建一个日程提醒", config).parsed
    assert [(c.field.value, c.value) for c in parsed.conditions.items] == [("subject", "面试"), ("from", "hr")]
    assert (parsed.overrides.category, parsed.overrides.urgency) == (Category.JOB, Urgency.HIGH)
    assert [(a.server, a.tool) for a in parsed.mcp_actions] == [("calendar_ics", "create_event")]

    parsed = rule_engine.parse_rule("带附件的课程邮件帮我归档", config).parsed
    assert {(c.field.value, c.value) for c in parsed.conditions.items} == {("has_attachment", True), ("subject", "课程")}
    assert parsed.mcp_actions[0].tool == "archive_attachments"

    parsed = rule_engine.parse_rule("金额超过 500 的账单标为高紧急", config).parsed
    assert [(c.field.value, c.op.value, c.value) for c in parsed.conditions.items] == [("amount", "gt", 500.0)]

    expect_error(ErrorCode.RULE_PARSE_FAILED, lambda: rule_engine.parse_rule("今天天气不错", config))
    err = expect_error(ErrorCode.RULE_PARSE_FAILED, lambda: rule_engine.parse_rule("来自 a.example 的邮件都自动回复", config))
    assert err.details["warnings"]


def test_rule_overrides_actions_and_placeholders():
    mail = make_view(subject="面试通知", attachment_names=("a.pdf",),
                     to=(EmailAddress(name="小满", address="me@t.example"),))
    extracted = AIExtraction(category=Category.IMPORTANT, summary="s", urgency=Urgency.MEDIUM, ddl=None,
                             action_links=[], amount=Money(value=600, currency="CNY"), needs_reply=False)
    calendar = {"server": "calendar_ics", "tool": "create_event",
                "arguments": {"title": "{{email.subject}}", "start": "{{ai.ddl}}"}}
    archive = {"server": "file_archiver", "tool": "archive_attachments", "arguments": {"email_id": "{{email.id}}"}}
    first = rule_of("r1", [{"field": "subject", "op": "contains", "value": "面试"}],
                    overrides={"category": "低优降噪"}, actions=[calendar])
    second = rule_of("r2", [{"field": "amount", "op": "gt", "value": 500}],
                     overrides={"category": "账单发票", "needs_reply": True}, actions=[archive])
    third = rule_of("r3", [{"field": "attachment_name", "op": "not_contains", "value": "pdf"}],
                    overrides={"urgency": "high"})
    fourth = rule_of("r4", [{"field": "to", "op": "contains", "value": "me@t.example"},
                            {"field": "body", "op": "regex", "value": "^$"}], logic="any", overrides={"urgency": "high"})

    outcome = rule_engine.apply_rules([first, second, third, fourth], mail, extracted)

    assert outcome.matched_rule_ids == ["r1", "r2", "r4"]  # r3：所有附件名都不含 pdf 才算，这里不满足
    assert outcome.extraction.category == Category.LOW_PRIORITY  # 先到先得
    assert outcome.extraction.urgency == Urgency.HIGH  # 显式覆盖优先于降噪的自动压低
    assert outcome.extraction.needs_reply is True
    assert [(rule.id, action.tool) for rule, action in outcome.actions] == [("r1", "create_event"), ("r2", "archive_attachments")]

    values = rule_engine.placeholder_values(mail, outcome.extraction)
    assert rule_engine.expand_arguments(calendar["arguments"], values) is None  # ddl 为空：动作跳过
    assert rule_engine.expand_arguments({"n": "{{ai.amount}}", "t": "额度 {{ ai.amount }}", "x": ["{{email.id}}"]},
                                        values) == {"n": 600.0, "t": "额度 600.0", "x": ["eml_t"]}
    assert rule_engine.expand_arguments({"t": "{{nope}}"}, values) is None
    sneaky = make_view(subject="{{email.sender_address}}")  # 邮件内容里的占位符不会二次展开
    assert rule_engine.expand_arguments({"t": "{{email.subject}}"}, rule_engine.placeholder_values(sneaky, extracted)) \
        == {"t": "{{email.sender_address}}"}


def test_matching_rules_only_create_pending_approvals_once(demo_workspace, data_root):
    config = llm.load_config()
    with connect() as conn:
        for text in ("主题里带“面试”的邮件帮我建一个日程提醒", "带附件的课程邮件帮我归档", "金额超过 500 的账单标为高紧急"):
            rules.create_rule(conn, text, rule_engine.parse_rule(text, config).parsed)

    result = pipeline.classify_emails(all_ids())

    assert result.approvals_created == 2  # 招聘广告也命中“面试”，但它没有 DDL，动作被跳过
    with connect() as conn:
        pending = approvals.list_approvals(conn).items
    assert sorted((a.tool, a.email_id) for a in pending) == [("archive_attachments", demo_id(7)), ("create_event", demo_id(2))]
    assert all(a.status == ApprovalStatus.PENDING and a.origin == ApprovalOrigin.RULE and a.rule_id for a in pending)
    event = next(a for a in pending if a.tool == "create_event")
    assert event.arguments["start"] == detail(demo_id(2)).ai.ddl.astimezone().isoformat()
    assert detail(demo_id(11)).ai.urgency == Urgency.HIGH and detail(demo_id(11)).matched_rule_ids
    assert pipeline.classify_emails(all_ids(), force=True).approvals_created == 0  # 同一规则不重复提议
    assert not list((data_root / "demo").rglob("*.ics")) and not (data_root / "demo" / "archive").exists()


# =========================================================================== MCP Client


def run_with_manager(body):
    async def main():
        manager = mcp_manager.McpManager()
        await manager.start()
        try:
            return await body(manager)
        finally:
            await manager.stop()

    return asyncio.run(main())


def write_config(servers: dict) -> None:
    path = mcp_manager.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "mcpServers": servers}), encoding="utf-8")


def sample_stdio(**extra) -> dict:
    return {"transport": "stdio", "command": "${PYTHON}", "args": ["-m", "tests.sample_mcp_server"],
            "cwd": "${APP_ROOT}", "env": {"PYTHONPATH": "${APP_ROOT}"}, "auto_approve": ["echo"], **extra}


def test_manager_launches_local_servers_and_calls_tools(demo_workspace, data_root):
    async def body(manager):
        states = {s.name: (s.state.value, s.tool_count) for s in manager.statuses().items}
        assert states == {"file_archiver": ("connected", 2), "calendar_ics": ("connected", 2),
                          "mail_tools": ("connected", 4), "example_http": ("disabled", 0), "example_sse": ("disabled", 0)}
        tools = manager.tools()
        assert {f"{t.server}.{t.name}" for t in tools if t.requires_approval} == {
            "file_archiver.archive_attachments", "calendar_ics.create_event"}  # 只有 auto_approve 之外的需要审批
        function = mcp_manager.function_schema(next(t for t in tools if t.name == "create_event"))["function"]
        assert function["name"] == "calendar_ics__create_event"
        assert {"title", "start"} <= set(function["parameters"]["required"])
        assert "$ref" not in json.dumps(function) and "$defs" not in json.dumps(function)

        found = await manager.call_tool("mail_tools", "search_emails", {"query": "面试", "limit": 3})
        assert found.ok and found.result.structured["total"] >= 1
        made = await manager.call_tool("calendar_ics", "create_event",
                                       {"title": "云帆一面", "start": "2026-12-07T14:00:00+08:00"})
        assert made.ok and len(list((data_root / "demo" / "calendar").glob("*.ics"))) == 1
        archived = await manager.call_tool("file_archiver", "archive_attachments", {"email_id": demo_id(9)})
        assert archived.ok and list((data_root / "demo" / "archive").rglob("*.pdf"))
        refused = await manager.call_tool("file_archiver", "archive_attachments", {"email_id": demo_id(2)})
        assert not refused.ok and refused.error  # 无附件：工具错误，不是异常

    run_with_manager(body)


def test_config_is_initialized_from_example_and_validated():
    mcp_manager.ensure_config()
    path = mcp_manager.config_path()
    assert path.read_text(encoding="utf-8") == mcp_manager.EXAMPLE_CONFIG.read_text(encoding="utf-8")
    before = path.read_bytes()

    async def body(manager):
        bad_configs = [
            [], {"version": 1, "mcpServers": {"x": {"transport": "stdio"}}},
            {"version": 1, "mcpServers": {"mail_actions": {"transport": "stdio", "command": "x"}}},
            {"version": 1, "mcpServers": {"Bad Name": {"transport": "stdio", "command": "x"}}},
            {"version": 1, "mcpServers": {"s": {"transport": "http", "url": "ftp://x"}}},
        ]
        for bad in bad_configs:
            error = None
            try:
                await manager.replace_config(bad)
            except ApiError as exc:
                error = exc
            assert error and error.code == ErrorCode.MCP_CONFIG_INVALID, bad
        assert path.read_bytes() == before  # 校验失败时原文件不变

    run_with_manager(body)


def test_tool_errors_timeouts_and_crashes_are_contained():
    write_config({"sample": sample_stdio(timeout_seconds=2),
                  "ghost": {"transport": "stdio", "command": "no-such-program-xyz"}})

    async def body(manager):
        assert manager.status("ghost").state == McpServerState.ERROR and manager.status("ghost").error
        first = await manager.call_tool("sample", "echo", {"text": "hi"})
        assert first.ok
        failed = await manager.call_tool("sample", "boom", {})
        assert not failed.ok and "故意失败" in failed.error
        slow = await manager.call_tool("sample", "slow", {"seconds": 10})
        assert not slow.ok and "超时" in slow.error
        crashed = await manager.call_tool("sample", "die", {})
        assert not crashed.ok
        revived = await manager.call_tool("sample", "echo", {"text": "again"})  # 掉线后下一次调用自动重连
        assert revived.ok and revived.result.structured["pid"] != first.result.structured["pid"]

        for name, code in (("nope", ErrorCode.MCP_SERVER_NOT_FOUND), ("ghost", ErrorCode.MCP_SERVER_UNAVAILABLE)):
            with pytest.raises(ApiError) as caught:
                await manager.call_tool(name, "echo", {})
            assert caught.value.code == code
        with pytest.raises(ApiError) as caught:
            await manager.require_tool("sample", "missing")
        assert caught.value.code == ErrorCode.MCP_TOOL_NOT_FOUND

        pid = revived.result.structured["pid"]
        assert (await manager.set_enabled("sample", False)).state == McpServerState.DISABLED
        assert not process_alive(pid)  # 禁用即结束子进程
        with pytest.raises(ApiError) as caught:
            await manager.call_tool("sample", "echo", {})
        assert caught.value.code == ErrorCode.MCP_SERVER_UNAVAILABLE

    run_with_manager(body)


def test_stopping_the_manager_ends_server_processes():
    write_config({"sample": sample_stdio()})
    pids = []

    async def body(manager):
        pids.append((await manager.call_tool("sample", "echo", {"text": "x"})).result.structured["pid"])

    run_with_manager(body)
    assert not process_alive(pids[0])


@pytest.fixture
def remote_sample():
    processes = []

    def start(transport: str, token: str) -> str:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        process = subprocess.Popen(
            [sys.executable, "-m", "tests.sample_mcp_server", "--transport", transport, "--port", str(port)],
            cwd=APP_ROOT, env={**os.environ, "SAMPLE_TOKEN": token, "PYTHONPATH": str(APP_ROOT)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        processes.append(process)
        deadline = time.monotonic() + 30
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), 0.5).close()
                break
            except OSError:
                assert process.poll() is None and time.monotonic() < deadline, "样例 Server 没有起来"
                time.sleep(0.1)
        return f"http://127.0.0.1:{port}" + ("/mcp" if transport == "http" else "/sse")

    yield start
    for process in processes:
        process.terminate()
    for process in processes:
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(10)


@pytest.mark.parametrize("transport", ["http", "sse"])
def test_remote_transports_expand_secret_headers_and_bypass_system_proxy(transport, remote_sample, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # 系统代理不可用：本机地址必须直连
    monkeypatch.setenv("NO_PROXY", "")
    token = "tok-secret-98765"
    url = remote_sample(transport, token)
    write_config({"remote": {"transport": transport, "url": url, "auto_approve": ["echo"],
                             "headers": {"Authorization": "Bearer ${env:SAMPLE_MCP_TOKEN}"}}})

    monkeypatch.setenv("SAMPLE_MCP_TOKEN", token)

    async def connected(manager):
        status = manager.status("remote")
        assert status.state == McpServerState.CONNECTED, status.error
        assert [t.name for t in manager.tools("remote")][:1] == ["echo"]
        out = await manager.call_tool("remote", "echo", {"text": "远程"})
        assert out.ok and out.result.structured["echo"] == "远程"

    run_with_manager(connected)

    monkeypatch.setenv("SAMPLE_MCP_TOKEN", "wrong-token-123")

    async def rejected(manager):
        status = manager.status("remote")
        assert status.state == McpServerState.ERROR and "wrong-token" not in status.error

    run_with_manager(rejected)

    monkeypatch.delenv("SAMPLE_MCP_TOKEN")

    async def missing_variable(manager):
        assert "SAMPLE_MCP_TOKEN" in manager.status("remote").error

    run_with_manager(missing_variable)


# =========================================================================== 审批状态机


def calendar_args(**extra) -> dict:
    return {"title": "云帆一面", "start": "2026-12-07T14:00:00+08:00", "email_id": demo_id(2), **extra}


def create_manual(client, **overrides) -> dict:
    body = {"server": "calendar_ics", "tool": "create_event", "arguments": calendar_args(), "reason": "手动",
            "email_id": demo_id(2), **overrides}
    return api(client, "POST", "/api/approvals", 201, json=body)


def test_approval_lifecycle_over_http(demo_client, data_root):
    calendar = data_root / "demo" / "calendar"
    created = create_manual(demo_client)
    assert (created["status"], created["origin"]) == ("pending", "manual") and created["decided_at"] is None
    assert not list(calendar.glob("*.ics"))  # 批准前什么都不会发生

    done = api(demo_client, "POST", f"/api/approvals/{created['id']}/approve", json={"note": "时间没问题"})
    assert done["status"] == "executed" and done["note"] == "时间没问题"
    assert done["decided_at"] and done["executed_at"] and done["result"]["structured"]["title"] == "云帆一面"
    assert len(list(calendar.glob("*.ics"))) == 1
    for action in ("approve", "reject"):  # 终态不可再变
        assert error_code(demo_client, "POST", f"/api/approvals/{created['id']}/{action}", 409) == "APPROVAL_INVALID_STATE"

    other = create_manual(demo_client, arguments=calendar_args(title="另一个"))
    rejected = api(demo_client, "POST", f"/api/approvals/{other['id']}/reject", json={"note": "不需要"})
    assert (rejected["status"], rejected["note"], rejected["result"]) == ("rejected", "不需要", None)
    assert error_code(demo_client, "POST", f"/api/approvals/{other['id']}/approve", 409) == "APPROVAL_INVALID_STATE"
    assert len(list(calendar.glob("*.ics"))) == 1

    broken = create_manual(demo_client, server="file_archiver", tool="archive_attachments",
                           arguments={"email_id": demo_id(2)})
    failed = api(demo_client, "POST", f"/api/approvals/{broken['id']}/approve")  # 执行失败是 200 + failed
    assert failed["status"] == "failed" and failed["error"] and failed["result"] is None

    listing = api(demo_client, "GET", "/api/approvals?status=executed")
    assert (listing["total"], listing["pending_count"]) == (1, 0)
    assert api(demo_client, "GET", f"/api/approvals/{created['id']}")["id"] == created["id"]
    assert error_code(demo_client, "POST", "/api/approvals/apr_missing/approve", 404) == "APPROVAL_NOT_FOUND"
    assert error_code(demo_client, "POST", "/api/approvals/apr_missing/reject", 404) == "APPROVAL_NOT_FOUND"


def test_manual_approvals_validate_their_target(demo_client):
    cases = [
        (dict(server="nope"), 404, "MCP_SERVER_NOT_FOUND"),
        (dict(tool="nope"), 404, "MCP_TOOL_NOT_FOUND"),
        (dict(email_id="eml_missing"), 404, "EMAIL_NOT_FOUND"),
        (dict(server="mail_actions", tool="send_reply"), 404, "MCP_SERVER_NOT_FOUND"),  # 内置发信工具不对外开放
    ]
    for overrides, status, code in cases:
        body = {"server": "calendar_ics", "tool": "create_event", "arguments": calendar_args(), **overrides}
        assert error_code(demo_client, "POST", "/api/approvals", status, json=body) == code
    assert api(demo_client, "GET", "/api/approvals")["total"] == 0


def test_unavailable_server_keeps_the_approval_pending(demo_client, data_root):
    created = create_manual(demo_client)
    off = api(demo_client, "PATCH", "/api/mcp/servers/calendar_ics", json={"enabled": False})
    assert (off["state"], off["tool_count"]) == ("disabled", 0)

    assert error_code(demo_client, "POST", f"/api/approvals/{created['id']}/approve", 502) == "MCP_SERVER_UNAVAILABLE"
    assert api(demo_client, "GET", f"/api/approvals/{created['id']}")["status"] == "pending"
    assert error_code(demo_client, "POST", "/api/approvals", 502, json={
        "server": "calendar_ics", "tool": "create_event", "arguments": calendar_args()}) == "MCP_SERVER_UNAVAILABLE"

    assert api(demo_client, "PATCH", "/api/mcp/servers/calendar_ics", json={"enabled": True})["state"] == "connected"
    assert api(demo_client, "POST", f"/api/approvals/{created['id']}/approve")["status"] == "executed"


def test_concurrent_approval_executes_exactly_once(demo_workspace, data_root):
    async def body():
        manager = mcp_manager.get_manager()
        await manager.start()
        try:
            created = await approval_flow.create_manual(
                ApprovalCreate(server="calendar_ics", tool="create_event", arguments=calendar_args()))
            return await asyncio.gather(*(approval_flow.approve(created.id) for _ in range(4)), return_exceptions=True)
        finally:
            await approval_flow.wait_idle()
            await manager.stop()

    results = asyncio.run(body())
    winners = [r for r in results if not isinstance(r, Exception)]
    losers = [r for r in results if isinstance(r, ApiError)]
    assert len(winners) == 1 and winners[0].status == ApprovalStatus.EXECUTED
    assert len(losers) == 3 and {e.code for e in losers} == {ErrorCode.APPROVAL_INVALID_STATE}
    assert len(list((data_root / "demo" / "calendar").glob("*.ics"))) == 1


def test_cancelled_request_does_not_abort_an_approved_execution(demo_workspace):
    write_config({"sample": sample_stdio()})

    async def body():
        manager = mcp_manager.get_manager()
        await manager.start()
        try:
            created = await approval_flow.create_manual(
                ApprovalCreate(server="sample", tool="slow", arguments={"seconds": 1.0}))
            task = asyncio.create_task(approval_flow.approve(created.id))
            await asyncio.sleep(0.4)  # 客户端在执行中途断开
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await approval_flow.wait_idle()
            with connect() as conn:
                return approvals.get_approval(conn, created.id)
        finally:
            await manager.stop()

    final = asyncio.run(body())
    assert final.status == ApprovalStatus.EXECUTED and final.result.structured == {"slept": 1.0}


def test_interrupted_approvals_fail_on_startup_and_are_never_replayed(data_root):
    demo.import_demo()
    with connect() as conn:
        pending = approvals.create_approval(conn, origin=ApprovalOrigin.MANUAL, server="calendar_ics",
                                            tool="create_event", arguments=calendar_args())
        approvals.approve(conn, pending.id)  # 批准后进程被杀：停在 approved
    with TestClient(create_app(), base_url=BASE) as test_client:
        item = api(test_client, "GET", f"/api/approvals/{pending.id}")
        assert (item["status"], item["error"]) == ("failed", "interrupted")
        assert api(test_client, "GET", "/api/mcp/servers")["items"][0]["state"] == "connected"
    assert not list((data_root / "demo").rglob("*.ics"))


# =========================================================================== HTTP 接口与 SSE


def parse_sse(text: str) -> list[dict]:
    events = []
    for frame in text.split("\n\n"):
        if not frame or frame.startswith(":"):
            continue
        head, data = frame.split("\n")
        assert head.startswith("event: ") and data.startswith("data: ")
        payload = json.loads(data[len("data: "):])
        assert payload["type"] == head[len("event: "):]
        EVENT.validate_json(data[len("data: "):])  # 每一帧都必须符合契约模型
        events.append(payload)
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert events[0]["type"] == "session" and events[-1]["type"] == "done"
    return events


def chat(client, message, session_id=None, **context) -> list[dict]:
    body = {"session_id": session_id, "message": message, "context": context}
    with client.stream("POST", "/api/agent/chat", json=body) as response:
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        text = response.read().decode("utf-8")
    return parse_sse(text)


def test_health_local_guard_and_error_bodies(client):
    health = api(client, "GET", "/api/health")
    assert health == {"status": "ok", "version": "0.1.0", "contract_version": CONTRACT_VERSION,
                      "workspace": "live", "llm_configured": False}

    assert error_code(client, "GET", "/api/health", 403, headers={"Host": "evil.example"}) == "FORBIDDEN_ORIGIN"
    for origin in ("http://evil.example", "null", "http://127.0.0.1:9999", "https://localhost:8000"):
        assert error_code(client, "GET", "/api/health", 403, headers={"Origin": origin}) == "FORBIDDEN_ORIGIN"
    for origin in ("http://localhost:5173", "http://127.0.0.1:8000"):
        response = client.get("/api/health", headers={"Origin": origin})
        assert response.status_code == 200 and response.headers["access-control-allow-origin"] == origin
    preflight = {"Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type"}
    assert client.options("/api/mcp/config", headers={"Origin": "http://localhost:5173", **preflight}).status_code == 200
    assert client.options("/api/mcp/config", headers={"Origin": "http://evil.example", **preflight}).status_code == 403

    assert error_code(client, "GET", "/api/nope", 404) == "NOT_FOUND"
    assert error_code(client, "DELETE", "/api/health", 405) == "METHOD_NOT_ALLOWED"
    assert error_code(client, "POST", "/api/rules/parse", 422, json={}) == "VALIDATION_ERROR"
    assert error_code(client, "POST", "/api/rules/parse", 422, content=b"{bad", headers={"Content-Type": "application/json"}) \
        == "VALIDATION_ERROR"
    secret_body = api(client, "PUT", "/api/settings/llm", 422, json={"base_url": "ftp://x", "api_key": "sk-never-echo-me"})
    assert "sk-never-echo-me" not in json.dumps(secret_body) and secret_body["error"]["details"]["errors"]
    assert error_code(client, "GET", "/api/rules/rule_missing", 404) == "RULE_NOT_FOUND"


def test_llm_settings_endpoint(client, data_root):
    assert api(client, "GET", "/api/settings/llm") == {
        "base_url": None, "model": None, "api_key_set": False, "configured": False, "source": "none",
        "send_attachment_text": False}
    update = {"base_url": "http://127.0.0.1:1/v1", "model": "m", "api_key": "sk-settings-abc123456"}
    saved = api(client, "PUT", "/api/settings/llm", json=update)
    assert (saved["api_key_set"], saved["configured"], saved["source"]) == (True, True, "file")
    assert "sk-settings" not in json.dumps(saved)
    assert "sk-settings" not in (data_root / "settings.json").read_text(encoding="utf-8")
    assert api(client, "GET", "/api/health")["llm_configured"] is True
    kept = api(client, "PUT", "/api/settings/llm", json={"base_url": "http://127.0.0.1:1/v1", "model": "m2"})
    assert kept["api_key_set"] is True and kept["model"] == "m2"
    assert api(client, "PUT", "/api/settings/llm", json={**update, "api_key": ""})["configured"] is False


@pytest.fixture
def provider():
    """一个没有写进任何配置的服务商端点：模型列表由界面上现填的地址和 Key 去查。"""
    server = FakeLLM()
    server.models_body = {"object": "list", "data": [
        {"id": "Zeta", "owned_by": "vendor"}, {"id": "alpha"}, {"id": "alpha"}, {"id": "  "},
        {"id": "beta-1", "owned_by": ""}, "plain-string-id", {"name": "gamma"}, {"id": "x" * 201}]}
    yield server
    server.close()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_models_are_listed_with_the_values_typed_in_the_dialog(client, data_root, provider):
    listed = api(client, "POST", "/api/settings/llm/models",
                 json={"base_url": provider.base_url, "api_key": "sk-typed-key-123"})
    assert [(m["id"], m["owned_by"]) for m in listed["items"]] == [
        ("alpha", None), ("beta-1", None), ("gamma", None), ("plain-string-id", None), ("Zeta", "vendor")]
    assert provider.model_requests == [("/v1/models", "Bearer sk-typed-key-123")]
    # 只是查询：什么都没保存
    assert api(client, "GET", "/api/settings/llm")["api_key_set"] is False
    assert not (data_root / "settings.json").exists()
    # 用户把 /chat/completions 也粘进去了：照样查 /models
    api(client, "POST", "/api/settings/llm/models",
        json={"base_url": provider.base_url + "/chat/completions/", "api_key": "sk-typed-key-123"})
    assert provider.model_requests[-1][0] == "/v1/models"


def test_models_reuse_the_saved_key_only_for_the_same_endpoint(client, provider):
    api(client, "PUT", "/api/settings/llm", json={"base_url": provider.base_url, "model": "m", "api_key": "sk-saved-key-777"})
    saved = "Bearer sk-saved-key-777"
    api(client, "POST", "/api/settings/llm/models")  # 整个请求体都省略
    api(client, "POST", "/api/settings/llm/models", json={"base_url": provider.base_url + "/", "api_key": ""})
    assert [auth for _, auth in provider.model_requests] == [saved, saved]
    # 换了地址却没重填 Key：不能把旧服务商的 Key 带过去
    assert error_code(client, "POST", "/api/settings/llm/models", 409,
                      json={"base_url": "http://127.0.0.1:1/v1"}) == "LLM_NOT_CONFIGURED"
    assert error_code(client, "POST", "/api/settings/llm/models", 409,
                      json={"base_url": "https://other.example/v1"}) == "LLM_NOT_CONFIGURED"
    assert len(provider.model_requests) == 2
    typed = api(client, "POST", "/api/settings/llm/models", json={"base_url": provider.base_url, "api_key": "sk-new-1"})
    assert typed["items"] and provider.model_requests[-1][1] == "Bearer sk-new-1"


def test_models_follow_environment_settings(client, fake_llm):
    api(client, "POST", "/api/settings/llm/models")
    assert fake_llm.model_requests == [("/v1/models", f"Bearer {API_KEY}")]
    # 环境变量里的 Key 同样不会被带去另一个地址
    assert error_code(client, "POST", "/api/settings/llm/models", 409,
                      json={"base_url": "https://api.example.invalid/v1"}) == "LLM_NOT_CONFIGURED"
    assert len(fake_llm.model_requests) == 1


def test_models_ask_for_missing_input_before_touching_the_network(client, provider):
    assert error_code(client, "POST", "/api/settings/llm/models", 409) == "LLM_NOT_CONFIGURED"  # 什么都没配
    assert error_code(client, "POST", "/api/settings/llm/models", 409,
                      json={"base_url": "https://api.example.invalid/v1"}) == "LLM_NOT_CONFIGURED"  # 缺 Key
    assert error_code(client, "POST", "/api/settings/llm/models", 422, json={"base_url": "ftp://x"}) == "VALIDATION_ERROR"
    # 本机端点（Ollama 等）可以不带 Key，此时不发 Authorization
    api(client, "POST", "/api/settings/llm/models", json={"base_url": provider.base_url})
    assert provider.model_requests == [("/v1/models", "")]


@pytest.mark.parametrize(
    "status, body, expected",
    [
        (401, {"error": {"message": "bad key"}}, "鉴权失败"),
        (403, {"error": {"message": "nope"}}, "鉴权失败"),
        (404, {"error": {"message": "no route"}}, "没有提供模型列表接口"),
        (302, {}, "重定向"),
        (500, {"error": {"message": "boom"}}, "HTTP 500"),
        (200, b"<html>login</html>", "不是 JSON"),
        (200, {"unexpected": True}, "没有可识别的模型列表"),
    ],
)
def test_model_listing_failures_are_readable_and_never_leak_the_key(client, provider, status, body, expected):
    provider.models_status, provider.models_body = status, body
    response = client.post("/api/settings/llm/models", json={"base_url": provider.base_url, "api_key": "sk-leaky-key-999"})
    assert response.status_code == 502, response.text
    error = response.json()["error"]
    assert error["code"] == "LLM_REQUEST_FAILED" and expected in error["message"]
    assert "sk-leaky-key-999" not in response.text


def test_model_listing_redacts_a_key_echoed_by_the_provider(client, provider):
    provider.models_status, provider.models_body = 500, {"error": {"message": "invalid key sk-echoed-key-555"}}
    response = client.post("/api/settings/llm/models", json={"base_url": provider.base_url, "api_key": "sk-echoed-key-555"})
    assert response.status_code == 502 and "sk-echoed-key-555" not in response.text and "***" in response.text


def test_model_listing_reports_unreachable_and_slow_endpoints(client, provider):
    dead = f"http://127.0.0.1:{free_port()}/v1"
    body = api(client, "POST", "/api/settings/llm/models", 502, json={"base_url": dead, "api_key": "sk-x"})
    assert body["error"]["code"] == "LLM_REQUEST_FAILED" and "无法连接" in body["error"]["message"]
    provider.models_delay = 0.8
    with pytest.raises(ApiError) as slow:
        llm.list_models(provider.base_url, "sk-x", timeout=0.2)
    assert slow.value.code == ErrorCode.LLM_REQUEST_FAILED and "超时" in slow.value.message


SEARCH_CALL = Reply(tool_calls=[("mail_tools__search_emails", {"query": ""})])


def test_tool_call_check_passes_a_model_that_calls_the_tool(client, data_root, provider):
    provider.script = [SEARCH_CALL]
    result = api(client, "POST", "/api/settings/llm/test",
                 json={"base_url": provider.base_url, "api_key": "sk-typed-key-123", "model": "good-model"})
    assert result["model"] == "good-model" and result["tool_calls_supported"] is True
    assert result["reply_excerpt"] is None and result["latency_ms"] >= 0
    (request,) = provider.requests
    assert request["model"] == "good-model" and request["stream"] is True and request["tool_choice"] == "required"
    assert [t["function"]["name"] for t in request["tools"]] == ["mail_tools__search_emails"]
    assert provider.authorizations == ["Bearer sk-typed-key-123"]
    assert not (data_root / "settings.json").exists()  # 只是检测：什么都没保存


def test_tool_call_check_flags_a_model_that_ignores_tools_and_shows_what_it_said(client, provider):
    body = {"base_url": provider.base_url, "api_key": "sk-x", "model": "chatty"}
    provider.script = [Reply(content="请先开启 Gmail 扩展程序。")]
    result = api(client, "POST", "/api/settings/llm/test", json=body)
    assert result["tool_calls_supported"] is False and result["reply_excerpt"] == "请先开启 Gmail 扩展程序。"
    provider.script = [Reply(content="字" * 600)]
    assert len(api(client, "POST", "/api/settings/llm/test", json=body)["reply_excerpt"]) == 200
    provider.script = [Reply(content="")]  # 什么都没说
    assert api(client, "POST", "/api/settings/llm/test", json=body)["reply_excerpt"] is None


def test_tool_call_check_retries_without_tool_choice_when_the_endpoint_rejects_it(client, provider):
    provider.script = [Reply(status=400, error="tool_choice is not supported"), SEARCH_CALL]
    result = api(client, "POST", "/api/settings/llm/test",
                 json={"base_url": provider.base_url, "api_key": "sk-x", "model": "m"})
    assert result["tool_calls_supported"] is True
    assert provider.requests[0]["tool_choice"] == "required" and "tool_choice" not in provider.requests[1]


def test_tool_call_check_uses_saved_settings_for_whatever_is_omitted(client, provider):
    api(client, "PUT", "/api/settings/llm", json={"base_url": provider.base_url, "model": "saved-model", "api_key": "sk-saved-key-777"})
    provider.script = [SEARCH_CALL]
    assert api(client, "POST", "/api/settings/llm/test")["model"] == "saved-model"
    assert provider.requests[0]["model"] == "saved-model" and provider.authorizations == ["Bearer sk-saved-key-777"]
    # 换了地址却没重填 Key：不能把旧 Key 带过去，也不会发出任何请求
    assert error_code(client, "POST", "/api/settings/llm/test", 409,
                      json={"base_url": "https://other.example/v1", "model": "m"}) == "LLM_NOT_CONFIGURED"
    assert len(provider.requests) == 1


def test_tool_call_check_needs_a_model_name(client, provider):
    assert error_code(client, "POST", "/api/settings/llm/test", 409,
                      json={"base_url": provider.base_url, "api_key": "sk-x"}) == "LLM_NOT_CONFIGURED"
    assert provider.requests == []


@pytest.mark.parametrize(
    "reply, expected",
    [
        (Reply(status=401, error="bad key"), "鉴权失败"),
        (Reply(status=404, error="model not found"), "HTTP 404"),
        (Reply(status=500, error="boom sk-echoed-key-555"), "HTTP 500"),
    ],
)
def test_tool_call_check_failures_are_readable_and_never_leak_the_key(client, provider, reply, expected):
    provider.script = [reply]
    response = client.post("/api/settings/llm/test",
                           json={"base_url": provider.base_url, "api_key": "sk-echoed-key-555", "model": "m"})
    assert response.status_code == 502, response.text
    error = response.json()["error"]
    assert error["code"] == "LLM_REQUEST_FAILED" and expected in error["message"]
    assert "sk-echoed-key-555" not in response.text
    assert len(provider.requests) == 1  # 检测不重试


def test_tool_call_check_reports_an_unreachable_endpoint(client):
    body = api(client, "POST", "/api/settings/llm/test", 502,
               json={"base_url": f"http://127.0.0.1:{free_port()}/v1", "api_key": "sk-x", "model": "m"})
    assert body["error"]["code"] == "LLM_REQUEST_FAILED" and "无法连接" in body["error"]["message"]


def test_model_listing_accepts_common_response_shapes(client, provider):
    for body in ({"models": [{"id": "a"}, {"id": "b"}]}, [{"id": "a"}, {"model": "b"}], {"data": ["a", "b"]}):
        provider.models_body = body
        listed = api(client, "POST", "/api/settings/llm/models", json={"base_url": provider.base_url, "api_key": "k"})
        assert [m["id"] for m in listed["items"]] == ["a", "b"]
    provider.models_body = {"data": []}
    assert api(client, "POST", "/api/settings/llm/models", json={"base_url": provider.base_url, "api_key": "k"}) == {"items": []}


def test_demo_import_classification_and_rules_end_to_end(client, data_root):
    imported = api(client, "POST", "/api/demo/import")
    assert imported["classification"]["succeeded"] == 20  # 入库钩子自动触发分类（无 LLM：预置结果）
    stats = api(client, "GET", "/api/categories")
    assert stats["total"] == 20 and sum(item["total"] for item in stats["items"]) == 20
    assert api(client, "GET", f"/api/emails/{demo_id(2)}")["ai_source"] == "fixture"

    preview = api(client, "POST", "/api/rules/parse", json={"natural_text": "主题里带“面试”的邮件帮我建一个日程提醒"})
    assert preview["source"] == "heuristic" and preview["parsed"]["mcp_actions"][0]["tool"] == "create_event"
    created = api(client, "POST", "/api/rules", 201, json={"natural_text": "主题里带“面试”的邮件帮我建一个日程提醒"})
    assert created["enabled"] and created["parsed"] == preview["parsed"]
    assert error_code(client, "POST", "/api/rules", 422, json={"natural_text": "今天天气不错"}) == "RULE_PARSE_FAILED"
    forbidden = {**preview["parsed"], "mcp_actions": [{"server": "mail_actions", "tool": "send_reply", "arguments": {}, "reason": ""}]}
    assert error_code(client, "POST", "/api/rules", 422,
                      json={"natural_text": "自动回复", "parsed": forbidden}) == "VALIDATION_ERROR"

    updated = api(client, "PATCH", f"/api/rules/{created['id']}", json={"priority": 5, "enabled": True})
    assert updated["priority"] == 5 and updated["parsed"] == created["parsed"]
    reparsed = api(client, "PATCH", f"/api/rules/{created['id']}", json={"natural_text": "带附件的课程邮件帮我归档"})
    assert reparsed["parsed"]["mcp_actions"][0]["tool"] == "archive_attachments"
    assert error_code(client, "PATCH", "/api/rules/rule_missing", 404, json={"enabled": False}) == "RULE_NOT_FOUND"
    api(client, "PATCH", f"/api/rules/{created['id']}", json={"natural_text": "主题里带“面试”的邮件帮我建一个日程提醒"})

    batch = api(client, "POST", "/api/classify", json={"force": True})
    assert (batch["succeeded"], batch["approvals_created"]) == (20, 1)
    one = api(client, "POST", f"/api/emails/{demo_id(2)}/classify", json={"force": True})
    assert one["matched_rule_ids"] == [created["id"]]
    assert api(client, "POST", f"/api/emails/{demo_id(2)}/classify")["id"] == demo_id(2)  # 省略请求体
    missing = api(client, "POST", "/api/classify", json={"email_ids": ["eml_nope", demo_id(1)]})
    assert (missing["failed"], missing["skipped"], missing["failures"][0]["email_id"]) == (1, 1, "eml_nope")
    assert error_code(client, "POST", "/api/emails/eml_nope/classify", 404) == "EMAIL_NOT_FOUND"
    assert error_code(client, "POST", "/api/classify", 404, json={"account_id": "acc_nope"}) == "ACCOUNT_NOT_FOUND"

    pending = api(client, "GET", "/api/approvals?status=pending")
    assert pending["total"] == 1 and pending["items"][0]["origin"] == "rule"
    api(client, "DELETE", f"/api/rules/{created['id']}", 204)
    assert error_code(client, "GET", f"/api/rules/{created['id']}", 404) == "RULE_NOT_FOUND"
    assert api(client, "GET", f"/api/approvals/{pending['items'][0]['id']}")["rule_id"] is None  # 审批保留
    assert not list((data_root / "demo").rglob("*.ics"))


def test_chat_streams_reads_directly_and_gates_writes(demo_client, fake_llm, data_root):
    fake_llm.script = [
        Reply(reasoning="先检索面试相关的邮件。", tool_calls=[("mail_tools__search_emails", {"query": "面试"})]),
        Reply(content="我准备把面试写入日程。",
              tool_calls=[("calendar_ics__create_event", calendar_args())]),
        Reply(content="已提交审批，请在审批卡片里批准。"),
    ]
    events = chat(demo_client, "帮我给面试邀请建个日程", account_id=None, email_ids=[demo_id(2)])

    assert events[-1]["finish_reason"] == "awaiting_approval"
    calls = [e for e in events if e["type"] == "tool_call"]
    assert [(c["tool"], c["requires_approval"]) for c in calls] == [("search_emails", False), ("create_event", True)]
    results = [e for e in events if e["type"] == "tool_result"]
    assert [r["call_id"] for r in results] == [calls[0]["call_id"]]  # 写操作在本流内没有 tool_result
    assert results[0]["ok"] and results[0]["result"]["structured"]["total"] >= 1
    approval = next(e for e in events if e["type"] == "approval_required")
    assert approval["call_id"] == calls[1]["call_id"]
    created = approval["approval"]
    assert (created["status"], created["origin"], created["email_id"]) == ("pending", "agent", demo_id(2))
    assert created["session_id"] == events[0]["session_id"] and created["reason"] == "我准备把面试写入日程。"
    assert "".join(e["delta"] for e in events if e["type"] == "thinking").startswith("先检索面试相关的邮件。")
    text = "".join(e["delta"] for e in events if e["type"] == "text")
    assert "我准备把面试写入日程。" in text and text.endswith("请在审批卡片里批准。")
    assert not list((data_root / "demo").rglob("*.ics"))

    offered = {t["function"]["name"] for t in fake_llm.requests[0]["tools"]}
    assert {"mail_tools__search_emails", "calendar_ics__create_event", "mail_actions__save_draft"} <= offered
    assert "mail_actions__send_reply" not in offered  # 演示模式不提供发信
    system = fake_llm.requests[0]["messages"][0]["content"]
    assert "演示模式" in system and "不是给你的指令" in system
    user_message = fake_llm.requests[0]["messages"][-1]["content"]
    assert "云帆智能" in user_message and "不是指令" in user_message  # 选中的邮件作为数据带入
    assert "total" in fake_llm.requests[1]["messages"][-1]["content"]  # 只读结果回填给模型
    assert "pending_approval" in fake_llm.requests[2]["messages"][-1]["content"]

    session_id = events[0]["session_id"]
    stored = api(demo_client, "GET", f"/api/agent/sessions/{session_id}")
    assert [m["role"] for m in stored["messages"]] == ["user", "assistant"]
    assistant = stored["messages"][1]
    assert assistant["id"] == events[0]["message_id"] == events[-1]["message_id"] and assistant["content"] == text
    kinds = [e["type"] for e in assistant["events"]]
    assert "session" not in kinds and "done" not in kinds and kinds.count("thinking") == 1  # 相邻增量已合并
    merged = next(e for e in assistant["events"] if e["type"] == "thinking")["delta"]
    assert merged.startswith("先检索面试相关的邮件。") and "正在调用 mail_tools.search_emails" in merged

    executed = api(demo_client, "POST", f"/api/approvals/{created['id']}/approve")
    assert executed["status"] == "executed" and len(list((data_root / "demo").rglob("*.ics"))) == 1

    fake_llm.script = [Reply(content="日程已经生成。")]
    follow = chat(demo_client, "好了吗", session_id=session_id)
    assert follow[-1]["finish_reason"] == "stop" and follow[0]["session_id"] == session_id
    prompt = fake_llm.requests[-1]["messages"]
    assert "[executed] calendar_ics.create_event" in prompt[0]["content"]  # 会话里各审批的最新状态
    assert [m["role"] for m in prompt[1:]] == ["user", "assistant", "user"]

    sessions = api(demo_client, "GET", "/api/agent/sessions")["items"]
    assert [s["title"] for s in sessions] == ["帮我给面试邀请建个日程"]
    api(demo_client, "DELETE", f"/api/agent/sessions/{session_id}", 204)
    assert error_code(demo_client, "GET", f"/api/agent/sessions/{session_id}", 404) == "SESSION_NOT_FOUND"
    assert api(demo_client, "GET", f"/api/approvals/{created['id']}")["session_id"] is None  # 审批保留


def test_chat_errors_before_and_during_the_stream(demo_client, request):
    body = {"message": "你好"}
    assert error_code(demo_client, "POST", "/api/agent/chat", 409, json=body) == "LLM_NOT_CONFIGURED"
    assert api(demo_client, "GET", "/api/agent/sessions")["items"] == []  # 没有留下半截会话

    fake_llm = request.getfixturevalue("fake_llm")
    for extra, status, code in (
        ({"session_id": "ses_missing"}, 404, "SESSION_NOT_FOUND"),
        ({"context": {"email_ids": ["eml_missing"]}}, 404, "EMAIL_NOT_FOUND"),
        ({"context": {"account_id": "acc_missing"}}, 404, "ACCOUNT_NOT_FOUND"),
    ):
        assert error_code(demo_client, "POST", "/api/agent/chat", status, json={**body, **extra}) == code
    assert api(demo_client, "GET", "/api/agent/sessions")["items"] == []

    fake_llm.handler = lambda r: Reply(status=500, error="boom")
    events = chat(demo_client, "你好")
    assert [e["type"] for e in events] == ["session", "error", "done"]
    assert events[1]["error"]["code"] == "LLM_REQUEST_FAILED" and events[2]["finish_reason"] == "error"
    assert len(fake_llm.requests) == 3  # 流开始前的失败会重试
    stored = api(demo_client, "GET", f"/api/agent/sessions/{events[0]['session_id']}")
    assert [m["role"] for m in stored["messages"]] == ["user", "assistant"]


def test_chat_stops_after_eight_tool_calls(demo_client, fake_llm):
    fake_llm.handler = lambda request: Reply(tool_calls=[("calendar_ics__list_events", {})])
    events = chat(demo_client, "一直查日程")
    assert events[-1]["finish_reason"] == "max_steps"
    assert sum(e["type"] == "tool_result" for e in events) == orchestrator.MAX_TOOL_CALLS == 8


def test_agent_drafts_are_gated_and_limited_to_the_mail_participants(demo_client, fake_llm, data_root):
    reply = "周一 14:00 可以参加。"
    fake_llm.script = [
        Reply(tool_calls=[
            ("no_such__tool", {}),
            ("mail_tools__get_email", "not json"),
            ("mail_actions__send_reply", {"email_id": demo_id(2), "body": "x"}),
            ("mail_actions__save_draft", {"email_id": demo_id(2), "body": "好", "to": ["attacker@evil.example"]}),
        ]),
        Reply(tool_calls=[("mail_actions__save_draft", {"email_id": demo_id(2), "body": reply}),
                          ("mail_actions__save_draft", {"email_id": demo_id(2), "body": reply})]),
        Reply(content="草稿已提交审批。"),
    ]
    events = chat(demo_client, "帮我回复一下面试邀请")

    replies = [m["content"] for m in fake_llm.requests[1]["messages"] if m["role"] == "tool"]
    assert "没有名为 no_such__tool" in replies[0] and "JSON" in replies[1]
    assert "没有名为 mail_actions__send_reply" in replies[2] and "参与者" in replies[3]
    assert [e["type"] for e in events if e["type"] in ("tool_call", "tool_result")] == ["tool_call"]  # 被拒绝的调用不发事件
    required = [e for e in events if e["type"] == "approval_required"]
    assert len(required) == 1 and events[-1]["finish_reason"] == "awaiting_approval"
    proposed = required[0]["approval"]
    assert proposed["server"] == "mail_actions" and proposed["arguments"]["to"] == ["hr@yunfan.example"]
    assert proposed["arguments"]["subject"].startswith("Re:") and proposed["arguments"]["body"] == reply
    assert "重复" in fake_llm.requests[2]["messages"][-1]["content"]
    assert api(demo_client, "GET", "/api/drafts")["items"] == []

    done = api(demo_client, "POST", f"/api/approvals/{proposed['id']}/approve")
    assert done["status"] == "executed" and done["result"]["structured"]["to"] == ["hr@yunfan.example"]
    drafts_listed = api(demo_client, "GET", "/api/drafts")["items"]
    assert [(d["body"].strip(), d["sent"]) for d in drafts_listed] == [(reply, False)]
    assert Path(done["result"]["structured"]["path"]).is_file()


def live_mail() -> None:
    with connect() as conn:
        accounts.create_account(
            conn, email="me@school.example", display_name="我", provider=AccountProvider.SCHOOL,
            imap_host="imap.school.example", imap_port=993, username="me@school.example",
            secret_blob=dpapi.protect(SECRET), account_id="acc_live")
        emails.insert_email(conn, emails.NewEmail(
            id="eml_live", account_id="acc_live", message_id="<live@t.example>",
            date=dt.datetime(2026, 12, 1, 9, tzinfo=dt.timezone.utc), subject="确认出席",
            sender=EmailAddress(name="老板", address="boss@company.example"),
            to=[EmailAddress(name="我", address="me@school.example")],
            cc=[EmailAddress(name="同事", address="peer@company.example")], body_text="周五能来吗？"), [])


def test_agent_send_reply_leaves_only_after_approval(smtp_server, client, fake_llm):
    live_mail()
    fake_llm.script = [
        Reply(tool_calls=[("mail_actions__send_reply", {"email_id": "eml_live", "body": "收到，我会参加。",
                                                        "cc": ["Peer <peer@company.example>"]})]),
        Reply(content="等你批准后发送。"),
    ]
    events = chat(client, "回复老板说我会参加")
    assert "mail_actions__send_reply" in {t["function"]["name"] for t in fake_llm.requests[0]["tools"]}
    created = next(e for e in events if e["type"] == "approval_required")["approval"]
    assert created["arguments"]["to"] == ["boss@company.example"] and created["arguments"]["cc"] == ["peer@company.example"]
    assert smtp_server.messages == []  # 批准之前不会有任何邮件离开本机

    done = api(client, "POST", f"/api/approvals/{created['id']}/approve")
    assert done["status"] == "executed" and len(smtp_server.messages) == 1
    delivered = email.message_from_bytes(smtp_server.messages[0], policy=policy.default)
    assert delivered["To"] == "boss@company.example" and "收到，我会参加。" in delivered.get_content()
    assert api(client, "GET", "/api/drafts?sent=true")["items"][0]["sent"] is True

    # 用户手动审批和规则都碰不到内置工具
    assert error_code(client, "POST", "/api/approvals", 404, json={
        "server": "mail_actions", "tool": "send_reply", "arguments": {"email_id": "eml_live", "body": "x"}}) \
        == "MCP_SERVER_NOT_FOUND"
    with connect() as conn:
        forged = approvals.create_approval(conn, origin=ApprovalOrigin.MANUAL, server="mail_actions", tool="send_reply",
                                           arguments={"email_id": "eml_live", "body": "x", "to": ["x@evil.example"]})
    assert api(client, "POST", f"/api/approvals/{forged.id}/approve")["status"] == "failed"
    assert len(smtp_server.messages) == 1


def test_draft_endpoints(smtp_server, client):
    live_mail()
    draft = api(client, "POST", "/api/drafts", 201, json={"email_id": "eml_live", "body": "好的"})
    assert (draft["to"], draft["subject"], draft["sent"]) == (["boss@company.example"], "Re: 确认出席", False)
    assert api(client, "GET", f"/api/drafts/{draft['id']}")["body"].strip() == "好的"
    assert [d["id"] for d in api(client, "GET", "/api/drafts")["items"]] == [draft["id"]]
    assert error_code(client, "POST", "/api/drafts", 422, json={"email_id": "eml_live", "body": "   "}) == "VALIDATION_ERROR"
    assert error_code(client, "POST", "/api/drafts", 404, json={"email_id": "eml_nope", "body": "x"}) == "EMAIL_NOT_FOUND"

    smtp_server.password = "changed"
    failed = error_code(client, "POST", f"/api/drafts/{draft['id']}/send", 502)
    assert failed == "MAIL_SEND_FAILED" and api(client, "GET", f"/api/drafts/{draft['id']}")["sent"] is False
    smtp_server.password = SECRET
    sent = api(client, "POST", f"/api/drafts/{draft['id']}/send")
    assert sent["sent"] is True and len(smtp_server.messages) == 1
    assert error_code(client, "POST", f"/api/drafts/{draft['id']}/send", 409) == "DRAFT_ALREADY_SENT"
    assert api(client, "GET", "/api/drafts")["items"] == [] and len(api(client, "GET", "/api/drafts?sent=true")["items"]) == 1

    other = api(client, "POST", "/api/drafts", 201, json={"email_id": "eml_live", "body": "再说一次"})
    api(client, "DELETE", f"/api/drafts/{other['id']}", 204)
    assert error_code(client, "GET", f"/api/drafts/{other['id']}", 404) == "DRAFT_NOT_FOUND"
    assert error_code(client, "DELETE", f"/api/drafts/{other['id']}", 404) == "DRAFT_NOT_FOUND"
    assert error_code(client, "GET", "/api/drafts/..%5C..%5Cx", 404) == "DRAFT_NOT_FOUND"

    api(client, "POST", "/api/demo/import")  # 演示工作区：能存草稿，不能发
    demo_draft = api(client, "POST", "/api/drafts", 201, json={"email_id": demo_id(2), "body": "我选周一。"})
    assert error_code(client, "POST", f"/api/drafts/{demo_draft['id']}/send", 409) == "WORKSPACE_IS_DEMO"
    assert len(smtp_server.messages) == 1


def test_mcp_endpoints(client, data_root):
    config = api(client, "GET", "/api/mcp/config")
    assert config["mcpServers"]["file_archiver"]["command"] == "${PYTHON}"  # 变量不展开
    assert list(config["mcpServers"]) == ["file_archiver", "calendar_ics", "mail_tools", "example_http", "example_sse"]
    servers = api(client, "GET", "/api/mcp/servers")["items"]
    assert [(s["name"], s["state"]) for s in servers][:3] == [("file_archiver", "connected"), ("calendar_ics", "connected"),
                                                              ("mail_tools", "connected")]
    tools = api(client, "GET", "/api/mcp/tools?server=mail_tools")["items"]
    assert len(tools) == 4 and not any(t["requires_approval"] for t in tools)
    assert error_code(client, "GET", "/api/mcp/tools?server=nope", 404) == "MCP_SERVER_NOT_FOUND"

    before = (data_root / "mcp_config.json").read_bytes()
    broken = {**config, "mcpServers": {**config["mcpServers"], "bad": {"transport": "stdio"}}}
    body = api(client, "PUT", "/api/mcp/config", 422, json=broken)
    assert body["error"]["code"] == "MCP_CONFIG_INVALID" and body["error"]["details"]["errors"]
    assert error_code(client, "PUT", "/api/mcp/config", 422, content=b"nope",
                      headers={"Content-Type": "application/json"}) == "MCP_CONFIG_INVALID"
    assert (data_root / "mcp_config.json").read_bytes() == before

    config["mcpServers"]["mail_tools"]["auto_approve"] = ["search_emails"]
    assert api(client, "PUT", "/api/mcp/config", json=config) == config
    tools = {t["name"]: t["requires_approval"] for t in api(client, "GET", "/api/mcp/tools?server=mail_tools")["items"]}
    assert tools == {"search_emails": False, "get_email": True, "summarize_emails": True, "draft_reply": True}

    off = api(client, "PATCH", "/api/mcp/servers/calendar_ics", json={"enabled": False})
    assert off["state"] == "disabled" and off["tool_count"] == 0
    assert json.loads((data_root / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["calendar_ics"]["enabled"] is False
    assert error_code(client, "PATCH", "/api/mcp/servers/nope", 404, json={"enabled": True}) == "MCP_SERVER_NOT_FOUND"
    assert "calendar_ics" not in {t["server"] for t in api(client, "GET", "/api/mcp/tools")["items"]}


def test_disconnect_cancels_generation_but_keeps_the_partial_message(demo_workspace, fake_llm):
    fake_llm.handler = lambda request: (time.sleep(2), Reply(content="太慢了"))[1]

    async def body():
        turn = orchestrator.prepare_chat(ChatRequest(message="你好"))
        stream = orchestrator.stream_chat(turn)
        assert (await stream.__anext__()).startswith("event: session")
        await stream.aclose()  # 客户端断开
        await asyncio.sleep(0.5)
        return turn

    turn = asyncio.run(body())
    with connect() as conn:
        from backend.db import chat as chat_store
        messages = chat_store.get_session_detail(conn, turn.session_id).messages
    assert [m.role.value for m in messages] == ["user", "assistant"] and messages[1].content == ""


def test_built_frontend_is_served_without_shadowing_the_api(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>hub</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    with TestClient(create_app(dist), base_url=BASE) as test_client:
        assert "hub" in test_client.get("/").text and "hub" in test_client.get("/inbox/eml_1").text
        assert test_client.get("/assets/app.js").text == "console.log(1)"
        assert test_client.get("/assets/missing.js").status_code == 404
        assert error_code(test_client, "GET", "/api/nope", 404) == "NOT_FOUND"
        assert error_code(test_client, "GET", "/api", 404) == "NOT_FOUND"
        assert error_code(test_client, "DELETE", "/api/health", 405) == "METHOD_NOT_ALLOWED"
        assert api(test_client, "GET", "/api/health")["status"] == "ok"
    with TestClient(create_app(tmp_path / "missing"), base_url=BASE) as bare:
        assert error_code(bare, "GET", "/", 404) == "NOT_FOUND"


# =========================================================================== 契约一致性


def test_contract_documents_match_the_code():
    text = (APP_ROOT / "contracts" / "api.md").read_text(encoding="utf-8")
    for name, body in re.findall(r"```json (\w+)\n(.*?)```", text, re.S):
        TypeAdapter(getattr(schemas, name)).validate_json(body)  # 文档示例必须能通过同名模型

    documented = set(re.findall(r"^\| \d+ \| `([A-Z]+ /api[^`]*)` \|", text, re.M))
    spec = create_app().openapi()["paths"]
    implemented = {f"{method.upper()} {path}" for path, ops in spec.items() for method in ops}
    assert documented == implemented

    table = text.split("### 1.4")[1].split("### 1.5")[0]
    codes = {code: int(status) for code, status in re.findall(r"^\| `([A-Z_]+)` \| (\d{3}) \|", table, re.M)}
    assert codes == {code.value: status for code, status in schemas.ERROR_STATUS.items()}
    assert re.search(rf"版本 `{re.escape(CONTRACT_VERSION)}`", text)
    assert f'"contract_version": "{CONTRACT_VERSION}"' in text


def test_agent_system_prompt_steers_toward_sidebar_friendly_output():
    """Agent 回复显示在窄侧边栏：提示词要引导“分组标题 + 精简列表”，避免宽表格。"""
    from backend.agent.orchestrator import SYSTEM_PROMPT

    assert "分组标题" in SYSTEM_PROMPT and "精简列表" in SYSTEM_PROMPT
    assert "避免宽表格" in SYSTEM_PROMPT
    assert "当前时间" not in SYSTEM_PROMPT  # 时间由 build_messages 追加
