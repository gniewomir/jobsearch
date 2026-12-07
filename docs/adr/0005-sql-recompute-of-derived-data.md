# ADR 0005: Derived-column recompute inside SQLite — SQL-registered consumer callables

## Decisions

- after every scraping run, the pipeline recomputes both derived
  columns (score, passes_filters) for every stored offer in one
  atomic UPDATE; SQLite drives the table scan and calls two
  consumer-defined functions registered on the connection
  (`OfferRepository.recompute_derived_data`)

## Why

- the old pass loaded every stored offer into Python, which was
  one remaining whole-database materialization after streaming
  ingestion (ADR 0004) made the pipeline O(1) per offer in flight

## Trade-off accepted

- per-row Python↔SQLite boundary crossing (negligible at this
  database's size, and cheaper than materializing it in Python)
- the pass's logic is split between the Python shims (app/cli) and
  one SQL statement — less linear to read than the old loop
- Python's sqlite3 has no function-removal API (re-registering with
  None installs a raising stub), so the callables stay registered on
  the connection — scoped by the pipeline's run-scoped connection,
  which closes right after the pass (the last thing it does with it)
