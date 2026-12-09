"""file_archiver：按分类和日期归档邮件附件，并生成摘要 Markdown（stdio）。

归档布局（SPEC §8.3）::

    <工作区>\\archive\\<分类>\\<YYYY-MM-DD>_<附件名>
    <工作区>\\archive\\<分类>\\<YYYY-MM-DD>_<主题>__<email_id>.summary.md
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from mcp.server.fastmcp import FastMCP

from backend.schemas import Category
from mcp_servers import _common as common
from mcp_servers._filesystem import atomic_write

UNCATEGORIZED = "未分类"
SUMMARY_SUFFIX = ".summary.md"
_META_PREFIX = "<!-- mailagent-archive "
_META_SUFFIX = " -->"

mcp = FastMCP("file_archiver", log_level="WARNING")

def _archived_name(date: str, filename: str) -> str:
    name = f"{date}_{common.safe_filename(filename, default='attachment')}"
    # ".summary.md" 留给摘要文件，避免附件冒充或覆盖摘要
    if name.lower().endswith(SUMMARY_SUFFIX):
        name = name[: -len(SUMMARY_SUFFIX)] + ".attachment.md"
    return name

def _place(directory: Path, name: str, content: bytes) -> Path:
    """写入归档文件。同名且内容相同则复用；内容不同则编号，绝不覆盖。"""
    stem, suffix = Path(name).stem, Path(name).suffix
    for index in range(1, 1000):
        candidate = directory / (name if index == 1 else f"{stem} ({index}){suffix}")
        try:
            with open(candidate, "xb") as handle:
                handle.write(content)
            return candidate
        except FileExistsError:
            if not common.is_link(candidate) and candidate.is_file() and candidate.read_bytes() == content:
                return candidate
    raise ValueError(f"同名文件过多: {name}")

def _inline(text: str) -> str:
    """不可信内容放进 Markdown 行内时转义。"""
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", re.sub(r"\s+", " ", text)).strip()

def _fenced(text: str) -> str:
    """放进代码块：邮件内容里的链接、图片、HTML 都不会被渲染。"""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"

def _summary_markdown(
    row: sqlite3.Row, category: str, date: str, files: list[dict[str, Any]], excerpts: list[tuple[str, str]]
) -> str:
    meta = {
        "email_id": row["id"],
        "category": category,
        "date": date,
        "files": [{"attachment_id": f["attachment_id"], "filename": f["filename"]} for f in files],
    }
    ai = common.ai_of(row)
    lines = [
        _META_PREFIX + json.dumps(meta, ensure_ascii=False) + _META_SUFFIX,
        f"# {_inline(row['subject']) or '（无主题）'}",
        "",
        f"- 分类：{category}",
        f"- 发件人：{_inline(common.format_sender(row))}",
        f"- 邮件时间：{common.local_iso(row['date'])}",
    ]
    if ai:
        lines.append(f"- 紧急度：{ai['urgency']}")
        lines.append(f"- 截止时间：{ai['ddl'] or '无'}")
        if ai["amount"]:
            lines.append(f"- 金额：{ai['amount']['value']:.2f} {ai['amount']['currency']}")
        lines.append(f"- 需要回复：{'是' if ai['needs_reply'] else '否'}")
    lines += ["", "## 摘要", "", _inline(ai["summary"]) if ai else "尚未进行 AI 分类。"]
    if ai and ai["action_links"]:
        lines += ["", "## 行动链接", ""]
        lines += [f"- {_inline(link['label'])}：`{link['url'].replace('`', '%60')}`" for link in ai["action_links"]]
    lines += ["", "## 附件", ""]
    lines += [f"- [{_inline(f['filename'])}](<{quote(f['filename'])}>)（{f['size']} 字节）" for f in files]
    for filename, text in excerpts:
        lines += ["", f"### 内容摘录：{_inline(filename)}", "", _fenced(text[:600])]
    lines += ["", "## 正文摘录", "", _fenced(row["body_text"][:1000]), ""]
    return "\n".join(lines)

@mcp.tool()
def archive_attachments(email_id: str, category: Optional[Category] = None) -> dict[str, Any]:
    """把指定邮件的附件按“分类/日期_文件名”归档到本地目录，并生成摘要 Markdown。

    category 缺省时使用邮件的 AI 分类，尚未分类则归入“未分类”。
    """
    workspace = common.workspace_dir()
    with common.open_database(workspace) as conn:
        row = common.require_email(conn, email_id)
        attachments = common.attachment_rows(conn, email_id)
    if not attachments:
        raise ValueError(f"该邮件没有附件: {email_id}")

    # 先读齐全部源文件，缺任何一个都不留下半份归档
    contents = []
    for item in attachments:
        source = common.ensure_inside(workspace, workspace / item["rel_path"])
        if not source.is_file():
            raise ValueError(f"附件文件丢失: {item['filename']}")
        contents.append(source.read_bytes())

    chosen = category.value if category else (row["category"] or UNCATEGORIZED)
    date = common.local_time(row["date"]).date().isoformat()
    directory = common.ensure_inside(workspace, workspace / "archive" / common.safe_filename(chosen))
    directory.mkdir(parents=True, exist_ok=True)

    files, excerpts = [], []
    for item, content in zip(attachments, contents):
        target = _place(directory, _archived_name(date, item["filename"]), content)
        files.append({"attachment_id": item["id"], "filename": target.name, "path": str(target), "size": len(content)})
        if item["extracted_text"]:
            excerpts.append((target.name, item["extracted_text"]))

    subject = common.safe_filename(row["subject"].replace(".", "_"), default="邮件", max_length=40)
    summary = directory / f"{date}_{subject}__{common.safe_filename(email_id)}{SUMMARY_SUFFIX}"
    atomic_write(summary, _summary_markdown(row, chosen, date, files, excerpts).encode("utf-8"))
    return {
        "email_id": email_id,
        "directory": str(directory),
        "files": [{k: f[k] for k in ("attachment_id", "filename", "path")} for f in files],
        "summary_path": str(summary),
    }

def _read_meta(path: Path) -> Optional[dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as handle:
            first = handle.readline().rstrip("\n")
        if not (first.startswith(_META_PREFIX) and first.endswith(_META_SUFFIX)):
            return None
        meta = json.loads(first[len(_META_PREFIX) : -len(_META_SUFFIX)])
        return meta if isinstance(meta, dict) else None
    except (OSError, ValueError):
        return None

@mcp.tool()
def list_archive(
    category: Optional[str] = None, date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None
) -> dict[str, Any]:
    """列出已归档的附件，可按分类和邮件日期范围（YYYY-MM-DD，含两端）过滤。"""
    workspace = common.workspace_dir()
    root = common.ensure_inside(workspace, workspace / "archive")
    found: list[dict[str, Any]] = []
    for summary in sorted(root.glob(f"*/*{SUMMARY_SUFFIX}")) if root.is_dir() else []:
        if common.is_link(summary) or common.is_link(summary.parent):
            continue
        meta = _read_meta(summary)
        if meta is None or (category and summary.parent.name != category):
            continue
        try:
            date = dt.date.fromisoformat(meta["date"])
            if (date_from and date < date_from) or (date_to and date > date_to):
                continue
            for item in meta["files"]:
                path = summary.parent / Path(item["filename"]).name
                if not common.is_link(path) and path.is_file():
                    found.append(
                        {
                            "category": summary.parent.name,
                            "date": meta["date"],
                            "email_id": meta["email_id"],
                            "filename": path.name,
                            "path": str(path),
                        }
                    )
        except (KeyError, TypeError, ValueError):
            continue
    return {"files": found}

if __name__ == "__main__":
    mcp.run("stdio")
