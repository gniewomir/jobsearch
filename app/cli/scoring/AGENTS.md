Scoring package exposes the offer score calculator

It scores stored offers — anything Scorable-shaped (position name, company name, technology
stack, description, published_at, renewed_at; OfferRecord satisfies this) — against keyword
rules injected at construction (ADR 0007 — the pipeline passes the tuples from the Config DTO,
ADR 0006): +1 per vote_up line matching the offer, -1 per vote_down
line (a line counts once regardless of how many of its values appear), plus a recency
component: +7 if the offer was published (or renewed) today, -1 per calendar day since
publication — renewal re-anchors freshness, offers with no known date get no recency component

After every scraping run the pipeline re-scores all offers in the database with the current
rules, so keyword changes propagate to offers from earlier runs

Best-first ordering happens in SQL (ORDER BY score DESC) when offers are listed, not here

No offer is dropped and scores can be zero or negative
