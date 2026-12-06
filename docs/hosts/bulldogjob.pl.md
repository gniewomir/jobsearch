# bulldogjob.pl — scraping reconnaissance

Investigation date: 2026-12-04 (all probes live via plain `curl`, no cookies, no JS). Same-day follow-up (2026-12-04 evening) investigated renewal dates, technology stack, and a GraphQL listing-level date path — see "Listing via the GraphQL API", "Renewal date", and "Technology stack" below.

## How listings/jobs are rendered

- Site is a **Next.js (SSR)** app behind **Cloudflare** (`server: cloudflare`, `cf-cache-status: DYNAMIC`, `cf-ray` headers).
- Listing URLs like `https://bulldogjob.pl/companies/jobs/s/city,Remote/skills,JavaScript/order,published,desc` return **HTTP 200, `content-type: text/html; charset=utf-8`, ~200–315 KB** of fully server-rendered HTML.
- All listing data is embedded in the standard Next.js hydration blob:

  ```html
  <script id="__NEXT_DATA__" type="application/json">{...}</script>
  ```

  So the site is **not a client-side SPA** for the data we need — no JS execution required. (There is also an Apollo cache in `props.pageProps.__APOLLO_STATE__`, and a public GraphQL endpoint at `https://bulldogjob.pl/graphql` that responds 200 to unauthenticated POSTs. Introspection is disabled (`Field '__schema' doesn't exist on type 'Query'`), **but queries with known field names work fine and return `publishedAt`/`endsAt` per listing node — see "Listing via the GraphQL API" below; that path is now the cheapest source of dates.**)
- `__NEXT_DATA__` → `props.pageProps` on a listing page contains:
  - `jobs` — array of job summary objects (see below)
  - `totalCount` — total matching jobs (int)
  - `slugState` — `{page, perPage: 50, filters, order}` (echoes the current URL state)
  - `jobsLocations`, `metaData` (SEO)
- Job summary object fields (verified example):
  ```json
  {
    "__typename": "Job",
    "id": "270569-labvantage-expert-luxoft-dxc",
    "position": "LabVantage Expert",
    "company": {"__typename": "Company", "name": "Luxoft DXC", "logo": {...}},
    "city": "",
    "remote": true,
    "experienceLevel": "medium",
    "employmentType": "full_time",
    "technologyTags": ["JavaScript", "Java", "SQL", "Groovy"],
    "denominatedSalaryLong": {"money": null, "currency": null, "hidden": false},
    "contractB2b": false, "contractEmployment": true,
    "redirectTo": null,
    "locale": "en"
  }
  ```
- Absolute offer links also appear directly in the SSR HTML as `<a href="https://bulldogjob.pl/companies/jobs/<id>">`, so plain HTML parsing works too — but JSON via `__NEXT_DATA__` is cleaner.

**Important Cloudflare quirk:** the bare paths `https://bulldogjob.pl/` and `https://bulldogjob.pl/companies/jobs` (without the `/s/...` search segments) return **HTTP 403 with `cf-mitigated: challenge`** ("Just a moment..." interstitial) to plain curl, while all `/companies/jobs/s/...` search URLs and all `/companies/jobs/<id>` offer pages return 200 with real content. Always use the `/s/...` search form.

## Pagination (advancing + end detection)

