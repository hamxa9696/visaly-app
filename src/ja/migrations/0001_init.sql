CREATE TABLE profile_revisions (
    digest TEXT PRIMARY KEY,
    profile_json TEXT NOT NULL,
    confirmed_at TEXT
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    job_json TEXT NOT NULL,
    UNIQUE (source, external_id)
);

CREATE TABLE applications (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    profile_digest TEXT NOT NULL REFERENCES profile_revisions(digest),
    state TEXT NOT NULL CHECK (state IN ('qualified', 'docs_ready', 'parked')),
    model_json TEXT NOT NULL,
    park_reason TEXT,
    UNIQUE (job_id, profile_digest)
);

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL CHECK (type IN ('write_letter')),
    application_id TEXT NOT NULL UNIQUE REFERENCES applications(id),
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'leased', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_id TEXT,
    leased_until INTEGER,
    result_json TEXT
);

CREATE TABLE token_ledger (
    id INTEGER PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    at INTEGER NOT NULL,
    est_in INTEGER NOT NULL CHECK (est_in >= 0),
    est_out INTEGER NOT NULL CHECK (est_out >= 0)
);
