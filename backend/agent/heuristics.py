"""不调用 LLM 的本地判断：验证码/推广前置降噪，以及未配置 LLM 时的兜底抽取。"""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from backend.agent.mailview import MailView
from backend.schemas import ActionLink, AIExtraction, Category, Money, Urgency

# --- 前置降噪（宁可漏过，不可误杀）------------------------------------------

_OTP_WORD = r"(?:验证码|校验码|动态码|动态密码|verification code|security code|one[- ]time (?:pass)?code|\bOTP\b)"
_OTP = re.compile(
    rf"{_OTP_WORD}[^\d\n]{{0,24}}(?<![\d.])\d{{4,8}}(?![\d.])|(?<![\d.])\d{{4,8}}(?![\d.])[^\d\n]{{0,16}}{_OTP_WORD}",
    re.I,
)
_SECURITY_ALERT = re.compile(
    r"异地登录|异常登录|异常活动|新设备上?登录|风险提示|账号被盗|冻结|密码已(?:修改|重置|更改)|unusual|suspicious", re.I
)
_PROMO_WORDS = (
    "促销", "大促", "特惠", "折扣", "满减", "优惠", "券", "限时", "抢购", "秒杀", "低至", "立减", "立享",
    "返现", "清仓", "福利", "免费领", "名额有限", "爆款", "% off", "discount", "coupon", "flash sale",
)
_UNSUBSCRIBE = re.compile(r"退订|取消订阅|unsubscribe", re.I)
_BULK_LOCAL_PART = re.compile(r"(?:^|[._-])(?:promo|promotion|marketing|ads?|sales?|deals?|edm)(?:$|[._-])", re.I)
# 出现这些内容的邮件一律交给后续分类，不在本地丢进噪音
_PROTECTED = re.compile(
    r"账单|发票|缴费|扣费|扣款|支付成功|订单号|面试(?:邀请|通知|安排|时间)|笔试|录用|offer letter|作业|实验报告|"
    r"考试|论文|导师|答辩|异地登录|安全|密码|到期|停电|停水",
    re.I,
)
OTP_MAX_BODY = 400


def _noise(summary: str) -> AIExtraction:
    return AIExtraction(
        category=Category.LOW_PRIORITY,
        summary=one_line(summary, 120),
        urgency=Urgency.LOW,
        ddl=None,
        action_links=[],
        amount=None,
        needs_reply=False,
    )


def one_line(text: str, limit: int) -> str:
    cleaned = " ".join((text or "").split()) or "（无主题）"
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def detect_noise(mail: MailView) -> Optional[AIExtraction]:
    """纯验证码或明显的推广广告返回低优降噪结果，否则返回 None。"""
    if mail.attachment_names:
        return None
    subject, body = mail.subject, mail.body_text
    sender = mail.sender.name or mail.sender.address
    combined = f"{subject}\n{body}"
    if len(body) <= OTP_MAX_BODY and _OTP.search(combined) and not _SECURITY_ALERT.search(combined):
        return _noise(f"{sender} 的一次性验证码邮件，本地规则已归为噪音")  # 摘要里不带验证码
    if _PROTECTED.search(combined):
        return None
    bulk_sender = bool(_BULK_LOCAL_PART.search(mail.sender.address.partition("@")[0]))
    unsubscribe = bool(_UNSUBSCRIBE.search(combined))
    if not (bulk_sender or unsubscribe):
        return None
    lowered = combined.lower()
    hits = sum(1 for word in _PROMO_WORDS if word in lowered)
    if hits >= (1 if bulk_sender and unsubscribe else 3):
        return _noise(f"{sender} 的推广邮件：{subject}")
    return None


# --- 兜底抽取 -----------------------------------------------------------------

