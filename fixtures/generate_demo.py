"""重新生成 fixtures/demo/ 下的 20 封演示邮件与 manifest.json。

全部内容虚构：人名、机构、金额、链接均为编造，域名只用保留的 *.example。
日期写成 {{D+N}} 占位符，导入时按导入当天换算（SPEC §10.1）。

用法: .venv\\Scripts\\python.exe fixtures\\generate_demo.py
"""

from __future__ import annotations

import io
import json
import zipfile
from email import policy
from email.header import Header
from email.message import EmailMessage
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

OUT = Path(__file__).resolve().parent / "demo"
FIXED_DATE = "Tue, 01 Dec 2026 09:00:00 +0800"
WATERMARK = "演示数据 · 内容纯属虚构 · 非真实票据或文件"

ACCOUNTS = {
    "qq": {"email": "linxiaoman@qq.example", "display_name": "小满的 QQ 邮箱", "provider": "qq"},
    "163": {"email": "linxiaoman_job@163.example", "display_name": "求职专用 163", "provider": "163"},
    "school": {"email": "2023110456@stu.example.edu.cn", "display_name": "星海大学邮箱", "provider": "school"},
}


def pdf(title: str, lines: list[str]) -> tuple[bytes, str]:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((56, 72), title, fontname="china-s", fontsize=16)
    for index, line in enumerate(lines):
        page.insert_text((56, 116 + index * 22), line, fontname="china-s", fontsize=11)
    page.insert_text((56, 800), WATERMARK, fontname="china-s", fontsize=9, color=(0.7, 0, 0))
    data = document.tobytes(garbage=3, deflate=True, no_new_id=True)
    document.close()
    return data, "application/pdf"


def docx(paragraphs: list[str]) -> tuple[bytes, str]:
    body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in [*paragraphs, WATERMARK])
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>',
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 9, 0, 0))
            archive.writestr(info, content.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def card(title: str, paragraphs: list[str], button: tuple[str, str] | None = None) -> str:
    rows = "".join(f"<p style=\"line-height:1.7\">{escape(p)}</p>" for p in paragraphs)
    action = ""
    if button:
        action = f'<p><a href="{button[1]}" style="background:#2563eb;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none">{escape(button[0])}</a></p>'
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><style>body{font-family:sans-serif}</style></head>"
        f"<body><table width=\"600\"><tr><td><h2>{escape(title)}</h2>{rows}{action}</td></tr></table></body></html>"
    )


def expect(category, summary, urgency, ddl=None, links=(), amount=None, needs_reply=False):
    return {
        "category": category,
        "summary": summary,
        "urgency": urgency,
        "ddl": ddl,
        "action_links": [{"label": label, "url": url} for label, url in links],
        "amount": None if amount is None else {"value": amount, "currency": "CNY"},
        "needs_reply": needs_reply,
    }


def at(days: int, clock: str) -> str:
    return f"{{{{D+{days}}}}}T{clock}:00+08:00"


