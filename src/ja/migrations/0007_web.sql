CREATE TABLE web_tasks (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    ref TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    progress TEXT,
    result_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX web_tasks_status ON web_tasks(status, created_at);

CREATE TABLE sentence_feedback (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL,
    folder TEXT NOT NULL,
    para TEXT,
    name TEXT,
    text TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('keep', 'edit', 'cut', 'no')),
    note TEXT,
    at TEXT NOT NULL
);

CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    at TEXT NOT NULL
);

CREATE TABLE saved_jobs (
    vacancy_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('saved', 'hidden')),
    at TEXT NOT NULL
)
