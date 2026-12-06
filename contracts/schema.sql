-- MailAgent Hub SQLite 契约 1.2.0（表结构与 1.0.0 相同）
-- 每个工作区（live / demo）各一份数据库。本脚本可重复执行。
-- 每个连接都需执行: PRAGMA foreign_keys = ON;
-- 时间列一律存 UTC ISO 8601: YYYY-MM-DDTHH:MM:SS+00:00

CREATE TABLE IF NOT EXISTS accounts (
    id                TEXT PRIMARY KEY,
    email             TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name      TEXT NOT NULL,
    provider          TEXT NOT NULL CHECK (provider IN ('qq', '163', 'school', 'custom')),
    imap_host         TEXT,
    imap_port         INTEGER,
    use_ssl           INTEGER NOT NULL DEFAULT 1,
    username          TEXT NOT NULL,
    secret_blob       BLOB,                       -- DPAPI 密文；演示账号为 NULL
    is_demo           INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    last_synced_at    TEXT,
    sync_state        TEXT NOT NULL DEFAULT 'idle'
                      CHECK (sync_state IN ('idle', 'running', 'succeeded', 'failed')),
    sync_fetched      INTEGER NOT NULL DEFAULT 0,
    sync_new          INTEGER NOT NULL DEFAULT 0,
    sync_started_at   TEXT,
    sync_finished_at  TEXT,
    sync_error        TEXT
);

CREATE TABLE IF NOT EXISTS emails (
    id               TEXT PRIMARY KEY,
    account_id       TEXT NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    message_id       TEXT NOT NULL,               -- 邮件缺 Message-ID 时由 mail 模块用内容哈希合成
    folder           TEXT NOT NULL DEFAULT 'INBOX',
    imap_uid         INTEGER,
    subject          TEXT NOT NULL DEFAULT '',
    sender_name      TEXT NOT NULL DEFAULT '',
    sender_address   TEXT NOT NULL DEFAULT '',
    to_json          TEXT NOT NULL DEFAULT '[]',  -- [{"name","address"}]
    cc_json          TEXT NOT NULL DEFAULT '[]',
    date             TEXT NOT NULL,
    snippet          TEXT NOT NULL DEFAULT '',
    body_text        TEXT NOT NULL DEFAULT '',
    body_html        TEXT,
    is_read          INTEGER NOT NULL DEFAULT 0,
    ai_status        TEXT NOT NULL DEFAULT 'pending'
                     CHECK (ai_status IN ('pending', 'done', 'failed')),
    ai_error         TEXT,
    fixture_ai_json  TEXT,                        -- 仅演示邮件: 预置 AIExtraction
    UNIQUE (account_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_emails_date ON emails (date DESC);
CREATE INDEX IF NOT EXISTS idx_emails_account_date ON emails (account_id, date DESC);

CREATE TABLE IF NOT EXISTS attachments (
    id              TEXT PRIMARY KEY,
    email_id        TEXT NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    filename        TEXT NOT NULL,                -- 邮件中的原始文件名（不可信）
    content_type    TEXT NOT NULL,
    size            INTEGER NOT NULL,
    rel_path        TEXT NOT NULL,                -- 相对 WS_DIR，使用清洗后的文件名
    extracted_text  TEXT                          -- PyMuPDF 抽取结果
);

CREATE INDEX IF NOT EXISTS idx_attachments_email ON attachments (email_id);

CREATE TABLE IF NOT EXISTS email_ai (
    email_id               TEXT PRIMARY KEY REFERENCES emails (id) ON DELETE CASCADE,
    category               TEXT NOT NULL
                           CHECK (category IN ('求职实习', '学业科研', '账单发票', '重要通知', '低优降噪')),
    summary                TEXT NOT NULL,
    urgency                TEXT NOT NULL CHECK (urgency IN ('high', 'medium', 'low')),
    ddl                    TEXT,
    action_links_json      TEXT NOT NULL DEFAULT '[]',
    amount_value           REAL,
    amount_currency        TEXT,
    needs_reply            INTEGER NOT NULL CHECK (needs_reply IN (0, 1)),
    source                 TEXT NOT NULL CHECK (source IN ('llm', 'heuristic', 'fixture', 'manual')),
    classified_at          TEXT NOT NULL,
    matched_rule_ids_json  TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_email_ai_category ON email_ai (category);
CREATE INDEX IF NOT EXISTS idx_email_ai_urgency ON email_ai (urgency);

CREATE TABLE IF NOT EXISTS rules (
    id            TEXT PRIMARY KEY,
    natural_text  TEXT NOT NULL,
    parsed_json   TEXT NOT NULL,                  -- ParsedRule
    enabled       INTEGER NOT NULL DEFAULT 1,
    priority      INTEGER NOT NULL DEFAULT 100,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id           TEXT PRIMARY KEY,
    session_id   TEXT NOT NULL REFERENCES chat_sessions (id) ON DELETE CASCADE,
    role         TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content      TEXT NOT NULL DEFAULT '',
    events_json  TEXT NOT NULL DEFAULT '[]',      -- list[AgentEvent]
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages (session_id, created_at);

CREATE TABLE IF NOT EXISTS approvals (
    id              TEXT PRIMARY KEY,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'failed')),
    origin          TEXT NOT NULL CHECK (origin IN ('agent', 'rule', 'manual')),
    server          TEXT NOT NULL,
    tool            TEXT NOT NULL,
    arguments_json  TEXT NOT NULL,
    reason          TEXT NOT NULL DEFAULT '',
    session_id      TEXT REFERENCES chat_sessions (id) ON DELETE SET NULL,
    email_id        TEXT REFERENCES emails (id) ON DELETE SET NULL,
    rule_id         TEXT REFERENCES rules (id) ON DELETE SET NULL,
    result_json     TEXT,                         -- ToolResultPayload
    error           TEXT,
    note            TEXT,
    created_at      TEXT NOT NULL,
    decided_at      TEXT,
    executed_at     TEXT,
    dedupe_key      TEXT UNIQUE                   -- 规则审批: rule:<rule_id>:<email_id>:<server>.<tool>
);

CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals (status, created_at DESC);

-- 状态机兜底: 新记录必须是 pending
CREATE TRIGGER IF NOT EXISTS trg_approvals_insert_pending
BEFORE INSERT ON approvals
WHEN NEW.status <> 'pending'
BEGIN
    SELECT RAISE(ABORT, 'APPROVAL_INVALID_STATE: new approval must be pending');
END;

-- 状态机兜底: 只允许 pending->approved|rejected, approved->executed|failed
CREATE TRIGGER IF NOT EXISTS trg_approvals_transition
BEFORE UPDATE OF status ON approvals
WHEN NOT (
       (OLD.status = 'pending'  AND NEW.status IN ('approved', 'rejected'))
    OR (OLD.status = 'approved' AND NEW.status IN ('executed', 'failed'))
)
BEGIN
    SELECT RAISE(ABORT, 'APPROVAL_INVALID_STATE: illegal transition');
END;

-- 用户批准的内容即执行的内容
CREATE TRIGGER IF NOT EXISTS trg_approvals_immutable_call
BEFORE UPDATE OF server, tool, arguments_json ON approvals
WHEN NEW.server <> OLD.server
  OR NEW.tool <> OLD.tool
  OR NEW.arguments_json <> OLD.arguments_json
BEGIN
    SELECT RAISE(ABORT, 'APPROVAL_INVALID_STATE: call is immutable');
END;
