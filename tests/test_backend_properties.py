
"""Generative regression coverage for the mailbox, rule, agent and MCP boundaries."""
from __future__ import annotations

import base64
import datetime as dt
import json
import re
import sqlite3
from contextlib import closing
from email.header import Header
from html import escape
from pathlib import PureWindowsPath

import pytest
from hypothesis import given, settings, strategies as st

from backend.agent import classifier, heuristics, llm, rule_engine
from backend.agent.mailview import MailView
from backend.agent.orchestrator import encode_sse, merge_events
from backend.db import dpapi, emails
from backend.db.connection import SCHEMA_PATH
from backend.db.util import from_db_time, to_db_time
from backend.mail import drafts, filenames, html_text, parser
from backend.schemas import (
    AIExtraction, Category, EmailAddress, ParsedRule, Rule, RuleCondition, TextEvent, Urgency,
)
from mcp_servers import _common, calendar_ics

NOW = dt.datetime(2025, 4, 5, 12, tzinfo=dt.timezone.utc)
SENDER = EmailAddress(name="Sender", address="sender@example.org")
EXTRACTION = AIExtraction(
    category=Category.IMPORTANT, summary="Message", urgency=Urgency.LOW,
    ddl=None, action_links=[], amount=None, needs_reply=False,
)
WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=20)
DEVICE = st.sampled_from(["CON", "prn", "Aux", "nul", "COM¹", "lpt²", "LPT9", "CONOUT$"])


@given(name=st.one_of(st.text(max_size=250), st.builds(lambda x, y: f"{x}.{y}", DEVICE, WORD)),
       limit=st.integers(min_value=1, max_value=120))
def test_filename_components_stay_valid_after_truncation(name, limit):
    result = filenames.safe_filename(name, max_length=limit)
    assert result == _common.safe_filename(name, max_length=limit)
    assert 1 <= len(result) <= limit
    assert result == result.strip(" .")
    assert not re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', result)
    assert not PureWindowsPath(result).is_reserved()
    assert filenames.safe_filename(result, max_length=limit) == result


@given(tag=st.sampled_from(["script", "style", "template", "svg", "iframe", "title"]),
       content=WORD, visible=WORD)
def test_html_hidden_content_and_unsafe_links_are_dropped(tag, content, visible):
    markup = f'<{tag}>HIDDEN{content}</{tag}><div style="display: none">HIDDEN</div>'
    markup += f'<p>{escape(visible)}<a href="javascript:ignored">link</a></p>'
    assert "HIDDEN" not in html_text.html_to_text(markup)
    assert "javascript:" not in html_text.html_to_text(markup)
    assert visible in html_text.html_to_text(markup)


@given(text=st.text(alphabet="你好学校科研邮件发票，。ABCxyz123 ", min_size=1, max_size=60),
       charset=st.sampled_from(["utf-8", "gb2312", "gbk", "gb18030", "big5"]))
def test_encoded_headers_and_mime_bodies_round_trip(text, charset):
    try:
        data = text.encode(charset)
    except UnicodeEncodeError:
        return
    subject = Header(text, charset).encode()
    raw = (f"Subject: {subject}\r\nContent-Type: text/plain; charset={charset}\r\n"
           "Content-Transfer-Encoding: base64\r\n\r\n").encode("ascii") + base64.b64encode(data)
    parsed = parser.parse_bytes(raw)
    assert parsed.subject == text.strip()
    assert parsed.body_text == html_text.normalize_text(text)
    assert parsed.message_id == parser.parse_bytes(raw).message_id


@given(data=st.binary(max_size=180), charset=st.sampled_from(
    [None, "unknown-8bit", "x-unknown", "hex", "base64", "undefined", "utf-16", "gb18030"]))
def test_bad_charsets_and_bytes_never_escape_the_mime_decoder(data, charset):
    assert isinstance(parser.decode_bytes(data, charset), str)


@given(targets=st.lists(WORD, max_size=12), needle=WORD)
def test_multivalue_rule_negation_and_regex(targets, needle):
    mail = MailView("eml_example", "acc_example", "", SENDER, NOW, attachment_names=tuple(targets))
    negative = RuleCondition(field="attachment_name", op="not_contains", value=needle.upper())
    regex = RuleCondition(field="attachment_name", op="regex", value=re.escape(needle.upper()))
    assert rule_engine.match_condition(negative, mail, EXTRACTION) == all(needle not in t for t in targets)
    assert rule_engine.match_condition(regex, mail, EXTRACTION) == any(needle in t for t in targets)


@given(text=st.text(max_size=60), amount=st.integers(min_value=0, max_value=100000))
def test_nested_placeholders_expand_once_keep_types_and_reject_missing(text, amount):
    raw = {"nested": [{"subject": "{{email.subject}}", "amount": "{{ai.amount}}"}],
           "embedded": "amount={{ai.amount}}"}
    subject = "{{ai.amount}}" + text
    assert rule_engine.expand_arguments(raw, {"email.subject": subject, "ai.amount": amount}) == {
        "nested": [{"subject": subject, "amount": amount}], "embedded": f"amount={amount}",
    }
    assert rule_engine.expand_arguments(raw, {"email.subject": subject}) is None
    assert raw["nested"][0]["subject"] == "{{email.subject}}"