_CATEGORY_WORDS: tuple[tuple[Category, tuple[str, ...]], ...] = (
    # 顺序即平分时的优先级
    (Category.BILLING, ("账单", "发票", "缴费", "缴纳", "应付", "扣费", "扣款", "续费成功", "付款", "报销", "学费", "车票", "支付", "invoice", "receipt")),
    (Category.JOB, ("面试", "笔试", "offer", "录用", "实习", "内推", "招聘", "简历", "投递", "秋招", "春招", "校招", "岗位")),
    (Category.ACADEMIC, ("论文", "导师", "实验报告", "课程", "作业", "考试", "教务", "审稿", "投稿", "学术", "实验室", "答辩", "选课", "课题", "研讨")),
    (Category.IMPORTANT, ("安全", "异地登录", "密码", "到期", "停电", "停水", "续费", "公告", "图书馆", "域名", "逾期", "认证")),
    (Category.LOW_PRIORITY, ("退订", "优惠", "促销", "大促", "广告", "周刊", "订阅号", "限时", "领取")),
)
_STRONG = ("异地登录", "发票", "账单", "缴费", "扣款", "笔试", "面试", "论文", "实验报告", "周刊")
_URL = re.compile(r"https?://[^\s<>()（）\[\]\"'，。；、]+", re.I)
_TRACKING = re.compile(r"unsubscribe|optout|opt-out|track|utm_|/pixel", re.I)
_REPLY = re.compile(
    r"请[^。\n]{0,24}(?:回复|回信|确认)|回我(?:一[封下声]|个)|回(?:个|封)(?:邮件|信)|回复本邮件|直接回复|盼复"
    r"|是否(?:参加|接受)|please (?:reply|confirm|respond)",
    re.I,
)
_DEADLINE_HINT = re.compile(
    r"截止|之前|以前|前(?:把|完成|提交|发|交|通过|支付|缴|回复|确认|续费|归还|处理)|请于|需于|务必[于在]|将于|定于"
    r"|面试时间|考试时间|笔试时间|时间[:：]|到期|deadline|due",
    re.I,
)
_TIME = (
    r"(?:\s*[（(](?:周|星期)?[一二三四五六日天][）)])?"
    r"(?:\s*(?P<period>上午|下午|晚上|晚|中午)?\s*(?P<hour>\d{1,2})\s*(?:[:：时点])\s*(?P<minute>\d{2})?)?"
)
_FULL_DATE = re.compile(r"(?P<year>20\d{2})\s*[-/.年]\s*(?P<month>\d{1,2})\s*[-/.月]\s*(?P<day>\d{1,2})\s*[日号]?" + _TIME)
_MONTH_DAY = re.compile(r"(?<![\d年])(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*[日号]" + _TIME)
_RELATIVE = re.compile(r"(?P<word>今天|今晚|今日|明天|明日|后天)" + _TIME)
_RELATIVE_DAYS = {"今天": 0, "今晚": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2}
_MONEY = re.compile(
    r"(?P<symbol>¥|￥|\$|RMB|CNY|USD)\s*(?P<a>\d[\d,]*(?:\.\d{1,2})?)|(?P<b>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<unit>元|美元)",
    re.I,
)
_MONEY_HINT = re.compile(r"应付|应缴|金额|合计|总计|实付|缴费|扣费|扣款|支付|票价|费用")


def _category(mail: MailView) -> Category:
    subject, body = mail.subject.lower(), mail.body_text[:4000].lower()
    best, best_score = Category.IMPORTANT, 0
    for category, words in _CATEGORY_WORDS:
        score = sum(
            (3 * (word in subject) + (word in body)) * (2 if word in _STRONG else 1) for word in words
        )
        if score > best_score:
            best, best_score = category, score
    return best


def _moment(match: re.Match, day: dt.date) -> Optional[dt.datetime]:
    hour_text = match.group("hour")
    if hour_text is None:
        clock = dt.time(23, 59)
    else:
        hour, minute = int(hour_text), int(match.group("minute") or 0)
        if match.group("period") in ("下午", "晚上", "晚") and hour < 12:
            hour += 12
        if hour > 23 or minute > 59:
            return None
        clock = dt.time(hour, minute)
    return dt.datetime.combine(day, clock).astimezone()  # 按本机时区理解


