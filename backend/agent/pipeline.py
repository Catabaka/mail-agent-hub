"""分类流水线（SPEC §5.2、§11.1）：AI 抽取 → 规则覆盖 → 写库 → 生成待审批动作。"""

from __future__ import annotations

import logging
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import Union

from backend.agent import llm, mailview, rule_engine
from backend.agent.classifier import Classifier, Outcome
from backend.agent.mcp_manager import BUILTIN_SERVER
from backend.db import active_workspace, ai, approvals, connect, emails, rules, use_workspace
from backend.schemas import AISource, ApiError, ApprovalOrigin, ClassifyFailure, ClassifyResponse, Rule

logger = logging.getLogger(__name__)

ENV_CONCURRENCY = "MAILAGENT_LLM_CONCURRENCY"
DEFAULT_CONCURRENCY = 4

def _concurrency() -> int:
    try:
        return max(1, min(16, int(os.environ.get(ENV_CONCURRENCY, DEFAULT_CONCURRENCY))))
    except ValueError:
        return DEFAULT_CONCURRENCY

def _extract(classifier: Classifier, view: mailview.MailView) -> Union[Outcome, Exception]:
    try:
        return classifier.classify(view)
    except Exception as exc:  # 单封失败不能拖垮整批
        logger.exception("分类失败: %s", view.id)
        return exc

def _persist(conn: sqlite3.Connection, view: mailview.MailView, outcome: Outcome, active_rules: list[Rule]) -> int:
    """写入结果并为命中规则的动作创建 pending 审批；返回新建审批数。"""
    applied = rule_engine.apply_rules(active_rules, view, outcome.extraction)
    ai.save_ai_result(
        conn, view.id, applied.extraction, outcome.source,
        matched_rule_ids=applied.matched_rule_ids, error=outcome.error,
    )
    if not applied.actions:
        return 0
    values = rule_engine.placeholder_values(view, applied.extraction)
    created = 0
    for rule, action in applied.actions:
        arguments = rule_engine.expand_arguments(action.arguments, values)
        if arguments is None or action.server == BUILTIN_SERVER:  # 规则永远碰不到草稿/发信
            continue
        approval = approvals.create_approval(
            conn,
            origin=ApprovalOrigin.RULE,
            server=action.server,
            tool=action.tool,
            arguments=arguments,
            reason=action.reason or f"规则「{rule.parsed.name}」建议",
            email_id=view.id,
            rule_id=rule.id,
            dedupe_key=f"rule:{rule.id}:{view.id}:{action.server}.{action.tool}",
        )
        created += approval is not None
    return created

def classify_emails(email_ids: list[str], force: bool = False) -> ClassifyResponse:
    """同步分类。``force=False`` 时跳过已完成的邮件。工作区在整批处理中固定。"""
    with use_workspace(active_workspace()):
        return _run(list(dict.fromkeys(email_ids)), force)

def _run(email_ids: list[str], force: bool) -> ClassifyResponse:
    failures: list[ClassifyFailure] = []
    views: list[mailview.MailView] = []
    skipped = succeeded = created = 0
    if email_ids:
        with connect() as conn:
            for email_id in email_ids:
                try:
                    row = emails.get_email_row(conn, email_id)
                except ApiError as exc:
                    failures.append(ClassifyFailure(email_id=email_id, error=exc.message))
                    continue
                if not force and row["ai_source"] is not None:
                    skipped += 1
                else:
                    views.append(mailview.from_rows(row, emails.list_attachment_rows(conn, email_id)))

    outcomes: list[Union[Outcome, Exception]] = []
    if views:
        with Classifier(llm.load_config()) as classifier:
            workers = min(_concurrency(), len(views)) if classifier.uses_llm else 1
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="classify") as pool:
                    outcomes = list(pool.map(lambda v: _extract(classifier, v), views))
            else:
                outcomes = [_extract(classifier, view) for view in views]

    if outcomes:
        with connect() as conn:
            # Hold the write lock across the source check and save. Savepoints isolate failures
            # so a malformed item cannot roll back prior successes.
            conn.execute("BEGIN IMMEDIATE")
            active_rules = rules.list_rules(conn, enabled_only=True)
            for view, outcome in zip(views, outcomes):
                conn.execute("SAVEPOINT classify_email")
                try:
                    if isinstance(outcome, Exception):
                        message = f"分类失败: {type(outcome).__name__}"
                        ai.mark_ai_failed(conn, view.id, message)
                        failures.append(ClassifyFailure(email_id=view.id, error=message))
                    elif not force and emails.get_email_row(conn, view.id)["ai_source"] == AISource.MANUAL.value:
                        skipped += 1
                    else:
                        created += _persist(conn, view, outcome, active_rules)
                        succeeded += 1
                except Exception as exc:
                    conn.execute("ROLLBACK TO classify_email")
                    if isinstance(exc, ApiError):
                        message = exc.message
                    else:
                        logger.exception("保存分类结果失败: %s", view.id)
                        message = f"保存结果失败: {type(exc).__name__}"
                    failures.append(ClassifyFailure(email_id=view.id, error=message))
                finally:
                    conn.execute("RELEASE classify_email")

    return ClassifyResponse(
        processed=succeeded + len(failures),
        succeeded=succeeded,
        failed=len(failures),
        skipped=skipped,
        approvals_created=created,
        failures=failures,
    )
