CREATE TABLE form_sites (
    host TEXT PRIMARY KEY,
    portal TEXT NOT NULL,
    kind TEXT NOT NULL,
    traits_json TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    visits INTEGER NOT NULL DEFAULT 0,
    steps INTEGER NOT NULL DEFAULT 1,
    questions INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE form_questions (
    key TEXT PRIMARY KEY,
    asked TEXT NOT NULL,
    kind TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    required INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0,
    filled INTEGER NOT NULL DEFAULT 0,
    left INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE form_question_sites (
    key TEXT NOT NULL,
    host TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, host)
);

CREATE TABLE form_visits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT,
    host TEXT NOT NULL,
    url TEXT,
    at TEXT NOT NULL,
    fields INTEGER NOT NULL,
    filled INTEGER NOT NULL,
    left_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE form_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    area TEXT NOT NULL,
    site TEXT,
    problem TEXT NOT NULL UNIQUE,
    cause TEXT,
    fix TEXT,
    ref TEXT,
    status TEXT NOT NULL CHECK (status IN ('fixed', 'open', 'workaround'))
)
