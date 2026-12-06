"""公共夹具。每个测试使用独立的临时数据目录，绝不触碰用户的真实数据。"""

from __future__ import annotations

import pytest

from backend.db import ai, connect
from backend.mail.hooks import set_post_ingest_hook
from backend.schemas import AIExtraction, AISource, ClassifyResponse


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.setenv("MAILAGENT_DATA_DIR", str(root))
    set_post_ingest_hook(None)
    yield root.resolve()
    set_post_ingest_hook(None)


def classify_from_fixtures(email_ids: list[str]) -> ClassifyResponse:
    """测试替身：代替下一轮的分类流水线，把演示邮件的预置结果写入 email_ai。"""
    with connect() as conn:
        for email_id in email_ids:
            raw = conn.execute("SELECT fixture_ai_json FROM emails WHERE id = ?", (email_id,)).fetchone()[0]
            ai.save_ai_result(conn, email_id, AIExtraction.model_validate_json(raw), AISource.FIXTURE)
    return ClassifyResponse(
        processed=len(email_ids), succeeded=len(email_ids), failed=0, skipped=0, approvals_created=0, failures=[]
    )


@pytest.fixture
def classifier():
    set_post_ingest_hook(classify_from_fixtures)
    return classify_from_fixtures