MAILS: list[dict] = [
    # ------------------------------------------------------------------ 求职实习
    dict(
        name="01_job_written_test", account="qq", offset=-3, read=False,
        sender=("星河科技校园招聘", "campus@xinghe.example"),
        subject="【星河科技】秋招补录·后端开发岗在线笔试通知",
        text="林小满同学：\n\n你好！你投递的“后端开发工程师（2027 届）”已通过简历筛选，现邀请你参加在线笔试。\n\n"
             "笔试截止时间：{{D+2}} 19:00（逾期视为放弃）\n时长：120 分钟，含 20 道选择题和 3 道编程题\n"
             "考试入口：https://exam.xinghe.example/entry?role=backend\n\n"
             "请提前调试摄像头与网络，考试期间不得切换页面。\n\n星河科技招聘组\n（本邮件为系统发送，无需回复）",
        html=card("秋招补录 · 在线笔试通知",
                  ["林小满同学，你已通过简历筛选。", "笔试截止时间：{{D+2}} 19:00，时长 120 分钟。",
                   "请提前调试摄像头与网络。"], ("进入笔试", "https://exam.xinghe.example/entry?role=backend")),
        expected=expect("求职实习", "星河科技后端岗在线笔试需在截止时间前完成，时长 120 分钟。", "high",
                        at(2, "19:00"), [("进入笔试", "https://exam.xinghe.example/entry?role=backend")]),
    ),
    dict(
        name="02_job_interview", account="163", offset=-5, read=False,
        sender=("云帆智能 HR 王老师", "hr@yunfan.example"),
        subject="面试邀请：云帆智能后端实习一面（请回复确认时间）",
        text="小满你好，\n\n看过你的笔试成绩和项目经历，想邀请你参加后端实习岗位第一轮技术面试。\n\n"
             "可选时间（线上，约 45 分钟）：\n  A. {{D+3}} 10:00\n  B. {{D+3}} 15:30\n  C. {{D+4}} 14:00\n\n"
             "请在 {{D+1}} 18:00 前回复本邮件告知你选择的场次，或点击链接确认：\nhttps://hr.yunfan.example/confirm/a81\n\n"
             "面试前请准备一段 3 分钟的项目介绍。\n\n王老师 | 云帆智能人力资源部",
        expected=expect("求职实习", "云帆智能邀请参加后端实习一面，需在截止前回复选择场次。", "high",
                        at(1, "18:00"), [("确认面试场次", "https://hr.yunfan.example/confirm/a81")], needs_reply=True),
    ),
    dict(
        name="03_job_offer", account="163", offset=-28, read=False,
        sender=("墨池软件人才发展部", "talent@mochi.example"),
        subject="录用意向书｜墨池软件 2027 寒假实习",
        text="林小满同学：\n\n恭喜你通过全部面试环节！附件是你的实习录用意向书，请仔细阅读。\n\n"
             "如接受该意向，请在 {{D+5}} 前回复邮件确认，并注明可到岗日期。\n\n墨池软件人才发展部",
        attachments=[("墨池软件_实习录用意向书.pdf", *pdf("墨池软件 实习录用意向书", [
            "录用对象：林小满", "岗位：服务端开发实习生", "实习地点：星海市（线下）",
            "实习补贴：以双方签署的正式协议为准", "请按邮件正文所述期限回复确认。"]))],
        expected=expect("求职实习", "墨池软件发来寒假实习录用意向书，需回复确认并注明到岗日期。", "medium",
                        at(5, "23:59"), needs_reply=True),
    ),
    dict(
        name="04_job_referral", account="qq", offset=-50, read=True,
        sender=("陈知行（学长）", "chenzhixing@mail.example"),
        subject="内推机会：我们组在招实习生，要不要把简历发我？",
        text="小满，\n\n我是计算机学院高两届的陈知行。我们组（数据平台）最近在招实习生，主要写 Python 和 Go。\n"
             "如果你感兴趣，回我一封邮件，带上最新简历和每周可实习天数，我帮你走内推。\n\n不着急，想清楚再回就行。\n\n知行",
        expected=expect("求职实习", "学长提供数据平台组实习内推，想参加需回信附简历和可实习天数。", "medium",
                        needs_reply=True),
    ),
    # ------------------------------------------------------------------ 学业科研
    dict(
        name="05_acad_advisor_paper", account="school", offset=-8, read=False,
        sender=("周明远", "zhoumingyuan@cs.example.edu.cn"),
        subject="论文初稿进度？请尽快发我修改版",
        text="小满：\n\n上次组会说好的论文初稿修改版，我还没收到。会议投稿时间很紧，"
             "请务必在 {{D+2}} 22:00 前把第三、四章的修改版发给我，实验部分的对比表格要补齐。\n\n"
             "附件是我对上一版的批注，请逐条回应。收到请回复。\n\n周明远",
        attachments=[("初稿批注_v2.pdf", *pdf("论文初稿批注（第二版）", [
            "1. 第三章方法描述缺少复杂度分析。", "2. 表 4 需要补充两个基线方法。",
            "3. 实验设置应说明随机种子与重复次数。", "4. 相关工作部分请压缩到一页以内。"]))],
        expected=expect("学业科研", "导师催交论文第三、四章修改版，需逐条回应批注并回复确认。", "high",
                        at(2, "22:00"), needs_reply=True),
    ),
    dict(
        name="06_acad_lab_report", account="school", offset=-20, read=False, charset="gb2312",
        sender=("操作系统课程组", "os-course@cs.example.edu.cn"),
        subject="【操作系统】实验三报告提交提醒",
        text="各位同学：\n\n实验三（进程调度）报告请于 {{D+1}} 23:59 前提交到课程平台，逾期按 60% 计分。\n"
             "提交入口：https://lms.example.edu.cn/os/lab3\n\n报告模板见附件，请保留首页的学号与姓名。\n\n操作系统课程组",
        attachments=[("实验报告模板:OS-Lab3/初版?.docx", *docx(
            ["操作系统实验三：进程调度", "学号：        姓名：", "一、实验目的", "二、实现思路", "三、结果与分析"]))],
        expected=expect("学业科研", "操作系统实验三报告需在截止前提交课程平台，逾期按 60% 计分。", "high",
                        at(1, "23:59"), [("提交实验报告", "https://lms.example.edu.cn/os/lab3")]),
    ),
    dict(
        name="07_acad_course_group", account="qq", offset=-26, read=True,
        sender=("数据库课程群·助教李想", "db-ta@cs.example.edu.cn"),
        subject="[课程群通知] 数据库大作业分组与答辩安排",
        text="同学们好：\n\n数据库大作业按 3~4 人一组。请各组长在 {{D+7}} 17:00 前回复本邮件，"
             "提交组员名单和选题。\n答辩暂定在 {{D+16}} 下午，具体教室另行通知。\n\n分组要求见附件。\n\n助教 李想",
        attachments=[("数据库大作业分组要求.pdf", *pdf("数据库系统 大作业分组要求", [
            "每组 3-4 人，设组长一名。", "选题需包含 ER 图、关系模式与索引设计。",
            "答辩每组 12 分钟，另有 5 分钟提问。"]))],
        expected=expect("学业科研", "数据库大作业需组长在截止前回复组员名单与选题。", "medium",
                        at(7, "17:00"), needs_reply=True),
    ),
    dict(
        name="08_acad_conference", account="school", offset=-52, read=True,
        sender=("ICSDE 2027 Program Committee", "pc@icsde2027.example"),
        subject="ICSDE 2027 审稿结果：论文录用，请按时提交终稿",
        text="尊敬的作者：\n\n您投稿的论文（编号 214）经评审已被录用为短文。请根据审稿意见修改，"
             "并在 {{D+12}} 23:59 前通过投稿系统提交终稿：\nhttps://submit.icsde2027.example/camera-ready/214\n\n"
             "至少一位作者需完成注册。\n\n程序委员会",
        expected=expect("学业科研", "论文被 ICSDE 2027 录用为短文，需在截止前提交终稿。", "medium",
                        at(12, "23:59"), [("提交终稿", "https://submit.icsde2027.example/camera-ready/214")]),
    ),
    # ------------------------------------------------------------------ 账单发票
    dict(
        name="09_bill_cloud", account="qq", offset=-12, read=False,
        sender=("云杉云账单中心", "billing@yunshan-cloud.example"),
        subject="【云杉云】本月账单已出，应付 128.50 元（附电子发票）",
        text="尊敬的用户：\n\n您本月云服务器与对象存储账单合计 ¥128.50。\n请于 {{D+10}} 前完成支付，逾期实例将被暂停。\n"
             "支付链接：https://console.yunshan-cloud.example/billing/pay\n\n电子发票见附件。\n\n云杉云",
        html=card("本月账单", ["云服务器与对象存储合计 ¥128.50。", "请于 {{D+10}} 前完成支付，逾期实例将被暂停。"],
                  ("立即支付", "https://console.yunshan-cloud.example/billing/pay")),
        attachments=[("云杉云_电子发票.pdf", *pdf("云杉云 电子发票（演示）", [
            "发票编号：DEMO-YS-000128", "购买方：林小满", "项目：云服务器、对象存储", "价税合计：￥128.50"]))],
        expected=expect("账单发票", "云杉云本月账单 128.50 元需按期支付，附电子发票。", "medium",
                        at(10, "23:59"), [("支付账单", "https://console.yunshan-cloud.example/billing/pay")], 128.50),
    ),
    dict(
        name="10_bill_rail", account="163", offset=-72, read=True,
        sender=("迅达铁旅电子发票", "invoice@xunda-rail.example"),
        subject="您的高铁电子发票已开具（星海南 → 云州东）",
        text="尊敬的旅客：\n\n您购买的高铁车票电子发票已开具，票价金额 ¥553.00。\n行程：星海南 → 云州东，二等座。\n"
             "发票文件见附件，可用于报销，请妥善保存。\n\n迅达铁旅",
        attachments=[("高铁电子发票_星海南-云州东.pdf", *pdf("铁路电子客票 发票（演示）", [
            "发票编号：DEMO-XD-000553", "乘车人：林小满", "区间：星海南 - 云州东", "席别：二等座", "票价：￥553.00"]))],
        expected=expect("账单发票", "星海南至云州东高铁电子发票 553.00 元已开具，可用于报销。", "low", amount=553.00),
    ),
    dict(
        name="11_bill_tuition", account="school", offset=-30, read=False,
        sender=("星海大学财务处", "finance@example.edu.cn"),
        subject="缴费通知：本学年学费及住宿费",
        text="林小满同学：\n\n你本学年应缴学费与住宿费合计 6200.00 元，请于 {{D+6}} 17:00 前通过校园统一支付平台缴纳：\n"
             "https://pay.example.edu.cn/tuition\n\n明细见附件。逾期将影响选课与成绩查询。请勿向任何个人账户转账。\n\n财务处",
        attachments=[("缴费明细.pdf", *pdf("星海大学 缴费明细（演示）", [
            "学号：2023110456", "学费：￥5000.00", "住宿费：￥1200.00", "合计：￥6200.00"]))],
        expected=expect("账单发票", "学费及住宿费合计 6200 元需在截止前通过统一支付平台缴纳。", "medium",
                        at(6, "17:00"), [("缴纳学费", "https://pay.example.edu.cn/tuition")], 6200.00),
    ),
    dict(
        name="12_bill_subscription", account="qq", offset=-96, read=True,
        sender=("光影视频会员中心", "vip@guangying.example"),
        subject="自动续费成功：连续包月会员 25.00 元",
        text="亲爱的会员：\n\n您的连续包月会员已自动续费成功，扣款金额 25.00 元。\n"
             "如需取消自动续费，请在“我的-会员中心”操作。\n\n光影视频",
        expected=expect("账单发票", "视频会员连续包月自动续费扣款 25.00 元成功。", "low", amount=25.00),
    ),
    # ------------------------------------------------------------------ 重要通知
    dict(
        name="13_notice_security", account="163", offset=-1, read=False,
        sender=("邮箱安全中心", "security@safe-mail.example"),
        subject="安全提醒：你的邮箱在新设备上登录",
        text="你好，\n\n系统检测到你的邮箱刚刚在一台新设备上登录（地点：北湾市，设备：Linux 浏览器）。\n"
             "如果不是你本人操作，请立即修改密码并检查授权码：\nhttps://safe-mail.example/account/check\n\n"
             "如果是你本人，可忽略本邮件。",
        expected=expect("重要通知", "邮箱出现新设备异地登录，若非本人需立即改密并检查授权码。", "high",
                        links=[("检查账号安全", "https://safe-mail.example/account/check")]),
    ),
    dict(
        name="14_notice_library", account="school", offset=-10, read=False,
        sender=("星海大学图书馆", "library@example.edu.cn"),
        subject="图书即将到期提醒（2 册）",
        text="林小满同学：\n\n你借阅的《数据库系统实现》《操作系统导论》将于 {{D+2}} 21:00 到期。\n"
             "可在线续借一次：https://lib.example.edu.cn/renew\n逾期将按每册每天 0.1 元计费并暂停借阅权限。\n\n图书馆",
        expected=expect("重要通知", "两册借阅图书即将到期，需归还或在线续借。", "high",
                        at(2, "21:00"), [("在线续借", "https://lib.example.edu.cn/renew")]),
    ),
    dict(
        name="15_notice_power", account="school", offset=-36, read=True,
        sender=("后勤服务中心", "logistics@example.edu.cn"),
        subject="停电通知：南苑 3 号宿舍楼线路检修",
        text="各位住宿同学：\n\n南苑 3 号楼将于 {{D+4}} 08:00 至 12:00 进行配电线路检修，期间全楼停电。\n"
             "请提前为电脑和手机充电，离开宿舍时关闭大功率电器。\n\n后勤服务中心",
        expected=expect("重要通知", "南苑 3 号宿舍楼将在指定上午停电检修，请提前充电并关闭电器。", "medium",
                        at(4, "08:00")),
    ),
    dict(
        name="16_notice_domain", account="qq", offset=-48, read=False,
        sender=("域途域名服务", "notice@yutu-domain.example"),
        subject="您的域名 xiaoman-notes.example 即将到期",
        text="您好，\n\n您名下的域名 xiaoman-notes.example 将于 {{D+6}} 到期。到期后解析将停止，个人博客无法访问。\n"
             "续费入口：https://yutu-domain.example/renew\n\n域途域名服务",
        expected=expect("重要通知", "个人博客域名即将到期，需及时续费以免解析中断。", "medium",
                        at(6, "23:59"), [("续费域名", "https://yutu-domain.example/renew")]),
    ),
    # ------------------------------------------------------------------ 低优降噪
    dict(
        name="17_noise_otp", account="qq", offset=-2, read=True, charset="raw-gbk",
        sender=("云门账号中心", "no-reply@yunmen-account.example"),
        subject="【云门账号】登录验证码",
        text="您的登录验证码是 482913，10 分钟内有效。\n请勿将验证码告诉他人。如非本人操作，请忽略本邮件。",
        expected=expect("低优降噪", "云门账号登录验证码邮件，10 分钟内有效。", "low"),
    ),
    dict(
        name="18_noise_promo", account="qq", offset=-4, read=False, charset="gbk",
        sender=("好物集市", "promo@haowu-mall.example"),
        subject="★年终大促★ 全场满 300 减 50，限时 48 小时！",
        text=None,
        html=card("年终大促 · 限时 48 小时",
                  ["全场满 300 减 50，爆款低至五折！", "会员专享券已放入你的账户。",
                   "如不想再收到此类邮件，可在页面底部退订。"], ("马上抢购", "https://haowu-mall.example/sale?utm=mail"))
             + "<div style=\"display:none\">预览占位文字</div><script>track()</script>",
        expected=expect("低优降噪", "好物集市年终大促推广邮件，无需处理。", "low"),
    ),
    dict(
        name="19_noise_newsletter", account="163", offset=-60, read=True,
        sender=("开发者周刊", "weekly@devweekly.example"),
        subject="开发者周刊 第 128 期｜SQLite WAL 模式实践、类型提示进阶",
        text="本期内容：\n- SQLite WAL 模式在桌面应用中的实践\n- Python 类型提示进阶\n- 开源项目推荐 5 则\n\n"
             "在线阅读：https://devweekly.example/issues/128\n退订：https://devweekly.example/unsubscribe",
        html=card("开发者周刊 第 128 期", ["SQLite WAL 模式在桌面应用中的实践", "Python 类型提示进阶", "开源项目推荐 5 则"],
                  ("在线阅读", "https://devweekly.example/issues/128")),
        expected=expect("低优降噪", "开发者周刊订阅内容，可有空再看。", "low"),
    ),
    dict(
        name="20_noise_recruit_ads", account="163", offset=-120, read=False,
        sender=("职达招聘推荐", "ads@zhida-jobs.example"),
        subject="你有 99+ 个“高薪岗位”待查看｜限时领取面试训练营",
        text="亲爱的求职者：\n\n为你精选了大量热门岗位！报名面试训练营立享优惠，名额有限。\n"
             "查看详情：https://zhida-jobs.example/camp\n\n退订请点击页面底部链接。",
        expected=expect("低优降噪", "招聘平台群发的岗位与训练营广告，无需处理。", "low"),
    ),
]


