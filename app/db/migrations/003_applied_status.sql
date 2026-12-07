-- Offer status 'applied' — the user applied to the offer (set from the TUI).
-- No semantic change for the pipeline: upserts still never touch status.
--
-- SQLite cannot ALTER a CHECK constraint in place, so offers is rebuilt.
-- The rebuild backs up both tables first (plain tables, no FKs), then
-- drops offer_urls before offers — DROP TABLE on a parent fires ON DELETE
-- actions (connection.py keeps foreign_keys ON, and the migration runner
-- wraps this script in a transaction, where PRAGMA foreign_keys is a
-- no-op), so dropping offers first would CASCADE-wipe offer_urls.
-- offers keeps its ids (INTEGER PRIMARY KEY is copied verbatim), so the
-- restored offer_urls rows reference the same offers as before.
CREATE TABLE offers_backup (
    id INTEGER PRIMARY KEY,
    company_slug TEXT NOT NULL,
    position_slug TEXT NOT NULL,
    job_id TEXT NOT NULL,
    jobboard_name TEXT NOT NULL,
    position_name TEXT NOT NULL,
    company_name TEXT NOT NULL,
    published_at TEXT,
    renewed_at TEXT,
    technology_stack TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'found',
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL
);
INSERT INTO offers_backup
    SELECT id, company_slug, position_slug, job_id, jobboard_name,
           position_name, company_name, published_at, renewed_at,
           technology_stack, description, score, status,
           first_seen_at, last_seen_at
    FROM offers;

CREATE TABLE offer_urls_backup (
    offer_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    PRIMARY KEY (offer_id, url)
);
INSERT INTO offer_urls_backup SELECT offer_id, url FROM offer_urls;

DROP TABLE offer_urls;
DROP TABLE offers;

-- Same shape as 002_offers.sql, with 'applied' added to the status CHECK.
CREATE TABLE offers (
    id INTEGER PRIMARY KEY,
    company_slug TEXT NOT NULL,          -- slugify(company_name), the dedup identity half
    position_slug TEXT NOT NULL,        -- slugify(position_name), the dedup identity half
    job_id TEXT NOT NULL,               -- jobboard id of the first occurrence
    jobboard_name TEXT NOT NULL,        -- jobboard of the first occurrence
    position_name TEXT NOT NULL,
    company_name TEXT NOT NULL,
    published_at TEXT,                  -- ISO 8601, NULL when unknown
    renewed_at TEXT,                    -- ISO 8601, NULL when unknown
    technology_stack TEXT NOT NULL DEFAULT '[]',  -- JSON array of technologies
    description TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'found'
        CHECK (status IN ('found', 'shortlisted', 'applied', 'rejected')),
    first_seen_at REAL NOT NULL,        -- unix epoch seconds; never updated afterwards
    last_seen_at REAL NOT NULL,         -- unix epoch seconds; bumped on every upsert
    UNIQUE (company_slug, position_slug)
);

CREATE TABLE offer_urls (
    offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    PRIMARY KEY (offer_id, url)
);

INSERT INTO offers
    SELECT id, company_slug, position_slug, job_id, jobboard_name,
           position_name, company_name, published_at, renewed_at,
           technology_stack, description, score, status,
           first_seen_at, last_seen_at
    FROM offers_backup;
INSERT INTO offer_urls SELECT offer_id, url FROM offer_urls_backup;

DROP TABLE offers_backup;
DROP TABLE offer_urls_backup;
