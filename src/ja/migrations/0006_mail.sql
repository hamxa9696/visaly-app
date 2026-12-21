CREATE TABLE mail_cursor (
    mailbox TEXT PRIMARY KEY,
    uidvalidity INTEGER NOT NULL,
    last_uid INTEGER NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE TABLE mail_seen (
    message_key TEXT PRIMARY KEY,
    mailbox TEXT NOT NULL,
    uid INTEGER NOT NULL,
    received_at TEXT,
    sender TEXT,
    subject TEXT,
    application_id TEXT,
    status TEXT,
    action TEXT NOT NULL CHECK (action IN ('recorded', 'unchanged', 'unmatched', 'ambiguous', 'unclear', 'skipped')),
    seen_at TEXT NOT NULL
);
