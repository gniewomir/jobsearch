# ADR 0003: Shared persistence package — app/db imports nothing from its consumers

## Decisions

- app/cli/db is promoted to app/db: persistence is a shared package, not cli-owned
- dependency direction is one-way — app/db imports nothing from its consumers (app/cli, app/tui, ...); conversions from consumer DTOs (e.g. DeduplicatedJobOffer → OfferRecord) live in the consumer

## Why

- a tui package needs the same persistence as the cli pipeline
- a shared package importing back on cli would drag the scraping layer (jobboards, dedup) into every consumer
