-- Whether the offer still passes the keyword filters
-- (blacklist_title/blacklist_company/blacklist_tech/whitelist).
--
-- Derived data, same contract as score: the pipeline recomputes it for
-- every stored offer after each scrape, so keyword-file changes
-- propagate to offers from earlier runs. New rows default to 1 —
-- fresh offers were keyword-vetted at scrape time. Non-passing offers
-- stay in the database (auditable under the TUI's 'all' view); the
-- unvetted 'found' view and census hide them, curated statuses are
-- user decisions and are never keyword-hidden.
--
-- Unlike 003 this is a plain ADD COLUMN: SQLite supports it, and
-- no CHECK constraint on offers is touched.
ALTER TABLE offers ADD COLUMN passes_filters INTEGER NOT NULL DEFAULT 1
    CHECK (passes_filters IN (0, 1));