@given(parts=st.lists(st.text(max_size=90), min_size=1, max_size=8))
def test_sse_text_cannot_create_extra_frames_and_merge_preserves_order(parts):
    events = [TextEvent(session_id="ses_example", seq=i, delta=p) for i, p in enumerate(parts)]
    for event in events:
        frame = encode_sse(event)
        assert frame.endswith("\n\n") and frame.count("\n") == 3
        assert json.loads(frame.split("\n")[1].removeprefix("data: "))["delta"] == event.delta
    assert "".join(event.delta for event in merge_events(events)) == "".join(parts)


@given(day=st.dates(min_value=dt.date(1971, 1, 2), max_value=dt.date(9998, 12, 30)),
       at=st.times(), offset=st.integers(min_value=-1439, max_value=1439))
def test_db_timestamps_are_utc_and_preserve_the_instant_to_seconds(day, at, offset):
    source = dt.datetime.combine(day, at, dt.timezone(dt.timedelta(minutes=offset)))
    stored = to_db_time(source)
    assert stored.endswith("+00:00")
    assert from_db_time(stored) == source.replace(microsecond=0)


@given(title=st.text(alphabet="海🙂abc;,\\", max_size=250))
def test_ics_text_escape_round_trips_and_folds_utf8_without_splitting(title):
    line = f"SUMMARY:{calendar_ics._escape(title)}"
    physical = calendar_ics._fold(line).split("\r\n")
    assert all(len(part.encode("utf-8")) <= 75 for part in physical)
    assert physical[0] + "".join(p[1:] for p in physical[1:]) == line
    assert calendar_ics._unescape(line.removeprefix("SUMMARY:")) == title


@given(token=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=12, max_size=40))
def test_dpapi_roundtrip_and_public_models_never_serialize_key(token):
    blob = dpapi.protect(token)
    assert token.encode() not in blob
    assert dpapi.unprotect(blob) == token
    config = llm.LLMConfig(api_key=token)
    assert token not in repr(config)
    assert token not in config.public().model_dump_json()


@given(subject=st.text(max_size=150), body=st.text(max_size=150))
def test_local_classification_is_deterministic_and_contract_valid(subject, body):
    mail = MailView("eml_example", "acc_example", subject, SENDER, NOW, body_text=body)
    result = heuristics.extract(mail, NOW)
    assert result == heuristics.extract(mail, NOW)
    assert AIExtraction.model_validate_json(result.model_dump_json()) == result
    if result.category == Category.LOW_PRIORITY:
        assert result.urgency == Urgency.LOW


@pytest.mark.parametrize("marker", ["unsubscribe", "optout", "opt-out", "退订", "取消订阅"])
def test_classifier_rejects_unsubscribe_markers_in_urls_and_labels(marker):
    url = f"https://example.test/{marker}"
    normal_url = "https://example.test/event"
    tracking_url = f"{normal_url}?utm_source=email"
    mail = MailView("eml_example", "acc_example", "", SENDER, NOW, body_text=f"{url}\n{normal_url}\n{tracking_url}")
    assert classifier._normalize_links([
        {"label": "Open", "url": url},
        {"label": marker, "url": normal_url},
        {"label": "Open", "url": tracking_url},
        {"label": "Open", "url": normal_url},
    ], mail) == [{"label": "Open", "url": normal_url}]


@given(prefix=WORD, suffix=WORD)
def test_classifier_accepts_complete_observed_links_only(prefix, suffix):
    short = f"https://example.org/{prefix}"
    full = f"{short}/{suffix}"
    mail = MailView("eml_example", "acc_example", "", SENDER, NOW, body_text=f"Open {full}")
    assert classifier._normalize_links(
        [{"label": "Open", "url": short}, {"label": "Open", "url": full}], mail,
    ) == [{"label": "Open", "url": full}]


@given(subject=st.text(max_size=150))
def test_reply_subject_is_a_single_line_and_idempotent(subject):
    result = drafts.reply_subject(subject)
    assert not set("\r\n\x00").intersection(result)
    assert drafts.reply_subject(result) == result.rstrip()


@given(value=st.text(max_size=90))
def test_structured_output_parses_wrapped_json_without_rewriting_literal_tags(value):
    payload = {"text": f"<think>{value}</think>", "number": 1}
    encoded = json.dumps(payload)
    assert llm.parse_json_object(encoded) == payload
    # A provider can enclose valid JSON in a Markdown code fence.
    assert llm.parse_json_object(f"```json\n{encoded}\n```") == payload


@given(split_at=st.lists(st.integers(min_value=0, max_value=44), max_size=22))
def test_thinking_tag_splits_are_independent_of_sse_fragment_boundaries(split_at):
    content = "prefix<think>private reasoning</think>suffix"
    offsets = [0, *sorted(split_at), len(content)]
    splitter = llm._ThinkSplitter()
    parts = []
    for start, stop in zip(offsets, offsets[1:]):
        parts.extend(splitter.feed(content[start:stop]))
    parts.extend(splitter.flush())
    assert "".join(delta.text for delta in parts if delta.kind == "thinking") == "private reasoning"
    assert "".join(delta.text for delta in parts if delta.kind == "text") == "prefixsuffix"