def find_deadline(mail: MailView) -> Optional[dt.datetime]:
    """只认出现在截止/时间提示词附近、且不早于邮件日期的时间；取最近的一个。"""
    text = f"{mail.subject}\n{mail.body_text[:8000]}"
    sent = mail.date.astimezone()
    found: list[dt.datetime] = []
    for pattern in (_FULL_DATE, _MONTH_DAY, _RELATIVE):
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 24) : match.end() + 12]
            if not _DEADLINE_HINT.search(window):
                continue
            try:
                if pattern is _RELATIVE:
                    day = sent.date() + dt.timedelta(days=_RELATIVE_DAYS[match.group("word")])
                elif pattern is _FULL_DATE:
                    day = dt.date(int(match.group("year")), int(match.group("month")), int(match.group("day")))
                else:
                    day = dt.date(sent.year, int(match.group("month")), int(match.group("day")))
                    if (sent.date() - day).days > 180:
                        day = day.replace(year=sent.year + 1)
            except ValueError:
                continue
            moment = _moment(match, day)
            if moment and moment >= sent:
                found.append(moment)
    return min(found) if found else None


def _amount(text: str) -> Optional[Money]:
    matches = list(_MONEY.finditer(text))
    if not matches:
        return None
    hinted = [m for m in matches if _MONEY_HINT.search(text[max(0, m.start() - 16) : m.start()])]
    chosen = (hinted or matches)[0]
    value = float((chosen.group("a") or chosen.group("b")).replace(",", ""))
    marker = (chosen.group("symbol") or chosen.group("unit") or "").upper()
    return Money(value=value, currency="USD" if marker in ("$", "USD", "美元") else "CNY")


def _links(body: str) -> list[ActionLink]:
    links: list[ActionLink] = []
    seen: set[str] = set()
    for line in body.splitlines():
        for match in _URL.finditer(line):
            url = match.group(0).rstrip(".,:;!?")
            before = line[: match.start()]
            if url in seen or len(url) > 2048 or _TRACKING.search(url) or _UNSUBSCRIBE.search(before[-16:]):
                continue
            seen.add(url)
            label = re.split(r"[。！？.!?]", before.strip(" ：:（(-—>\t"))[-1].strip()
            links.append(ActionLink(label=label[-20:] or "打开链接", url=url))
    return links[:3]


def urgency_for(category: Category, ddl: Optional[dt.datetime], needs_reply: bool, text: str, now: dt.datetime) -> Urgency:
    if category == Category.LOW_PRIORITY:
        return Urgency.LOW
    remaining = (ddl - now) if ddl else None
    if (remaining is not None and remaining <= dt.timedelta(hours=72)) or _SECURITY_ALERT.search(text):
        return Urgency.HIGH
    if (remaining is not None and remaining <= dt.timedelta(days=14)) or needs_reply:
        return Urgency.MEDIUM
    return Urgency.LOW


def extract(mail: MailView, now: dt.datetime) -> AIExtraction:
    noise = detect_noise(mail)
    if noise:
        return noise
    category = _category(mail)
    quiet = category == Category.LOW_PRIORITY
    ddl = None if quiet else find_deadline(mail)
    no_reply_sender = re.search(r"no-?reply|do-?not-?reply", mail.sender.address, re.I)
    needs_reply = not quiet and not no_reply_sender and bool(_REPLY.search(mail.body_text))
    text = f"{mail.subject}\n{mail.body_text}"
    summary = mail.subject.strip() or next((l for l in mail.body_text.splitlines() if l.strip()), "")
    return AIExtraction(
        category=category,
        summary=one_line(summary, 60),
        urgency=urgency_for(category, ddl, needs_reply, text, now),
        ddl=ddl,
        action_links=[] if quiet else _links(mail.body_text),
        amount=_amount(text) if category == Category.BILLING else None,
        needs_reply=needs_reply,
    )
