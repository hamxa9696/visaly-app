CREATE TABLE submission_attempts (
    canonical_url TEXT PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES applications(id),
    review_digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('started', 'uncertain', 'confirmed')),
    updated_at TEXT NOT NULL,
    observation TEXT
);
