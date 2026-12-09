"""HTML 邮件正文转可读纯文本。原始 HTML 另行保存，这里只为阅读、检索和 AI 抽取。"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_WHITESPACE = re.compile(r"\s+")
_SKIP = {"script", "style", "head", "title", "noscript", "template", "svg", "object", "iframe"}
_BLOCK = {
    "p", "div", "br", "tr", "li", "ul", "ol", "table", "blockquote", "section", "article",
    "header", "footer", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "center",
}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
_LINE_SPACES = re.compile(r"[ \t　]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_INVISIBLE = re.compile(r"[​-‏⁠﻿͏­]")

class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden: list[str] = []  # 正在跳过的元素栈
        self._links: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        attributes = {k: v or "" for k, v in attrs} if attrs else {}
        if tag not in _VOID and (
            self._hidden or tag in _SKIP or "hidden" in attributes or _HIDDEN_STYLE.search(attributes.get("style", ""))
        ):
            self._hidden.append(tag)
            return
        if self._hidden:
            return
        if tag in _BLOCK:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")
        elif tag in ("td", "th"):
            self.parts.append(" ")
        elif tag == "a":
            self._links.append((attributes.get("href", "").strip(), len(self.parts)))
        elif tag == "img" and attributes.get("alt", "").strip():
            self.parts.append(f"[{attributes['alt'].strip()}]")

    def handle_endtag(self, tag: str) -> None:
        if self._hidden:
            if tag in self._hidden:
                while self._hidden.pop() != tag:
                    pass
            return
        if tag == "a" and self._links:
            href, start = self._links.pop()
            label = "".join(self.parts[start:])
            if href.lower().startswith(("http://", "https://", "mailto:")) and href not in label:
                self.parts.append(f" ({href})")
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(_WHITESPACE.sub(" ", data))

def normalize_text(text: str) -> str:
    text = _INVISIBLE.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).replace("\xa0", " ")
    lines = [_LINE_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()

def html_to_text(html: str) -> str:
    extractor = _Extractor()
    extractor.feed(html)
    extractor.close()
    return normalize_text("".join(extractor.parts))