def pin_boundaries(message, number: str) -> None:
    """MIME 分隔符默认是随机的；固定下来，脚本才能逐字节复现同一批文件。"""
    for index, part in enumerate(p for p in message.walk() if p.is_multipart()):
        part.set_boundary(f"=_mailagent_{number}_{index}")


def build(mail: dict) -> bytes:
    number = mail["name"].split("_")[0]
    recipient = ACCOUNTS[mail["account"]]["email"]
    name, address = mail["sender"]
    charset = mail.get("charset", "utf-8")
    message_id = f"<demo-{number}@mailagent.example>"
    attachments = mail.get("attachments", [])

    if charset == "raw-gbk":  # 部分老系统直接发送未编码的 GBK 头部
        head = [
            f'From: "{name}" <{address}>', f"To: {recipient}", f"Subject: {mail['subject']}",
            f"Date: {FIXED_DATE}", f"Message-ID: {message_id}", "MIME-Version: 1.0",
            "Content-Type: text/plain; charset=gbk", "Content-Transfer-Encoding: 8bit", "",
        ]
        return "\r\n".join([*head, *mail["text"].split("\n"), ""]).encode("gbk")

    if charset in ("gbk", "gb2312"):
        parts = []
        if mail.get("text"):
            parts.append(MIMEText(mail["text"], "plain", charset))
        if mail.get("html"):
            parts.append(MIMEText(mail["html"].replace('charset="utf-8"', f'charset="{charset}"'), "html", charset))
        if len(parts) == 1 and not attachments:
            message = parts[0]
        else:
            message = MIMEMultipart("mixed")
            for part in parts:
                message.attach(part)
        for filename, payload, content_type in attachments:
            part = MIMEApplication(payload, content_type.split("/")[1])
            part.add_header("Content-Disposition", "attachment", filename=(charset, "", filename))
            message.attach(part)
        message["From"] = formataddr((Header(name, charset).encode(), address))
        message["To"] = recipient
        message["Subject"] = Header(mail["subject"], charset).encode()
        message["Date"] = FIXED_DATE
        message["Message-ID"] = message_id
        pin_boundaries(message, number)
        return message.as_bytes(policy=policy.compat32.clone(linesep="\r\n"))

    message = EmailMessage()
    message["From"] = formataddr((name, address))
    message["To"] = recipient
    message["Subject"] = mail["subject"]
    message["Date"] = FIXED_DATE
    message["Message-ID"] = message_id
    message.set_content(mail["text"], cte="base64")
    if mail.get("html"):
        message.add_alternative(mail["html"], subtype="html", cte="base64")
    for filename, payload, content_type in attachments:
        maintype, subtype = content_type.split("/", 1)
        message.add_attachment(payload, maintype=maintype, subtype=subtype, filename=filename)
    pin_boundaries(message, number)
    return message.as_bytes(policy=policy.SMTP)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.eml"):
        old.unlink()
    entries = []
    for mail in MAILS:
        filename = f"{mail['name']}.eml"
        (OUT / filename).write_bytes(build(mail))
        entries.append(
            {
                "file": filename,
                "account": mail["account"],
                "date_offset_hours": mail["offset"],
                "is_read": mail["read"],
                "expected": mail["expected"],
            }
        )
    manifest = {"accounts": [{"key": k, **v} for k, v in ACCOUNTS.items()], "emails": entries}
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"写入 {len(entries)} 封邮件到 {OUT}")


if __name__ == "__main__":
    main()