@given(content=WORD, junk=st.sampled_from([".", "!", "?", ":", ";", ","]))
def test_heuristic_ignores_incomplete_links_without_failing_classification(content, junk):
    mail = MailView("eml_example", "acc_example", "", SENDER, NOW, body_text=f"https://{junk} {content}")
    assert not heuristics.extract(mail, NOW).action_links


@given(key=WORD, prefix=WORD, suffix=WORD, cuts=st.lists(st.integers(min_value=0, max_value=65), max_size=14))
def test_stream_redaction_matches_redacting_the_complete_provider_output(key, prefix, suffix, cuts):
    echoed = f"{prefix} {key} {suffix}"
    chunks = [0, *sorted(min(cut, len(echoed)) for cut in cuts), len(echoed)]
    redactor = llm._StreamRedactor(key)
    received = "".join(redactor.feed(echoed[a:b]) for a, b in zip(chunks, chunks[1:]))
    assert received + redactor.feed("", final=True) == llm.redact(echoed, key)


@given(ids=st.lists(st.one_of(WORD, WORD.map(str.upper)), min_size=1, max_size=30), envelope=st.sampled_from(["data", "models", None]))
def test_model_listing_shapes_share_deduplication_and_case_insensitive_order(ids, envelope):
    entries = [ids[0], *({"model": name, "owned_by": "provider"} for name in ids), {}, None]
    value = {envelope: entries} if envelope else entries
    assert [item.id for item in llm._model_entries(value)] == sorted(set(ids), key=lambda name: (name.lower(), name))


@given(text=WORD, code=st.integers(min_value=100000, max_value=999999))
def test_otp_is_noise_but_payment_receipts_with_numeric_codes_are_not(text, code):
    otp = MailView("eml_otp", "acc_example", "登录验证码", EmailAddress(name="", address="no-reply@example.org"),
                   NOW, body_text=f"您的验证码是 {code}，5 分钟内有效。{text}")
    receipt = MailView("eml_receipt", otp.account_id, "账单缴费成功", otp.sender,
                       NOW, body_text=f"您的订单 {code} 缴费成功。{text}")
    extracted = heuristics.detect_noise(otp)
    assert extracted and extracted.category == Category.LOW_PRIORITY
    assert heuristics.detect_noise(receipt) is None


@given(overrides=st.lists(st.tuples(st.one_of(st.none(), st.booleans()),
                                   st.one_of(st.none(), st.sampled_from(list(Urgency)))),
                          min_size=1, max_size=12))
def test_rules_first_override_per_field_and_preserve_order_for_all_actions(overrides):
    mail = MailView("eml_example", "acc_example", "match", SENDER, NOW)
    rules = [
        Rule(id=f"rule_{index}", natural_text="example",
             parsed=ParsedRule.model_validate({
                 "name": "example", "conditions": {"items": [
                     {"field": "subject", "op": "equals", "value": "MATCH"},
                 ]}, "overrides": {"needs_reply": reply, "urgency": urgency},
                 "mcp_actions": [{"server": "calendar_ics", "tool": "create_event"}],
             }), enabled=True, priority=index, created_at=NOW, updated_at=NOW)
        for index, (reply, urgency) in enumerate(overrides)
    ]
    result = rule_engine.apply_rules(rules, mail, EXTRACTION)
    assert result.extraction.needs_reply == next((r for r, _ in overrides if r is not None), False)
    assert result.extraction.urgency == next((u for _, u in overrides if u is not None), Urgency.LOW)
    assert result.matched_rule_ids == [rule.id for rule in rules]
    assert [rule.id for rule, _ in result.actions] == result.matched_rule_ids


@settings(max_examples=35)
@given(ids=st.lists(st.tuples(st.sampled_from(["acc_1", "acc_2"]), WORD), min_size=2, max_size=15))
def test_message_id_deduplication_is_per_account_and_fk_cascades_stay_local(ids):
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for account in ("acc_1", "acc_2"):
            conn.execute(
                """INSERT INTO accounts(id, email, display_name, provider, username, created_at)
                   VALUES (?, ?, 'Example', 'custom', 'example', ?)""",
                (account, f"{account}@example.org", NOW.isoformat()),
            )
        expected = set()
        for number, pair in enumerate(ids):
            account, message_id = pair
            email_id = f"eml_{number}"
            attachments = [emails.NewAttachment(f"att_{number}", "sample", "text/plain", 0, f"attachments/{email_id}")]
            assert emails.insert_email(conn, emails.NewEmail(email_id, account, message_id, NOW), attachments) == (
                pair not in expected
            )
            expected.add(pair)
        assert emails.count_emails(conn) == len(expected)
        conn.execute("DELETE FROM accounts WHERE id='acc_1'")
        assert set(conn.execute("SELECT account_id, message_id FROM emails")) == {
            pair for pair in expected if pair[0] == "acc_2"
        }
        assert conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0] == emails.count_emails(conn)
