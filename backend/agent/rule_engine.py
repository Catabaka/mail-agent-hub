"""自然语言自定义规则：匹配、覆盖、占位符展开与解析（SPEC §6）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from backend.agent import llm
from backend.agent.mailview import MailView, format_address
from backend.schemas import (
    AIExtraction,
    ApiError,
    Category,
    ErrorCode,
    McpActionSuggestion,
    ParsedRule,
    ParseSource,
    Rule,
    RuleCondition,
    RuleField,
    RuleOperator,
    RuleParseResponse,
    Urgency,
)

REGEX_TEXT_LIMIT = 50_000


# --- 匹配与执行 ---------------------------------------------------------------


def _text_matches(op: RuleOperator, target: str, expected: str) -> bool:
    if op == RuleOperator.REGEX:
        return re.search(expected, target[:REGEX_TEXT_LIMIT], re.I) is not None
    target, expected = target.casefold(), expected.casefold()
    if op == RuleOperator.EQUALS:
        return target == expected
    if op == RuleOperator.STARTS_WITH:
        return target.startswith(expected)
    if op == RuleOperator.ENDS_WITH:
        return target.endswith(expected)
    return expected in target


def match_condition(condition: RuleCondition, mail: MailView, extraction: AIExtraction) -> bool:
    field, op, value = condition.field, condition.op, condition.value
    if field == RuleField.HAS_ATTACHMENT:
        return bool(mail.attachment_names) == value
    if field == RuleField.AMOUNT:
        if extraction.amount is None:
            return False
        actual = extraction.amount.value
        return {
            RuleOperator.EQUALS: abs(actual - value) < 1e-9,
            RuleOperator.GT: actual > value,
            RuleOperator.GTE: actual >= value,
            RuleOperator.LT: actual < value,
            RuleOperator.LTE: actual <= value,
        }[op]
    targets = {
        RuleField.FROM: [format_address(mail.sender)],
        RuleField.TO: [format_address(a) for a in mail.to],
        RuleField.SUBJECT: [mail.subject],
        RuleField.BODY: [mail.body_text],
        RuleField.ATTACHMENT_NAME: list(mail.attachment_names),
        RuleField.ACCOUNT_ID: [mail.account_id],
    }[field]
    if op == RuleOperator.NOT_CONTAINS:  # 多值字段：所有值都不包含
        return all(str(value).casefold() not in t.casefold() for t in targets)
    return any(_text_matches(op, t, str(value)) for t in targets)


def matches(rule: ParsedRule, mail: MailView, extraction: AIExtraction) -> bool:
    combine = all if rule.conditions.logic.value == "all" else any
    return combine(match_condition(c, mail, extraction) for c in rule.conditions.items)


@dataclass
class RuleOutcome:
    extraction: AIExtraction
    matched_rule_ids: list[str]
    actions: list[tuple[Rule, McpActionSuggestion]]


def apply_rules(rules: Iterable[Rule], mail: MailView, extraction: AIExtraction) -> RuleOutcome:
    """``rules`` 须已按执行顺序排列。覆盖项逐字段先到先得，动作累加。"""
    overrides: dict[str, Any] = {}
    matched: list[str] = []
    actions: list[tuple[Rule, McpActionSuggestion]] = []
    for rule in rules:
        if not rule.enabled or not matches(rule.parsed, mail, extraction):
            continue
        matched.append(rule.id)
        for key, value in rule.parsed.overrides.model_dump(exclude_none=True).items():
            overrides.setdefault(key, value)
        actions.extend((rule, action) for action in rule.parsed.mcp_actions)
    data = {**extraction.model_dump(), **overrides}
    if overrides.get("category") == Category.LOW_PRIORITY and "urgency" not in overrides:
        data["urgency"] = Urgency.LOW
    return RuleOutcome(AIExtraction.model_validate(data), matched, actions)


_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


class _Unresolved(Exception):
    pass


def placeholder_values(mail: MailView, extraction: AIExtraction) -> dict[str, Any]:
    return {
        "email.id": mail.id,
        "email.account_id": mail.account_id,
        "email.subject": mail.subject,
        "email.sender_name": mail.sender.name,
        "email.sender_address": mail.sender.address,
        "email.date": mail.date.astimezone().isoformat(),
        "ai.category": extraction.category.value,
        "ai.summary": extraction.summary,
        "ai.urgency": extraction.urgency.value,
        "ai.ddl": extraction.ddl.astimezone().isoformat() if extraction.ddl else None,
        "ai.amount": extraction.amount.value if extraction.amount else None,
    }


def expand_arguments(arguments: dict[str, Any], values: dict[str, Any]) -> Optional[dict[str, Any]]:
    """展开占位符（只展开一次）。任一占位符为空或未知时返回 None，该动作应跳过。"""

    def lookup(name: str) -> Any:
        if values.get(name) is None:
            raise _Unresolved(name)
        return values[name]

    def expand(value: Any) -> Any:
        if isinstance(value, str):
            whole = _PLACEHOLDER.fullmatch(value)
            if whole:  # 整个字符串就是一个占位符时保留原类型
                return lookup(whole.group(1))
            return _PLACEHOLDER.sub(lambda m: str(lookup(m.group(1))), value)
        if isinstance(value, list):
            return [expand(v) for v in value]
        if isinstance(value, dict):
            return {k: expand(v) for k, v in value.items()}
        return value

    try:
        return expand(arguments)
    except _Unresolved:
        return None


# --- 解析：可用工具 -------------------------------------------------------------


@dataclass(frozen=True)
class ToolInfo:
    server: str
    tool: str
    parameters: str = ""
    description: str = ""


# SPEC §8.3 的内置工具；Server 尚未连接时解析器仍可引用
CONTRACT_TOOLS = (
    ToolInfo("file_archiver", "archive_attachments", "email_id, category?", "按分类归档邮件附件并生成摘要"),
    ToolInfo("file_archiver", "list_archive", "category?, date_from?, date_to?", "列出已归档附件"),
    ToolInfo("calendar_ics", "create_event", "title, start, end?, description?, email_id?, reminder_minutes?, location?, url?", "生成 .ics 日程"),
    ToolInfo("calendar_ics", "list_events", "date_from?, date_to?", "列出本地日程"),
    ToolInfo("mail_tools", "search_emails", "query?, account_id?, category?, urgency?, limit?", "检索邮件"),
    ToolInfo("mail_tools", "get_email", "email_id", "读取邮件"),
    ToolInfo("mail_tools", "summarize_emails", "email_ids", "聚合多封邮件"),
    ToolInfo("mail_tools", "draft_reply", "email_id, body?, tone?", "生成回复内容（不保存）"),
)


def merge_tools(connected: Iterable[ToolInfo]) -> list[ToolInfo]:
    merged = {(t.server, t.tool): t for t in CONTRACT_TOOLS}
    merged.update({(t.server, t.tool): t for t in connected})
    return list(merged.values())


# --- 解析：LLM ----------------------------------------------------------------

PARSE_PROMPT = """你把用户用自然语言写的邮件处理规则转换为 JSON。只输出一个 JSON 对象：
{"parsed": {"name": "不超过 20 字的规则名",
  "conditions": {"logic": "all" 或 "any", "items": [{"field": "...", "op": "...", "value": ...}]},
  "overrides": {"category": null 或分类, "urgency": null 或 "high"/"medium"/"low", "needs_reply": null 或 true/false},
  "mcp_actions": [{"server": "...", "tool": "...", "arguments": {}, "reason": "一句话理由"}]},
 "warnings": []}

