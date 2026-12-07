# ADR 0002: Config-driven query generation — canonical search config, no hand-crafted URLs

## Decisions

- search criteria are expressed as YAML config 
- config vocabulary is job board agnostic and translated to per board specifics 
- every criterion is optional — an absent key means "unrestricted" for that dimension; when set, it narrows the search
- "unrestricted" translates per dimension:
  * `city` absent → one all-locations query per technology (the city ∪ remote
    pair collapses — an all-locations query already contains remote offers)
  * `technologies` absent → a single query without the technology facet
  * `seniority` absent → no seniority facet in queries, and the post-scrape
    seniority filter demands nothing
- a key that is present must be valid and non-empty; present-but-empty lists
  stay a fatal error — "unrestricted" is expressed by absence, not by `[]`

## Why

- pasting listing urls was good starting point, but proven fragile and error-prone
- required criteria forced every scrape to be narrowed even when the question was
  "what is out there at all"; absence-as-unrestricted keeps one canonical config
  shape for both targeted and board-wide runs
