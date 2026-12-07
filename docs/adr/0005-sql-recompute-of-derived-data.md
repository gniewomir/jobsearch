# ADR 0005: Derived-column recompute inside SQLite — SQL-registered consumer callables

## Decisions

- after every scraping run, the pipeline recomputes both derived
  columns (score, passes_filters) for every stored offer in one
  atomic UPDATE; SQLite drives the table scan and calls two
  consumer-defined functions registered on the connection
  (`OfferRepository.recompute_derived_data`)
- the callables receive raw stored columns (name/company/tech json/
  description/dates, exactly as stored) and return the computed
  scalar; the scoring and keyword rules stay in app/cli (ADR 0003) —
  app/db supplies only the mechanism and knows nothing about them
- the callables are built by `recompute_callables` in app/cli/main.py,
  a factory so the pass and any verification construct the identical
  pair
- `OfferRepository.set_derived_data` (executemany of precomputed
  triples over a materialized `list()` of offers) is removed
- the pass runs in the finally of the scrape (success and crash
  alike): even a crashed run leaves every offer committed so far —
  partials included — scored and filtered under the current rules,
  completing ADR 0004's crash resilience; on the crash path a pass
  failure is logged instead of raised, because an exception raised
  in a finally replaces (masks) the in-flight board failure — on
  the success path it stays fail-loud

## Why

- the old pass loaded every stored offer into Python — descriptions
  included, plus a per-offer urls query the pass never read — the
  one remaining whole-database materialization after streaming
  ingestion (ADR 0004) made the pipeline O(1) per offer in flight
- a single UPDATE is one transaction: the pass stays atomic — a
  callable that raises aborts it with nothing committed, the same
  all-or-nothing semantics the old single executemany transaction had
- registration is the same dependency-direction trick as the
  Scorable/TextualOffer protocols: consumer logic runs inside the
  database's loop without app/db importing the consumer

## Trade-off accepted

- per-row Python↔SQLite boundary crossing (negligible at this
  database's size, and cheaper than materializing it in Python)
- the pass's logic is split between the Python shims (app/cli) and
  one SQL statement — less linear to read than the old loop
- Python's sqlite3 has no function-removal API (re-registering with
  None installs a raising stub), so the callables stay registered on
  the connection — scoped by the pipeline's run-scoped connection,
  which closes right after the pass (the last thing it does with it)
