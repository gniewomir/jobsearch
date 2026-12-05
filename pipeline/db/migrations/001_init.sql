-- Initial schema: the HTTP response cache (see pipeline/jobboards/http.py).
-- Job offers and application status will arrive in later migrations.
CREATE TABLE IF NOT EXISTS http_cache (
    key TEXT PRIMARY KEY,          -- sha256("<METHOD> <url>\n" [+ request body]), hex
    method TEXT,                   -- NULL on entries imported from the legacy .http_cache/
    url TEXT,
    status INTEGER NOT NULL CHECK (status BETWEEN 200 AND 299),
    response_body BLOB NOT NULL,
    stored_at REAL NOT NULL        -- unix epoch seconds; TTL is applied at read time
);
