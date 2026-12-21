CREATE TABLE board_fetches (
    board TEXT PRIMARY KEY,
    etag TEXT,
    checked_at TEXT NOT NULL
);

CREATE TABLE board_limits (
    host TEXT PRIMARY KEY,
    retry_at REAL NOT NULL
);

CREATE TABLE vacancies (
    id TEXT PRIMARY KEY,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    vacancy_json TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    missed_runs INTEGER NOT NULL DEFAULT 0,
    UNIQUE (board, external_id)
);

CREATE TABLE application_outcomes (
    id INTEGER PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES applications(id),
    status TEXT NOT NULL CHECK (status IN ('submitted', 'acknowledged', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn')),
    at TEXT NOT NULL,
    reference TEXT,
    evidence_json TEXT NOT NULL,
    UNIQUE (application_id, status, evidence_json)
);
