"""Run from the repository root: python -m tests.bench_backend [--samples N]."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sqlite3
import statistics
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent import pipeline
from backend.agent.mcp_manager import McpManager
from backend.db import approvals, connect, emails, paths
from backend.mail import demo, hooks
from backend.mail.html_text import html_to_text
from backend.mail.parser import parse_bytes
from backend.main import create_app
from backend.schemas import ApprovalOrigin, EmailListQuery, ParsedRule, ToolResultPayload, Workspace

ROWS = 40_000
BATCH = 120
NOW = datetime(2025, 3, 1, 12, tzinfo=timezone.utc)


def seed():
    with connect() as conn:
        conn.execute(
            """INSERT INTO accounts (id, email, display_name, provider, username, created_at)
               VALUES ('acc_bench', 'bench@example.org', 'Bench', 'custom', 'bench', ?)""",
            (NOW.isoformat(),),
        )
        conn.executemany(
            """INSERT INTO emails (id, account_id, message_id, date, subject, snippet, body_text, is_read)
               VALUES (?, 'acc_bench', ?, ?, ?, ?, ?, ?)""",
            (
                (f'eml_bench_{i}', f'<{i}@example.org>', (NOW - timedelta(minutes=i)).isoformat(),
                 'Interview schedule' if i % 20 == 0 else 'Monthly message', f'Message {i}',
                 'Please review the attached information. ' * 35 + (' meeting code ALPHA-9001' if i == 31337 else ''), i % 2)
                for i in range(ROWS)
            ),
        )
        for i in range(20):
            parsed = ParsedRule.model_validate({
                'name': f'Interview {i}', 'conditions': {'items': [
                    {'field': 'subject', 'op': 'regex', 'value': f'Interview|unique-{i}'}
                ]}, 'overrides': {'needs_reply': True},
            })
            conn.execute(
                """INSERT INTO rules (id, natural_text, parsed_json, priority, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (f'rule_bench_{i}', 'Interview', parsed.model_dump_json(), i, NOW.isoformat(), NOW.isoformat()),
            )


def seed_ai():
    with connect() as conn:
        conn.execute(
            """INSERT INTO email_ai (email_id, category, summary, urgency, needs_reply, source, classified_at)
               SELECT id, '重要通知', snippet, 'low', 0, 'heuristic', ? FROM emails
               WHERE rowid % 10 < 7 ON CONFLICT(email_id) DO NOTHING""", (NOW.isoformat(),),
        )
        conn.execute("UPDATE emails SET ai_status='done' WHERE id IN (SELECT email_id FROM email_ai)")


def measure(output, name, samples, loops, call):
    call()
    elapsed = []
    for _ in range(samples):
        start = time.perf_counter()
        for _ in range(loops):
            call()
        elapsed.append(1000 * (time.perf_counter() - start) / loops)
    output[name] = {'median_ms': round(statistics.median(elapsed), 4), 'loops': loops,
                    'samples_ms': [round(value, 4) for value in elapsed]}


async def bench_mcp(output, samples):
    startup, calls = [], []
    for _ in range(samples):
        manager = McpManager()
        start = time.perf_counter()
        try:
            await manager.start()
            assert manager.status('mail_tools').state.value == 'connected', manager.statuses()
            startup.append(1000 * (time.perf_counter() - start))
            async def search():
                result = await manager.call_tool('mail_tools', 'search_emails', {'limit': 1})
                assert result.ok, result
            await search()
            start = time.perf_counter()
            for _ in range(20):
                await search()
            calls.append(1000 * (time.perf_counter() - start) / 20)
        finally:
            await manager.stop()
    for name, values, loops in [('mcp_start_three_stdio', startup, 1), ('mcp_search', calls, 20)]:
        output[name] = {'median_ms': round(statistics.median(values), 4), 'loops': loops,
                        'samples_ms': [round(value, 4) for value in values]}


