-- Each time Visaly fills a form, step by step (formlearn.py). Never an answer, a password or
-- a code: questions by their words and a key, and what happened to each.
CREATE TABLE form_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id TEXT NOT NULL,
    host TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    outcome TEXT
);
CREATE INDEX form_runs_app ON form_runs(app_id, host, started_at);

CREATE TABLE field_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES form_runs(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    field_key TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    kit TEXT,
    source TEXT NOT NULL CHECK (source IN ('bank', 'rule', 'standing', 'model', 'candidate',
                                           'learned', 'none')),
    outcome TEXT NOT NULL CHECK (outcome IN ('filled', 'kept', 'left', 'refused', 'changed')),
    reason TEXT,
    attempts INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX field_events_run ON field_events(run_id);
CREATE INDEX field_events_key ON field_events(field_key)