- Server-side pagination, `perPage = 50` (from `slugState`).
- **Advance by appending a `page,N` segment** to the search URL, before/after other segments:
  ```
  https://bulldogjob.pl/companies/jobs/s/city,Remote/order,published,desc/page,2
  ```
  Verified: page 2 returns 50 different jobs (first id `269744-...`, adjacent to page 1's last id `269745-...`). A duplicate `order,published,desc` after `page,2` also works (order segments may repeat).
- `?page=2` query string is **ignored** (stays page 1).
- **End detection** (verified with `city,Remote`, totalCount = 269):
  - Page 6 (last): HTTP 200, `jobs` has 19 items (< `perPage` 50).
  - Page 7 (one past end): **HTTP 200, `jobs: []`** — clean empty set, no error. This is the reliable end signal.
  - Page 999 (far past end): **HTTP 500** — so don't blindly probe high pages; loop pages while `len(jobs) > 0`, and stop early when `len(jobs) < 50`.
  - `totalCount` is also present on every page if you prefer computing `ceil(totalCount/50)` up front.

## Filtering

Filters are URL **path segments** under `/companies/jobs/s/`, each shaped `filterName,value(s)`. Verified working:

| Segment | Example | Notes |
|---|---|---|
| `city,Remote` | `s/city,Remote/...` | `totalCount: 269`. URL-encoded values work: `city,Krak%C3%B3w` (Kraków) |
| `skills,JavaScript` | `s/skills,JavaScript/...` | combines with city: Remote+JavaScript → 26 results |
| `skills,Python` | `s/city,Krak%C3%B3w/skills,Python/...` | Kraków+Python → 147 results |
| `experienceLevel,senior` | `s/city,Remote/experienceLevel,senior/...` | Remote+senior → 142 results |
| `order,published,desc` | suffix on any search | sort order; `slugState.order` echoes `{field: "PUBLISHED", direction: "DESC"}` |
| `page,N` | `s/.../page,2` | pagination, see above |

- Applied filters are echoed in `slugState.filters` (e.g. `{"city": [{"value": "Remote", "label": "Remote"}], "experienceLevel": ["senior"]}`) — useful to verify the server understood your filter.
- The base example URLs from the search UI already use this form; replicate any other UI filter by copying its segment shape.

## Listing via the GraphQL API (dates at listing level)

**The same `searchJobs` query the SSR pages run is callable directly** — `POST https://bulldogjob.pl/graphql` (no auth, plain curl), and unlike the SSR `jobs[]` summary objects, you can select **`publishedAt` and `endsAt` on every listing node**, eliminating the per-offer fetch for dates:

```graphql
query($l: LocaleEnum!) {
  searchJobs(country: "PL", filters: {city: ["Remote"]}, language: $l,
             order: {direction: DESC, field: PUBLISHED}, page: 1, perPage: 50) {
    totalCount
    nodes { id position locale publishedAt endsAt technologyTags
            mainTechnology roles state }
  }
}
```

with JSON body `{"query": "...", "variables": {"l": "pl"}}`. Verified details:

- **`language` must be passed as a variable** typed `LocaleEnum!` — string literals (`"pl"`) and even enum-looking literals (`PL`) are rejected with `argumentLiteralsIncompatible`. The value `"pl"` inside `variables` works. The `language` argument only affects localized labels, **not** which listings are returned (the node set includes both `pl` and `en` listings regardless).
- **Filter keys mirror the URL segments** and take arrays: `filters: {city: ["Remote"]}` → totalCount 269 (same as SSR), `filters: {skills: ["JavaScript"]}` → 46, `filters: {experienceLevel: ["senior"]}` → 276, `filters: {city: ["Remote", "Kraków"]}` → 366 (values are real strings; the literal `city:["Remote","Krak\u00f3w"]` JSON-escapes fine). A `company` filter key exists too (totalCount 0 for `"TeamQuest"` — probably wants a slug or `companyIds`; unverified, not needed).
- **`perPage` is silently capped at 50** (requested 300, got 50). **Pagination end signal: past-end page returns `nodes: []`** (city,Remote page 6 → 19 nodes, page 7 → 0) — same clean-empty-set semantics as the SSR listing.
- **Node fields verified working at listing level**: `id`, `position`, `publishedAt`, `endsAt` (identical to the offer-page values, same second, on 5/5 sampled offers), `technologyTags` (identical to offer page, 5/5), `mainTechnology`, `roles`, `state`, `locale`, `company { name }` (all returned real values, e.g. `"Luxoft DXC"`), and — added 2026-12-05 — `details`/`requirements` (full description HTML, see "Job offer description (`description`)").
- **No renewal-ish field exists on the `Job` type** — schema-level error probes on `lastPublishedAt`, `renewedAt`, `updatedAt`, `refreshedAt`, `createdAt`, `postedAt`, `date`, `firstPublishedAt`, `refreshAt`, `renewed`, `modifiedAt` all return `Field 'X' doesn't exist on type 'Job'` (while `state`, `mainTechnology`, `technologyTags`, `roles` return values, so the probes are meaningful).
- `order: {direction: ASC, field: PUBLISHED}` also works and gives the **oldest offers first** — handy for whole-board date-distribution inspection.
- ~30 GraphQL POSTs over a few minutes produced no blocks/challenges (same as SSR requests).
- **Unfiltered-board caveat (2026-12-06)**: for the *unfiltered* whole-board query the two surfaces disagree — GraphQL `filters: {}` reports `totalCount: 1144` while the SSR page `/companies/jobs/s/order,published,desc` reports `totalCount: 567` (stable, same-minute probes; SSR page 1 also shows a different locale mix — 30 en + 20 pl — than GraphQL's PUBLISHED-DESC page 1, i.e. different node sets/orders, cause unverified). Filtered queries agreed exactly in the 2026-12-04 recon (`city,Remote` → 269 both). The pipeline only issues filtered queries, so this does not affect it — but whole-board counts from the two surfaces are not interchangeable.

This makes the GraphQL endpoint the **recommended listing source**: one request per 50 offers yields id, position, company name, dates and tags — with the SSR listing + per-offer pages remaining a valid fallback. **Descriptions, too, are selectable at listing level (verified 2026-12-05, see "Job offer description (`description`)") — so NO per-offer fetch is needed for any known `JobOffer` field except that `renewed_at` does not exist for this host (see next sections).**


## English locale — no server-side filter; per-listing `locale` is the lever

Live-verified 2026-12-06:

- `JobFilters` has **no language/locale key**: `filters: {language: ["en"]}` and `filters: {locale: ["en"]}` both fail schema validation with `argumentNotAccepted` (GraphQL names the offending argument). There is no way to filter the stream to EN listings server-side.
- The `language: $l` variable (`LocaleEnum`) does not affect the data: identical `searchJobs` queries with `l: "pl"` and `l: "en"` returned **byte-identical** nodes (id, locale, dates, tags, roles, state, details, requirements, offer, benefits). It only localizes label-ish fields the site requests (per the 2026-12-04 recon) — keep it as a variable; its value is cosmetic for scraping.
- No EN site: `https://bulldogjob.pl/en/companies/jobs/s/...` → **404** (no `/en` route namespace).

**English lever (client-side) — measured 2026-12-06 and found marginal**: every listing node carries `locale: "pl" | "en"`, and the same physical job *can* exist as two listings with translated `details`/`requirements` (see the pl/en sanity-check section). But across the whole live board (1,144 GraphQL offers) only 78 nodes are `pl`-locale, only ~7 have an `en` twin under a (company slug, sorted technologyTags, mainTechnology, |ΔpublishedAt| ≤ 48h) pairing heuristic, and 71 pl listings have **no English version at all** — several are English-titled international employers (Kraken, CISCO, Visa, P&G, Redpanda) with Polish descriptions. Consequently a `locale == "en"`-only scrape *drops* those 71 offers (wrong semantics for "prefer English if it exists"), and pair-and-prefer-en fixes at most ~7 near-duplicate pairs via fuzzy matching. `language: "en"` in the query does NOT filter for you. Recommendation: scrape both locales and accept pl/en twins as distinct offers — the pipeline's documented decision (`pipeline/jobboards/bulldogjob_pl.py` docstring).

## Extracting required data from a listing (position name, company name, offer URL)

From each element of `props.pageProps.jobs` in the listing page's `__NEXT_DATA__`:

- **Position name**: `position` (e.g. `"LabVantage Expert"`)
- **Company name**: `company.name` (e.g. `"Luxoft DXC"`)
- **Offer URL**: constructed from `id`:
  ```
  https://bulldogjob.pl/companies/jobs/<id>
  ```
  e.g. `id = "270569-labvantage-expert-luxoft-dxc"` → `https://bulldogjob.pl/companies/jobs/270569-labvantage-expert-luxoft-dxc` (verified 200). The same absolute hrefs are also present as `<a href>` in the SSR HTML. `metaData.canonicalUrl` on the offer page confirms this is the canonical form.
- `redirectTo` is `null` on all sampled offers; treat a non-null `redirectTo` as an external-redirect flag if encountered.

## Extracting job offer content

Fetch the offer URL with plain curl (verified HTTP 200, ~109 KB, SSR). Parse the offer page's `__NEXT_DATA__` → `props.pageProps.data.job`:

- `position` — position name (e.g. `"LabVantage Expert"`)
- `company.name` — company name; `company.id`, `company.address`, `company.activeOffersCount` also available
- `metaData.canonicalUrl` — canonical absolute offer URL
- **Full description (HTML strings)**:
  - `details` — main job description HTML (`<p>Our client is running a connected-laboratory digitalization program...`)
  - `requirements` — requirements HTML (`<strong>MUST</strong> <p>Extensive, proven hands-on experience...`)
  - plus `roles`, `benefits` (empty list here), `workFrom`, `workModes`, `recruitmentProcess`
- Metadata: `publishedAt` (e.g. `2026-12-04T09:05:08+01:00`), `endsAt`, `experienceLevel`, `employmentType`, `technologyTags`, `remote`, `contractB2b`/`contractEmployment`, `denominatedSalaryLong`, `locale`
- The same description text is also rendered into the visible SSR HTML (verified `"connected-laboratory"` appears in raw HTML), so HTML scraping is a fallback, but the JSON blob is the cheapest structured source.
- **Note (2026-12-05):** the same `details`/`requirements` HTML is available at LISTING level via the GraphQL `searchJobs` query — see the next section; the offer page is no longer needed for descriptions when GraphQL is the listing source.

## Job offer description (`description`)

**Source: `details` + `requirements` — HTML strings, and the 2026-12-05 headline discovery: both are selectable per listing node on the GraphQL `searchJobs` query, byte-identical to the offer-page values, so descriptions need NO per-offer fetch.** Live-verified 2026-12-05 with plain curl (~15 requests, no blocks):

- **GraphQL schema probes on `searchJobs.nodes`**: adding `details` and `requirements` to the node selection works and returns the full offer-page HTML. Cheap unknown-field probes rejected only `description`, `body`, `summary`, `about` (`Field 'X' doesn't exist on type 'Job'`) — the obvious name doesn't exist, `details`/`requirements` are the real ones. **Exact string equality** with `props.pageProps.data.job` verified on `271193-vision-systems-architect-luxoft-dxc` (`details` 1541 chars, `requirements` 1364 chars, both `==`), and `270546-consultant-sap-hcm…` details == its fresh repost `271136-…` details (another datapoint for the repost-creates-new-id inference).
- **Other description-ish fields on the `Job` type, all also selectable at listing level**: `responsibilities` (exists in the GraphQL schema but null on 100/100 sampled nodes, and **absent from the SSR offer-page `job` object** — the SSR query just doesn't select it), `recruitmentProcess` (null on 100/100 sampled nodes), `benefits { name }` (list of `Benefit`; empty on 40/50 sampled page-2 nodes, e.g. `["medical", "conferences", "training", "books", "bike"]` when filled). On the offer page additionally: `environment`, `tools`, `howWeCode`, `howWeTest`, `howWeManage` (structured work-condition checklists, all-null on every inspected offer), `offer` (nullable HTML — **null on the 2026-12-04/05 samples, but populated on some offers, see the DTO mapping below**), `consents` (GDPR legal boilerplate), `minExperienceInYears`, `locations`.
- **Classification for the `description` DTO value**: only `details` (main description prose) + `requirements` (MUST / NICE TO HAVE lists). NOT description: `benefits` (tag list), `workFrom`/`workModes` (structured location/remote metadata, e.g. `["Poland"]` / `["full-remote", "hybrid", "on-site"]`), `roles` (category labels like `"erp"`), `recruitmentProcess`/`responsibilities` (never populated in 100 sampled nodes anyway), `consents` (legal text).
- **Recommended composition** (both fields are self-contained HTML fragments; join, don't merge):
  ```python
  d = node["details"] or ""
  r = node["requirements"] or ""
  description = d + ("\n<h2>Requirements</h2>\n" + r if r else "")
  ```
  Order `details` first, `requirements` second (mirrors the offer page's DOM order). `requirements` carries its own `<strong>MUST</strong>` / `<strong>NICE TO HAVE</strong>` headings inside the HTML — no client-side labeling needed.
- **Edge cases (100 listing nodes sampled 2026-12-05)**: `details` non-empty on 100/100 (542–4879 chars); `requirements` is `null` on ~1/3 of offers (18/50 on page 1 — TeamQuest-style listings put everything into `details`, e.g. `requirements: null` with `details` 4709 chars) — **always null-check before joining**. Empty `details` was never observed but treat it symmetrically.
- **Language**: content language follows the listing's `locale` — `en` listings have English HTML, `pl` listings Polish (TeamQuest pair: en `details` 2090 chars vs pl `details` 2144 chars, translations of each other). The default mixed stream therefore yields a mixed-language `description` set unless you filter by `locale` (see the pl/en dedup section).
- **Sizes**: typically 1–8 KB of HTML per offer (`details` + `requirements` combined); a 50-node GraphQL response with descriptions included stays in the few-hundred-KB range. Fields are HTML, not plain text — strip tags downstream if plain text is required.
- **Cost: 0 extra HTTP requests** — add `details requirements` to the `searchJobs` node selection in the recommended recipe below. Only the SSR-listing fallback path still needs 1 offer-page fetch per offer (`props.pageProps.data.job.details`/`requirements`, see "Extracting job offer content").
- **DTO mapping (implemented 2026-12-06, revised same day)**: `JobOffer.description` mirrors the offer page's accordion sections with the site's own localized, fixed section headings — verified live on EN offer `270379` (panels "What you will do" / "What we offer" / "What we expect") and PL offer `270380` ("Co będziesz robić" / "Co oferujemy" / "Czego oczekujemy"):
  - `<h2>What you will do</h2>` + `details`
  - `<h2>What we offer</h2>` + **`offer`** + `benefits { name }` as a `<ul>` (when either is non-empty)
  - `<h2>What we expect</h2>` + `requirements`

  **`offer` (2026-12-06 discovery, corrects the earlier "(null)" note)**: a third HTML field, selectable at listing level just like `details`/`requirements` — nullable per offer (null on TeamQuest/Luxoft-style nodes, 750 chars on `271572-…-evoplay-games`, the "What We Offer" section on `270379-vecten`). It feeds the page's "What we offer" accordion panel; the page's own JSON-LD `description` composes `<h2>What you will do</h2>` + details + `<h2>What we offer</h2>` + offer + requirements (the JSON-LD omits the third `<h2>` marker, but the page accordion shows it — the DTO keeps all three). Empty sections are skipped, like the site skips empty panels. `renewed_at`-style optional sections (`recruitmentProcess`, `responsibilities`) intentionally excluded — never populated in samples.

## Assessing publication date

- **The SSR listing payload has NO date field.** Re-verified 2026-12-04 with a full recursive key dump of a listing `jobs[]` element and of every `Job`-typed object in the same blob's `__APOLLO_STATE__` cache — the two key sets are identical (`__typename, city, company, contractB2b, contractEmployment, contractOther, denominatedSalaryLong, employmentType, environment, experienceLevel, hiddenBrackets, highlight, id, locale, matchingUserBrackets, position, redirectTo, remote, showSalary, technologyTags`) and contain no `publishedAt`, `createdAt`, `date`, `postedAt`, `lastPublishedAt`, `updatedAt` or any timestamp. A case-insensitive scan of ALL Apollo cache entries for `*at*`/`*date*`/`*publish*`/`*renew*`/`*refresh*`/`*upd*` keys produced only false-positive substring hits (`denominatedSalaryLong`, `jobsLocations` keys). The `order,published,desc` sort signal is server-side only; it is not exposed as a value. **However, the GraphQL `searchJobs` query (see previous section) does return `publishedAt` per listing node — dates do NOT require a per-offer fetch.**
- **The date is also on the offer page.** In the offer page's `__NEXT_DATA__` → `props.pageProps.data.job`:
  - **`publishedAt`** — **absolute ISO 8601 timestamp with second precision and timezone offset**. Verified examples:
    - `"2026-12-04T09:05:08+01:00"` (LabVantage Expert, Luxoft DXC)
    - `"2026-11-10T09:40:28+01:00"` (Sr Staff JavaScript Developer, Oscilar)
    - `"2025-10-16T17:53:00+02:00"` (Data Engineer, Accenture Polska — oldest live offer on the board)
  - Also present: `endsAt` (offer validity end), `state` (`"published"` on all 573 live offers).
- **JSON-LD fallback (also on the offer page)**: `props.pageProps.metaData.jsonLd` is a schema.org `JobPosting` containing **`"datePosted": "2026-12-04"`** (day-level, no time) and `"validThrough": "2027-01-03"`. `datePosted` matched the date part of `publishedAt` on all 6 verified offers. The same JSON-LD is embedded in the raw HTML and is a robust fallback if the payload shape changes.
- **Absolute, not relative**: both `publishedAt` and `datePosted` are absolute values — no relative-date conversion needed.
- **Non-viable fallbacks**: `https://bulldogjob.pl/sitemap.xml` returns **HTTP 403 Cloudflare challenge** ("Just a moment...", `cf-mitigated: challenge`) to plain curl — no `lastmod` available. No `<time>` elements exist in listing or offer SSR HTML.
- **Semantics of `publishedAt`: first publication of this listing; in-place renewals do NOT reset it.** Whole-board evidence (all 573 live offers enumerated via GraphQL, `order PUBLISHED ASC`):
  - **12 "evergreen" offers** (Accenture Polska et al.) have `publishedAt` as old as 2025-10-16 (14 months) — yet all their `endsAt` values cluster tightly in the near future (2026-12-13 … 2026-12-28). Fixed-duration packages cannot produce that: the ends of old offers track "now", so `endsAt` keeps being **extended** (rolling renewal) while `publishedAt` stays at the original posting date.
  - **The standard stock** (~561 offers, all published 2026-11-04 … 2026-12-04) has `endsAt` exactly `publishedAt + 30d` or `+ 60d` (25/25 + 25/25 split in the sampled 50; two package lengths, visible as `2026-12-04T…:xx+01:00` → `2027-01-03T23:59:59+01:00` and → `2027-02-02T23:59:59+01:00`).
  - **Reposting after expiry appears to create a NEW listing** (new numeric id, new `publishedAt`): the board's 573 live offers span ~14 months, but ~96% were published in the last month and nightly clusters at ~00:25–00:27:xx (dozens of offers per minute, two consecutive nights observed) look like an automated republish/import batch. Same-day pair observed: TeamQuest "Konsultant SAP HCM (PY)" pl-listing `269893-…` (2026-12-03) and "Consultant SAP HCM" en-listing `270546-…` (2026-12-04) are the same job in two languages with separate ids. The republish-reset inference is **not directly verifiable in a single session** (would need cross-run observation); treat the newest `publishedAt` of an id as its publication date regardless.
- **Practical recipe**: dates come free from the GraphQL `searchJobs` listing (preferred). With the SSR-listing fallback, dates require one offer-page fetch per offer — the offer page fetch is needed anyway for description content, so `publishedAt` costs nothing extra there either. If you need a recency signal *before* fetching, the `order,published,desc` listing order (page 1 = newest first) is a coarse proxy — combined with `publishedAt` you can early-stop paginating when offers become older than your freshness threshold. Note the stream IS ordered by `publishedAt` desc (the sort key is the first-publication date, which renewals don't reset), so the newest-first contract holds without client-side re-sorting.

## Renewal date (`renewed_at`)

**Not obtainable for this host — set `renewed_at = None`.** Live-verified 2026-12-04:

- **Offer page**: full recursive key dump of `props.pageProps.data.job` (~70 fields) contains exactly two date-ish fields — `publishedAt` and `endsAt` — plus `state: "published"`. No `lastPublishedAt`, `renewedAt`, `updatedAt`, `refreshedAt`, `createdAt` or similar. `props.pageProps` top level is only `__APOLLO_STATE__, _sentryBaggage, _sentryTraceData, country, data, defaultLocale, metaData` (`data` has just `job`).
- **GraphQL schema**: 11 candidate field names probed directly on the `Job` type (`lastPublishedAt`, `renewedAt`, `updatedAt`, `refreshedAt`, `createdAt`, `postedAt`, `date`, `firstPublishedAt`, `refreshAt`, `renewed`, `modifiedAt`) — all answered `Field 'X' doesn't exist on type 'Job'`, so they are absent from the schema itself, not merely unselected by the SSR queries.
- **Listing side**: no date fields at all (see above).
- **The renewal mechanic itself is observable but its timestamp is not**: evergreen offers demonstrably get their `endsAt` extended (see publication-date section), but neither the extension moment nor any refresh marker is exposed. Expired-and-reposted offers surface as brand-new listings (new id, fresh `publishedAt`), so the old listing's renewal history is unreachable. Only cross-run observation (an offer id disappearing and an identical company/position reappearing with a new id) could bracket a repost — and that yields a new offer identity anyway, not a `renewed_at` for the same one.

## Technology stack (`technology_stack`)

**Source: `technologyTags` — a flat `list[str]`, identical at listing level and offer level. No offer-page fetch needed.**

- **Listing**: `props.pageProps.jobs[].technologyTags` (SSR blob) or `searchJobs.nodes[].technologyTags` (GraphQL). Examples: `["JavaScript", "Java", "SQL", "Groovy"]` (LabVantage Expert), `["React", "FastAPI", "AWS"]` (Sr Full-stack Engineer), `["SAP HCM", "PY", "ABAP"]` (TeamQuest).
- **Offer page**: `props.pageProps.data.job.technologyTags` — **verified identical to the listing array on 5/5 sampled offers** (plus the TeamQuest pl/en pair, also identical between the two locale listings). So the offer page adds nothing for this field.
- **Coverage**: 47/50 sampled Remote listing nodes have non-empty tags; empty arrays occur (3/50) — `technology_stack` may legitimately be `[]`.
- **Semantics: employer-curated tag list, NO required/optional distinction.** The tags are the board's filter taxonomy chosen by the employer. On 3/3 checked offers every tag also appeared in the free-text `requirements`/`details` HTML — but the free text also mentions additional technologies that are not tagged, so `technologyTags` is a **curated subset, not necessarily the complete stack**. The must-have / nice-to-have distinction exists only in the free-text HTML (`requirements` field, e.g. `<strong>MUST</strong> <p>Extensive, proven hands-on experience…`), which has no structured form anywhere.
- **Related offer-page-only fields** (both also available via the GraphQL listing, verified): `mainTechnology` — a single string (e.g. `"SAP"`, `"Python"`), **null on 23/50 sampled offers**, and `roles` — role-category labels (e.g. `["ai"]`, `["erp"]`, `["fullstack"]`, `["embedded"]`, `["support"]`), not technology names. Optional: append `mainTechnology` to the stack when non-null and not already covered; `roles` is not tech data.

## Sanity check: pl/en duplicate listings (dedup caveat for `jobboard_id`)

The board hosts **the same job as two listings — one `locale: "pl"`, one `locale: "en"` — with different ids and slightly staggered `publishedAt`**. Verified pair: `269893-konsultant-sap-hcm-py-poznan-teamquest` (pl, 2026-12-03T08:20:38+01:00) vs `270546-consultant-sap-hcm-poznan-teamquest` (en, 2026-12-04T08:21:22+01:00) — same company (TeamQuest), same `technologyTags`, same `mainTechnology`, descriptions are translations of each other. The default listing **mixes both locales in one stream** (page 1 of `city,Remote`: 40 `en` + 10 `pl`), and the GraphQL `language` argument does not filter them out. Consumers should dedup (e.g. on normalized company+position or canonical URL) or pick one locale deliberately, otherwise the same physical offer enters the dataset twice with different `jobboard_id`s.

**Measured rarity (2026-12-06, whole-board GraphQL scan)**: dual-locale pairs are uncommon — 1,144 live offers split 1,066 `en` / 78 `pl`, and only ~7 pl nodes had an `en` twin under a (company slug, sorted `technologyTags`, `mainTechnology`, |Δ`publishedAt`| ≤ 48h) heuristic; the other 71 pl listings have no English variant (some are English-titled jobs at international employers — Kraken, CISCO, Visa, P&G, Redpanda — with Polish descriptions). The dedup caveat is real but marginal; the pipeline deliberately keeps both variants.

## Minimal effort approach (recommended recipe with example curl commands)

**Preferred for `JobOffer` fields (dates + tags + description at listing level)** — POST the GraphQL `searchJobs` query (see "Listing via the GraphQL API" for the query text), one request per 50 offers, stop on empty `nodes`:

   ```bash
   curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" \
     -H "Content-Type: application/json" \
     -d '{"query":"query($l: LocaleEnum!) { searchJobs(country:\"PL\", filters:{city:[\"Remote\"]}, language:$l, order:{direction:DESC, field:PUBLISHED}, page:1, perPage:50) { totalCount nodes { id position locale publishedAt endsAt technologyTags mainTechnology roles state details requirements company { name } } } }","variables":{"l":"pl"}}'
   ```

   Fields per node: `id` → jobboard_id + URL, `position`, `company.name`, `publishedAt` (parse with the usual ISO handler), `technologyTags` → technology_stack, `details`+`requirements` → description (join recipe in "Job offer description (`description`)"); `renewed_at` = None (no field exists). No per-offer fetches needed for any `JobOffer` field. Dedup caveat: pl/en duplicates share one stream (see sanity-check section).

**SSR fallback** (no longer required for any known field — descriptions included — kept as a fallback if the GraphQL endpoint changes):

1. **List**: fetch search pages with plain curl, parse the `__NEXT_DATA__` JSON with one regex, loop pages until `jobs` is empty:

   ```bash
   UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

   page=1
   while : ; do
     curl -sS -A "$UA" \
       "https://bulldogjob.pl/companies/jobs/s/city,Remote/order,published,desc/page,${page}" \
       -o "listing_${page}.html"
     # extract <script id="__NEXT_DATA__" type="application/json">(.*?)</script>,
     # read props.pageProps.jobs; break when jobs == [] (or len < 50)
     page=$((page+1))
   done
   ```

2. **Per offer** (fields: `position`, `company.name`, `publishedAt`, `endsAt`, `technologyTags`, `mainTechnology`, `roles`, `details`, `requirements`):

   ```bash
   curl -sS -A "$UA" \
     "https://bulldogjob.pl/companies/jobs/270569-labvantage-expert-luxoft-dxc" \
     -o offer.html
   # extract __NEXT_DATA__ → props.pageProps.data.job
   ```

3. Regex for the data blob (works for both listing and offer pages):

   ```python
   m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
   data = json.loads(m.group(1))
   ```

## Anti-bot / effort notes

- **Plain curl succeeds (HTTP 200 + real content) on all search/listing (`/companies/jobs/s/...`) and offer (`/companies/jobs/<id>`) URLs.** No cookies, tokens, or JS needed. Sent only a realistic browser `User-Agent` (default curl UA untested; just keep the browser UA header).
- **Cloudflare is present** (`server: cloudflare`) and issues a JS challenge (`cf-mitigated: challenge`, 403 "Just a moment...") on `https://bulldogjob.pl/` and `https://bulldogjob.pl/companies/jobs` (bare, non-search paths) — avoid those URLs.
- No rate-limit headers observed; ~15 requests over a few minutes from one IP produced no blocks or challenges. Behavior under heavy load **unverified** — keep a modest delay between requests and expect Cloudflare could escalate.
- No login required for listings or offer pages; salary is often hidden (`denominatedSalaryLong.hidden`), irrelevant for content extraction.
- A public GraphQL endpoint exists (`POST https://bulldogjob.pl/graphql`, 200, no auth); introspection is disabled, but **field-name-driven queries work and are now the recommended listing source** (dates + tags + description HTML per node, see "Listing via the GraphQL API" and "Job offer description (`description`)").
- Recommended flags: no headless browser, no stealth, no proxy needed for the documented URL shapes.

## Query construction & value enumeration (2026-12-06)

Live-probed 2026-12-06 (all via plain `curl` with a browser UA; ~135 small requests over ~10 min, no blocks/challenges). Purpose: determine **how the board can be queried** (filter dimensions) and **whether the valid value vocabularies can be enumerated programmatically** — to evaluate design (A) parse arbitrary user URLs vs (B) generate queries from canonical dimensions (technologies, cities, work modes, seniority). Board baseline at probe time: **569 live offers** (GraphQL `filters:{}` → 569 = SSR `/companies/jobs/s/order,published,desc` → 569 — the GraphQL-1144-vs-SSR-567 discrepancy noted earlier on 2026-12-06 **did not reproduce**; the two surfaces agree today).

### The `JobFilters` input — full key list (via GraphQL error oracles)

Introspection stays disabled, but the endpoint leaks the schema through two **reliable oracles**:

1. **Unknown key** → `argumentNotAccepted` error which often includes a Levenshtein **"Did you mean"** hint (probing `roles` revealed `role`, `salaryFrom`/`salaryTo` revealed `salaryBrackets`, `contractB2b` revealed `contractType`, `salary` revealed `withSalary`, `ids` revealed `id`).
2. **Known key + wrong-typed value** (e.g. `city:0`) → error naming the **expected type** (`Expected type '[String!]'`).

```bash
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" -H "Content-Type: application/json" \
  -d '{"query":"query($l: LocaleEnum!) { searchJobs(country:\"PL\", filters:{workModes:[\"full-remote\"]}, language:$l, order:{direction:DESC, field:PUBLISHED}, page:1, perPage:5) { totalCount } }","variables":{"l":"pl"}}'
# → {"errors":[{...,"message":"InputObject 'JobFilters' doesn't accept argument 'workModes'","extensions":{"code":"argumentNotAccepted","name":"JobFilters","argumentName":"workModes"}}}]}
```

Verified valid `JobFilters` keys and declared types (2026-12-06):

| Key | Type | Notes |
|---|---|---|
| `city` | `[String!]` | location filter; values are location strings incl. the literal `"Remote"` |
| `skills` | `[String!]` | technology filter; **case-insensitive** matching |
| `experienceLevel` | `[String!]` | seniority; vocabulary {junior, medium, senior, lead, intern} |
| `employmentType` | `[String!]` | {full_time, part_time, contractor, freelance} |
| `role` | `[String!]` | role-category labels (same values as node `roles`) |
| `salaryBrackets` | `SALARY_BRACKETS` (enum) | enum values NOT leakable (errors never list them); a bad URL value → HTTP 500 |
| `contractType` | `String` (scalar, not list) | `"b2b"`/`"b2b_only"` → 0 results (real values unknown, likely unused by the board) |
| `withSalary` | `Boolean` | visible-salary-only filter → 156 results |
| `remote` | `Boolean` | **accepted by the schema but SILENTLY IGNORED** — see work-mode section |
| `company`, `companyIds`, `id` | ID-ish (accept both `0` and `"x"` literals) | id/company-based, returned 0 for probed values |

NOT filterable (all `argumentNotAccepted`): `workModes`, `workMode`, `workFrom`, `workLocation`, `technologyTags`, `mainTechnology`, `categories`, `language`, `locale`, `salaryFrom/To`, `contractB2b/...`, `relocation`, `education`, `benefit`, `search`/`keyword`. No free-text search key exists at all.

### Q1 — query surface per canonical dimension

- **Technologies → `skills`** filter (URL segment `skills,X` / GraphQL `skills:["X"]`). Matching is **case-insensitive** (`skills:["javascript"]` → 46 = `skills:["JavaScript"]` → 46). **The filter's vocabulary is a hidden backend taxonomy LARGER than the displayed `technologyTags`**: `skills:["JavaScript"]` → 46 offers, but only 21 offers are *tagged* JavaScript; `skills:["React"]` → 38 vs 31 tagged. So `technologyTags` is a good but not exhaustive proxy for the filter vocabulary.
- **Cities → `city`** filter (URL `city,X` / GraphQL `city:["X"]`). The **literal `"Remote"` is a city value** → 273 results; this IS the remote query flavor. Value matching is normalization-tolerant: `"Gdansk"` = `"Gdańsk"` (304), `"Poland"` = `"Polska"` (546). Multi-value = **union** (`["Warszawa","Gdańsk"]` → 429 > 420).
- **Work mode → NOT FILTERABLE beyond city=Remote.** `workModes` (`["full-remote","hybrid","on-site"]`) exists as per-node **data** (board-wide: full-remote 293 / on-site 264 / hybrid 185) but is rejected as a filter key on both surfaces. `remote: Boolean` is accepted by the schema but is a **no-op**: `remote:true` → 569, `remote:false` → 569, `city:["Kraków"], remote:false` → 369 = Kraków alone. URL segments `workMode,full-remote` and `remote,full-remote` are **silently dropped** (`slugState.filters: {}`, totalCount = baseline 569). The only server-side remote lever is `city:["Remote"]`.
- **Seniority → `experienceLevel`** (URL `experienceLevel,X` / GraphQL list). **Vocabulary: junior / medium / senior / lead / intern** — board-wide counts 33 / 196 / 273 / 64 / 3, summing to exactly 569 = a complete, disjoint partition of the board. Note: the middle level is `medium` (not "mid"), and `lead` and `intern` exist as separate levels. URL uses the same values (`experienceLevel,senior`).

### Q2 — value enumeration vectors (per dimension)

- **Cities: enumerable in ONE request.** Every SSR listing page carries `props.pageProps.jobsLocations` — a static, whole-board location vocabulary, identical on every page probed (independent of filters): `["Remote", "Warszawa", "Kraków", "Wrocław", "Katowice", "Łódź", "Gdańsk", "Poznań", "Białystok", "Gdynia", "Szczecin", "Polska", "Niemcy", "Wielka Brytania"]`. Caveat: it is the UI's curated list, **not the boundary of queryable values** — strings that appear in some job's location list also work (`city:["Lublin"]` → 273, `city:["Berlin"]` → 17). For a canonical config vocabulary, `jobsLocations` is the right source (14 values, PL-spelled, includes `Remote` and country flavors `Polska`/`Niemcy`/`Wielka Brytania`).
- **Technologies: enumerable only by scanning the board.** No served taxonomy exists: the SSR `__APOLLO_STATE__` contains only `Job` entries (no skill lists), `sitemap.xml` is still **HTTP 403 Cloudflare-challenged** (re-verified 2026-12-06), and the `skills` filter's real vocabulary is a hidden backend taxonomy. Cost of a full derivation: **569 offers ÷ 50 perPage = 12 GraphQL requests** (11 full + 1 partial), collecting `technologyTags` + `mainTechnology` per node → **477 unique tags** (long-tail, employer-curated: Python 122, SQL 85, TypeScript 58, … down to singletons). This yields a *practical* vocabulary (a subset of the hidden filter taxonomy — filters can match more, e.g. JavaScript 46 > 21 tagged). A cheaper partial vocabulary (one page = 50 offers' tags) is possible but misses the tail.
- **Seniority: enumerated for free.** The 5-value vocabulary is small, closed (sums to the whole board), and stable across SSR listing data and GraphQL. Hardcode or re-derive from any board page's `experienceLevel` values.
- **Work modes: only enumerable as node data** (`workModes` per node: full-remote/hybrid/on-site) — not as query values, because they are not a query dimension. Remote-as-city is enumerable via `jobsLocations` (`"Remote"` member).
- **Bonus dimensions**: `roles` vocabulary (23 values, from the same board scan): ai, backend, project_manager, devops, data, fullstack, analyst, erp, security, tech_lead, architect, administrator, automation_tester, support, embedded, tester, frontend, qa, mobile, designer, gamedev, scrum_master, big_data. `employmentType`: {full_time, part_time, contractor, freelance} (filter counts 519/3/28/19 match the board distribution exactly — same vocabulary confirmed).

### Q3 — invalid value / key behavior (per dimension)

- **GraphQL unknown KEY → loud schema error** (`argumentNotAccepted`, often with "Did you mean"). Trivially detectable.
- **GraphQL/SSR unknown VALUE, skills & experienceLevel & employmentType → `totalCount: 0`** (`skills:["CobolXYZ"]` → 0, `experienceLevel:["ceo"]` → 0; SSR `skills,CobolXYZ` and `experienceLevel,ceo` also → 0). Indistinguishable from valid-but-no-matches by count alone, but 0 is at least a visible signal. Skills values are case-normalized, so wrong case is NOT an invalid value (javascript works).
- **City: THE BIG TRAP — unknown values DO NOT return 0.** `city:["Atlantis"]`, `city:["Zzzqqq"]` AND `city:["Danzig"]` all → **totalCount 420**, which is byte-for-byte the **Warszawa result set** (verified `Atlantis+Python` → 176 = `Warszawa+Python` → 176; `Gdansk+Python` → 123 differs). Unknown city values **silently fall back to a Warszawa-equivalent default set** (mechanism unverified — likely server-side geo-resolution failure → default; behavior verified). 420 looks like a perfectly plausible mid-size city count — **a typo'd city is undetectable by count alone**.
- **SSR unknown SEGMENT NAME → silently dropped.** `workMode,full-remote`, `remote,full-remote` → HTTP 200, `slugState.filters: {}`, totalCount 569 (unfiltered board). A user URL with a misspelled or unsupported filter silently returns the whole board.
- **`slugState` is NOT a validation oracle**: it echoes *anything* verbatim — `city,Atlantis` is echoed as `{"city": [{"value": "Atlantis", "label": "Atlantis"}]}` with a fabricated label. It confirms parsing, never validity.
- **Invalid enum in URL → HTTP 500**: `/companies/jobs/s/salaryBrackets,10000_15000/...` → 500, `slugState: null`, `totalCount` absent. Detectable (non-200), but unlike unknown city values, it's the *only* URL-side failure that is loud.

### Q4 — URL grammar vs GraphQL filters (mismatch notes)

URL segments and GraphQL filter keys agree 1:1 for: `city`, `skills`, `experienceLevel`, `employmentType`, `role`, `withSalary` (all verified live on SSR: `employmentType,full_time` → 519, `role,ai` → 81, `withSalary,true` → 156 — note Boolean values appear as URL segment values), plus `salaryBrackets` (present, enum-gated). Mismatches:

- **GraphQL-only keys**: `remote`, `company`, `companyIds`, `id`, `contractType` — the URL layer drops segments with these names (`remote,full-remote` was dropped), so the URL grammar is an allowlist strictly smaller than `JobFilters`.
- **URL-only state**: `order,field,direction` and `page,N` (GraphQL has dedicated `order`/`page` arguments, not filters). `?page=N` query string is ignored (prior recon).
- **Multi-value encoding**: comma-separated within ONE segment — `city,Remote,Krak%C3%B3w` → `city:["Remote","Kraków"]`, union semantics.
- **REPEATED segments are LAST-WINS, silently**: `skills,JavaScript/skills,Python` → totalCount 228 = Python alone (union would be 253); `slugState.filters` echoes only the last occurrence. Never emit repeated filter segments.
- **City multi-value oddity (verified, mechanism unverified)**: `city:["Remote","Kraków"]` (either order) → 369 = Kraków alone, i.e. **the Remote set is a subset of every Polish-city set** (also Warszawa∪Remote → 420, Gdańsk∪Remote → 304) — remote jobs match any Polish city query. Foreign locations behave normally: `["Niemcy","Remote"]` → 277 ≠ 18 (true union). Practical upshot: filtering city+remote simultaneously is redundant in Poland; `city:["Remote"]` is the only way to get *remote-only* results.

### Verdict — design (A) arbitrary user URLs vs (B) canonical dimensions → generated queries

**Design (B) is the right fit for bulldogjob.pl.** All four canonical dimensions map cleanly to query construction: technologies → `skills`, cities → `city` (vocabulary = `jobsLocations`, one request), seniority → `experienceLevel` (5-value closed vocabulary), work mode → **remote only**, via the `city:["Remote"]` flavor (hybrid/on-site are unfilterable server-side; if ever needed they can only be post-filtered client-side on per-node `workModes` data, which changes result counts). Enumerating/validating every configured value is cheap: `jobsLocations` (1 request) + hardcoded seniority set + a 12-request board scan for tech tags (or case-insensitive skills acceptance with 0-result detection).

**Design (A) traps (all live-verified 2026-12-06)** — parsing whatever URL the UI produces is deceptively risky:

1. **Unknown city values silently fall back to the Warszawa set (420)** — a typo yields plausible-looking, wrong results with no error; `slugState` echoes the bogus value verbatim, so it cannot be caught by echo validation.
2. **Unknown filter segment names are silently dropped** — the misspelled dimension is ignored and the query returns the whole board (569).
3. **Repeated filter segments are last-wins** — `skills,A/skills,B` silently loses A.
4. **`totalCount: 0` for unknown skills/seniority values** is the only quiet signal, and it is indistinguishable from a valid value with no matches.
5. Invalid enum URL values → HTTP 500 (loud, fine), and GraphQL unknown keys → loud schema errors (fine) — the dangerous failures are the silent ones (traps 1–3).

If (A) is kept anyway, the parse step should: reject/drop unknown segment names *explicitly* (don't rely on the server), never emit repeated segments, decode comma-separated multi-values, and validate city values against the `jobsLocations` vocabulary + diacritic/EN-PL normalization (Gdansk/Gdańsk/Poland/Polska) — because the server will not report any of these mistakes.
