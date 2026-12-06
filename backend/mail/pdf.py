"""PDF 附件文本抽取（PyMuPDF）。抽取失败不影响入库。"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

MAX_PAGES = 30
MAX_CHARS = 20000


def extract_text(payload: bytes, content_type: str, filename: str) -> Optional[str]:
    if content_type != "application/pdf" and not filename.lower().endswith(".pdf"):
        return None
    try:
        import pymupdf

        pymupdf.TOOLS.mupdf_display_errors(False)
        with pymupdf.open(stream=payload, filetype="pdf") as document:
            pages = (document[i].get_text() for i in range(min(document.page_count, MAX_PAGES)))
            text = "\n".join(pages).strip()
    except Exception:
        logger.warning("无法抽取 PDF 文本: %r", filename, exc_info=True)
        return None
    return text[:MAX_CHARS] or None
