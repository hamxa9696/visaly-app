CREATE TABLE agent_calls (
    id INTEGER PRIMARY KEY,
    at INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT,
    host TEXT NOT NULL,
    tier TEXT NOT NULL,
    est_in INTEGER NOT NULL CHECK (est_in >= 0),
    est_out INTEGER NOT NULL CHECK (est_out >= 0),
    outcome TEXT NOT NULL CHECK (outcome IN ('ok', 'invalid', 'error', 'limit'))
);

CREATE TABLE run_events (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT,
    detail TEXT
);
CREATE INDEX run_events_kind ON run_events(kind, at);