def run(samples):
    output = {}
    with tempfile.TemporaryDirectory(prefix='mailagent-bench-') as directory, patch.dict(os.environ, {
        'MAILAGENT_DATA_DIR': directory, 'MAILAGENT_LLM_BASE_URL': '', 'MAILAGENT_LLM_MODEL': '',
        'MAILAGENT_LLM_API_KEY': '',
    }):
        started = time.perf_counter()
        seed()
        seed_ms = (time.perf_counter() - started) * 1000
        output['seed_40000'] = {'median_ms': round(seed_ms, 4), 'loops': 1,
                                'samples_ms': [round(seed_ms, 4)], 'bytes': paths.db_path().stat().st_size}

        def database(operation, *args):
            with connect() as conn:
                return operation(conn, *args)

        def approve():
            with connect() as conn:
                item = approvals.create_approval(conn, origin=ApprovalOrigin.MANUAL,
                                                 server='mail_tools', tool='search_emails', arguments={})
                approvals.approve(conn, item.id)
                approvals.mark_executed(conn, item.id, ToolResultPayload(text='ok', structured=None))

        def classify():
            result = pipeline.classify_emails([f'eml_bench_{i}' for i in range(BATCH)], force=True)
            assert result.succeeded == BATCH, result

        def import_demo():
            with tempfile.TemporaryDirectory(dir=directory) as fresh_demo, patch.dict(
                os.environ, {'MAILAGENT_DATA_DIR': fresh_demo}
            ):
                result = demo.import_demo(now=NOW)
                assert result.imported == 20, result

        fixtures = [path.read_bytes() for path in sorted(demo.FIXTURES_DIR.glob('*.eml'))]
        bodies = [parsed.body_html for parsed in map(parse_bytes, fixtures) if parsed.body_html]
        assert len(fixtures) == 20 and bodies
        hooks.set_post_ingest_hook(pipeline.classify_emails)
        try:
            cases = [
                ('sqlite_open_count', 40, lambda: database(emails.count_emails)),
                ('sqlite_email_list', 20, lambda: database(emails.list_emails)),
                ('sqlite_search', 5, lambda: database(emails.list_emails, EmailListQuery(q='interview'))),
                ('sqlite_search_rare', 5, lambda: database(emails.list_emails, EmailListQuery(q='ALPHA-9001'))),
                ('sqlite_category_stats', 5, lambda: database(emails.category_stats)),
                ('approval_create_approve_execute', 30, approve),
                ('eml_parse_20', 10, lambda: list(map(parse_bytes, fixtures))),
                ('html_to_text_fixtures', 50, lambda: list(map(html_to_text, bodies))),
                ('classify_120_with_20_rules', 2, classify),
                ('demo_fresh_import_and_classify', 2, import_demo),
            ]
            for name, loops, call in cases:
                measure(output, name, samples, loops, call)
            with connect() as conn:
                rare = EmailListQuery(q='ALPHA-9001')
                assert emails.list_emails(conn, rare).total == 1
                measure(output, 'sqlite_search_rare_open_connection', samples, 5,
                        lambda: emails.list_emails(conn, rare))
            seed_ai()
            measure(output, 'sqlite_category_stats_70pct_classified', samples, 5,
                    lambda: database(emails.category_stats))
            demo.import_demo(now=NOW)
            measure(output, 'demo_reset_and_classify', samples, 2, lambda: demo.reset_demo(now=NOW))
        finally:
            hooks.set_post_ingest_hook(None)
            paths.set_active_workspace(Workspace.LIVE)
        client = TestClient(create_app(frontend_dist=Path(directory) / 'no-frontend'),
                            base_url='http://127.0.0.1:8000')
        with client:
            def request():
                response = client.get('/api/emails')
                assert response.status_code == 200 and response.json()['total'] == ROWS, response.text
            measure(output, 'asgi_get_emails', samples, 20, request)
        asyncio.run(bench_mcp(output, samples))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('--samples must be positive')
    print(json.dumps({'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version,
                      'platform': platform.platform(), 'emails': ROWS, 'batch': BATCH,
                      'benchmarks': run(args.samples)}, indent=2))


if __name__ == '__main__':
    main()