条件字段与可用运算符：
- from / to / subject / attachment_name: contains, not_contains, equals, starts_with, ends_with, regex（value 为字符串）
- body: contains, not_contains, regex
- has_attachment: equals（value 为 true/false）
- account_id: equals
- amount: equals, gt, gte, lt, lte（value 为数字）
from 和 to 的匹配对象是“发件人名 <地址>”整串，匹配地址或域名请用 contains。比较不区分大小写。

分类只能是：求职实习、学业科研、账单发票、重要通知、低优降噪。
overrides 和 mcp_actions 至少要有一项。mcp_actions 只能引用下面列出的工具，且只在用户明确要求动作时添加。
参数中可用占位符：{{email.id}} {{email.account_id}} {{email.subject}} {{email.sender_name}} {{email.sender_address}} {{email.date}} {{ai.category}} {{ai.summary}} {{ai.urgency}} {{ai.ddl}} {{ai.amount}}。
无法表达为条件或工具的要求（例如自动发信、删除邮件）写进 warnings，不得编造字段或工具。
如果整句话无法理解为一条规则，输出 {"parsed": null, "warnings": ["原因"]}。

可用工具：
"""


def _coerce_conditions(conditions: Any) -> Any:
    if not isinstance(conditions, dict) or not isinstance(conditions.get("items"), list):
        return conditions
    items = []
    for item in conditions["items"]:
        if isinstance(item, dict) and isinstance(item.get("value"), str):
            text = item["value"].strip()
            if item.get("field") == "amount" and re.fullmatch(r"\d+(?:\.\d+)?", text):
                item = {**item, "value": float(text)}
            elif item.get("field") == "has_attachment" and text.lower() in ("true", "false"):
                item = {**item, "value": text.lower() == "true"}
        items.append(item)
    return {**conditions, "items": items}


def _validate_llm_rule(data: dict[str, Any], natural_text: str, tools: list[ToolInfo]):
    warnings = [str(w)[:200] for w in data.get("warnings") or [] if str(w).strip()]
    if "parsed" in data and data["parsed"] is None:
        return None, warnings
    body = data.get("parsed", data)
    if not isinstance(body, dict):
        raise ValueError("parsed 必须是对象")
    known = {(t.server, t.tool) for t in tools}
    actions = []
    for action in body.get("mcp_actions") or []:
        if not isinstance(action, dict) or (action.get("server"), action.get("tool")) not in known:
            name = f"{action.get('server')}.{action.get('tool')}" if isinstance(action, dict) else str(action)
            warnings.append(f"忽略了不存在的工具动作: {name[:80]}")
            continue
        actions.append({k: action[k] for k in ("server", "tool", "arguments", "reason") if action.get(k) is not None})
    overrides = body.get("overrides") or {}
    if not isinstance(overrides, dict):
        raise ValueError("overrides 必须是对象")
    parsed = ParsedRule.model_validate(
        {
            "name": " ".join(str(body.get("name") or natural_text).split())[:60],
            "conditions": _coerce_conditions(body.get("conditions")),
            "overrides": {k: overrides.get(k) for k in ("category", "urgency", "needs_reply")},
            "mcp_actions": actions[:5],
        }
    )
    return parsed, warnings


def _parse_with_llm(natural_text: str, config: llm.LLMConfig, tools: list[ToolInfo]):
    catalog = "\n".join(f"- {t.server}.{t.tool}({t.parameters})：{t.description}" for t in tools)
    messages = [
        {"role": "system", "content": PARSE_PROMPT + catalog},
        {"role": "user", "content": json.dumps({"规则描述": natural_text}, ensure_ascii=False)},
    ]
    with llm.LLMClient(config) as client:
        return llm.complete_structured(client, messages, lambda data: _validate_llm_rule(data, natural_text, tools))


# --- 解析：本地关键词 ----------------------------------------------------------

_VALUE = (
    r"\s*(?:[“\"'「『](?P<quoted>[^”\"'」』]{1,60})[”\"'」』]"
    r"|(?P<ascii>[A-Za-z0-9@._+\-]{2,60})"
    r"|(?P<cjk>[一-鿿]{1,12}?)(?=的|，|,|、|且|并|或|和|。|;|；|\s|邮件|$))"
)
_CONTAINS = r"(?:里面|里|中|内)?(?:带有|带|包含|含有|含|出现|提到|有)"
_FIELD_PATTERNS = (
    (RuleField.SUBJECT, re.compile(r"(?:主题|标题)" + _CONTAINS + _VALUE)),
    (RuleField.FROM, re.compile(r"发件人(?:里|中)?(?:地址)?(?:带有|带|包含|含有|含|是|为|来自)" + _VALUE)),
    (RuleField.FROM, re.compile(r"(?<!发件人)来自" + _VALUE)),
    (RuleField.BODY, re.compile(r"(?:正文|内容)" + _CONTAINS + _VALUE)),
    (RuleField.ATTACHMENT_NAME, re.compile(r"附件(?:文件)?名" + _CONTAINS + _VALUE)),
)
_GENERIC_KEYWORD = re.compile(
    r"[“「\"](?P<quoted>[^”」\"]{1,30})[”」\"](?:的|相关的?)?邮件"
    r"|(?:^|的|把|将)(?P<word>(?:(?!的|附件)[一-鿿]){2,6}?)(?:类|相关的?)?邮件"
)
_GENERIC_STOPWORDS = ("这类", "这种", "所有", "此类", "收到", "一封", "任何", "新的", "我的")
_AMOUNT = re.compile(r"金额\s*(超过|大于|高于|多于|不低于|至少|达到|低于|小于|少于|不超过|至多|等于)\s*[¥￥]?\s*(\d+(?:\.\d+)?)")
_AMOUNT_OPS = {
    "超过": RuleOperator.GT, "大于": RuleOperator.GT, "高于": RuleOperator.GT, "多于": RuleOperator.GT,
    "不低于": RuleOperator.GTE, "至少": RuleOperator.GTE, "达到": RuleOperator.GTE,
    "低于": RuleOperator.LT, "小于": RuleOperator.LT, "少于": RuleOperator.LT,
    "不超过": RuleOperator.LTE, "至多": RuleOperator.LTE, "等于": RuleOperator.EQUALS,
}
_CATEGORY_TARGET = re.compile(
    r"(?:归(?:到|为|类到|类为|入)|分(?:到|为|类到|类为)|标(?:记)?(?:为|成)|算作|视为|当作|当成|当|列为|设为)\s*[“\"「]?"
    r"(求职实习|学业科研|账单发票|重要通知|低优降噪|求职|实习|学业|科研|账单|发票|重要|噪音|垃圾|广告|低优)"
)
_CATEGORY_ALIASES = {
    "求职": Category.JOB, "实习": Category.JOB, "学业": Category.ACADEMIC, "科研": Category.ACADEMIC,
    "账单": Category.BILLING, "发票": Category.BILLING, "重要": Category.IMPORTANT,
    "噪音": Category.LOW_PRIORITY, "垃圾": Category.LOW_PRIORITY, "广告": Category.LOW_PRIORITY,
    "低优": Category.LOW_PRIORITY,
}
_URGENCY_PATTERNS = (  # 先判断否定与低
    (Urgency.LOW, re.compile(r"不紧急|低紧急|紧急度?(?:设)?(?:为|成)?低|低优先级")),
    (Urgency.MEDIUM, re.compile(r"中(?:等)?紧急|紧急度?(?:设)?(?:为|成)?中")),
    (Urgency.HIGH, re.compile(r"高紧急|紧急度?(?:设)?(?:为|成)?高|高优先级|(?:标(?:记)?|设)(?:为|成)紧急|很紧急|加急")),
)
_NO_REPLY = re.compile(r"(?:不用|不需要|无需|不必)回复")
_NEEDS_REPLY = re.compile(r"(?:需要|记得|要|提醒我)回复|待回复")
_CALENDAR = re.compile(r"(?:建|创建|加|添加|生成|设置?)(?:一?[个条])?(?:日程|日历|提醒)|日程提醒|(?:加|写)(?:到|入|进)(?:日程|日历)")
_ARCHIVE = re.compile(r"归档|存档|保存附件")
_FORBIDDEN = re.compile(r"自动回复|自动发|发送|回信|转发|删除")


def heuristic_parse(natural_text: str) -> tuple[Optional[ParsedRule], list[str]]:
    text = natural_text.strip()
    conditions: list[dict[str, Any]] = []
    for field, pattern in _FIELD_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group("quoted") or match.group("ascii") or match.group("cjk")
            item = {"field": field.value, "op": "contains", "value": value.strip()}
            if item["value"] and item not in conditions:
                conditions.append(item)
    has_text_condition = bool(conditions)
    if re.search(r"(?:没有|不带|无)附件", text):
        conditions.append({"field": "has_attachment", "op": "equals", "value": False})
    elif re.search(r"(?:带|有|含有?)附件", text):
        conditions.append({"field": "has_attachment", "op": "equals", "value": True})
    amount = _AMOUNT.search(text)
    if amount:
        conditions.append({"field": "amount", "op": _AMOUNT_OPS[amount.group(1)].value, "value": float(amount.group(2))})
    if not has_text_condition:
        for keyword in _GENERIC_KEYWORD.finditer(text):
            value = keyword.group("quoted") or keyword.group("word")
            if value not in _GENERIC_STOPWORDS:
                conditions.append({"field": "subject", "op": "contains", "value": value})
                break

    overrides: dict[str, Any] = {}
    target = _CATEGORY_TARGET.search(text)
    if target:
        word = target.group(1)
        overrides["category"] = (_CATEGORY_ALIASES.get(word) or Category(word)).value
    urgency = next((u for u, pattern in _URGENCY_PATTERNS if pattern.search(text)), None)
    if urgency:
        overrides["urgency"] = urgency.value
    if _NO_REPLY.search(text):
        overrides["needs_reply"] = False
    elif _NEEDS_REPLY.search(text):
        overrides["needs_reply"] = True

    actions: list[dict[str, Any]] = []
    if _CALENDAR.search(text):
        actions.append(
            {"server": "calendar_ics", "tool": "create_event", "reason": "按规则生成日程",
             "arguments": {"title": "{{email.subject}}", "start": "{{ai.ddl}}", "email_id": "{{email.id}}"}}
        )
    if _ARCHIVE.search(text):
        actions.append(
            {"server": "file_archiver", "tool": "archive_attachments", "reason": "按规则归档附件",
             "arguments": {"email_id": "{{email.id}}"}}
        )
    warnings = ["规则不支持自动发送、转发或删除邮件，相关要求已忽略"] if _FORBIDDEN.search(text) else []
    if not conditions or not (overrides or actions):
        return None, warnings
    logic = "any" if len(conditions) > 1 and re.search(r"或者|或(?!许)|任一|任意一", text) else "all"
    name = " ".join(text.split())
    parsed = ParsedRule.model_validate(
        {
            "name": name if len(name) <= 24 else name[:23] + "…",
            "conditions": {"logic": logic, "items": conditions[:10]},
            "overrides": overrides,
            "mcp_actions": actions,
        }
    )
    return parsed, warnings


def parse_rule(natural_text: str, config: llm.LLMConfig, tools: Optional[list[ToolInfo]] = None) -> RuleParseResponse:
    """已配置 LLM 时由模型解析；未配置或调用失败时用本地关键词解析。"""
    tools = tools or list(CONTRACT_TOOLS)
    failure: Optional[str] = None
    if config.configured:
        try:
            parsed, warnings = _parse_with_llm(natural_text, config, tools)
        except llm.LLMError as exc:
            failure = str(exc)
        else:
            if parsed is None:
                raise ApiError(ErrorCode.RULE_PARSE_FAILED, "无法把这句话解析为规则，请写明条件和效果", {"warnings": warnings})
            return RuleParseResponse(natural_text=natural_text, parsed=parsed, source=ParseSource.LLM, warnings=warnings)
    parsed, warnings = heuristic_parse(natural_text)
    if parsed is None:
        raise ApiError(
            ErrorCode.RULE_PARSE_FAILED,
            "无法从描述中解析出规则，请写明条件和效果",
            {"warnings": warnings, "llm_error": failure},
        )
    if failure:
        warnings = [f"LLM 解析失败，已改用本地关键词解析：{failure}", *warnings]
    return RuleParseResponse(natural_text=natural_text, parsed=parsed, source=ParseSource.HEURISTIC, warnings=warnings)
