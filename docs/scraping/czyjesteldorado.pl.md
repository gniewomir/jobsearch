# czyjesteldorado.pl — scraping reconnaissance

Investigation date: **2026-12-04**. All evidence gathered via plain `curl` (no JS execution, no cookies, no tokens).

## How listings/jobs are rendered

`czyjesteldorado.pl` is a **Next.js (App Router) site behind Cloudflare** (`server: cloudflare`, `cf-ray` present, `x-powered-by: Next.js`). It is **not** a client-side SPA and has **no public JSON REST API** — instead it is SSR'd with the data embedded in the RSC "flight" payload:

- `curl 'https://czyjesteldorado.pl/search?…'` → `HTTP/2 200`, `content-type: text/html; charset=utf-8`, ~666 KB body.
- The HTML contains `<script>self.__next_f.push(...)</script>` chunks. Concatenating the string arguments of these pushes yields the RSC flight stream, which contains a **fully structured `"jobs":[…]` JSON array** (one job object per offer) — verified 25 jobs on page 1.
- No `__NEXT_DATA__`, no `window.__INITIAL_STATE__`, no `/api/*` endpoints found in the HTML/JS. The site aggregates offers from external boards (job objects carry `"source":"theprotocol.it"` etc.).

Job object (full, from the flight payload) — key fields:

```json
{
  "id": 495012,
  "uid": "1ChgKWsYDnCqFtH7ZJKQHj",
  "title": "Senior AEM Frontend Developer (f/m/x)",
  "url": "/redirect/1ChgKWsYDnCqFtH7ZJKQHj",
  "slug": "senior-aem-frontend-developer-f-m-x-sii-sp-z-o-o",
  "company": { "id": "...", "logo": "https://cdn.czyjesteldorado.pl/company-logo/sii_logo.jpeg", "name": "Sii", "originCountry": "PL", "sectors": [...], "size": "enterprise", "slug": "sii", "tags": [...], "type": "corporation" },
  "seniority": "senior",
  "workModes": ["hybrid"],
  "workloadTypes": ["full_time"],
  "contractTypes": ["employment_contract", "b2b"],
  "cities": ["Kraków", "Warszawa"],
  "roles": ["frontend_developer", "software_engineer"],
  "benefits": ["private_health_care", "profit_sharing"],
  "categories": ["frontend"],
  "keywords": ["Adobe Experience Manager", "JavaScript", "TypeScript", "HTML5", "CSS3", "Git"],
  "requiredLanguages": [{ "language": "en", "level": "unknown" }],
  "salary": [ { "contractType": "employment_contract", "period": "month", "currency": "PLN", "min": null, "max": null, "isEstimated": false, "isApproximate": false }, … ],
  "postedAt": 1796295097,
  "isExpired": false, "isRemote": false, "isNew": true,
  "badges": ["new"], "views": 1, "clicks": 1,
  "source": "theprotocol.it",
  "description": { "about": null, "summary": "…", "requirements": "…", "responsibilities": "…", "benefits": "…", "other": "…" },
  "duplicates": …, "similarity": …
}
```

**Crucial shortcut: the `description` sub-object (markdown text: `summary`, `requirements`, `responsibilities`, `benefits`, `about`, `other`) is already fully present in the LISTING payload** — a separate per-offer fetch is not needed for content extraction.

⚠️ **Enrichment-lag caveat (verified 2026-12-04):** offers ingested within the last ~hours (4/150 sampled listing jobs, all `source:"theprotocol.it"`) can briefly appear in the listing with **empty** `description.*` strings (and `marketSalary: null`), while their `/praca/<id>-<slug>` offer page already carries the full text — the listing backfills within minutes (re-fetch of the same page minutes later showed populated `description` + `marketSalary`). `keywords` are already present even when the description is still empty. If you parse descriptions, fall back to `keywords` (or the offer page) when `description.*` are all empty on a very fresh offer.

## Pagination (advancing + end detection)

- Advance with a plain URL param: `&page=2`, `&page=3`, … (1-based).
- Page size: **25 jobs** (verified: page1=25, page2=25, page3=2, page4=0 for the Kraków/JavaScript query — 52 jobs total).
- The flight payload ends with a state object containing `"queryString":"…"` and **`"nextPage":<int|null>`**.
  - More pages: `"nextPage":2`, `"nextPage":3`, …
  - Last page: fewer than 25 jobs **and** `"nextPage":null`.
  - Deliberately too-high page (`page=50`): `HTTP 200`, `jobs=[]`, `"nextPage":null` — no error page, safe to over-fetch.
- Empty filter result (e.g. `city[]=Atlantis&tag[]=Cobol`): `HTTP 200`, 0 jobs, `"nextPage":null`.

**End detection rule:** stop when `"nextPage"` is `null` or when 0 jobs are returned (both are equivalent and reliable).

## Filtering

Filters are plain URL query params (repeated as `name[]=value` for multi-select). Confirmed by probing the search page client JS (`/_next/static/chunks/app/search/page-cec6bc318e03bf7e.js`) and live tests:

| Param | Example | Notes |
|---|---|---|
| `q` | `q=kubernetes` | free-text search (verified: 15 results) |
| `postedWithin` | `postedWithin=7d` | freshness window |
| `seniority[]` | `seniority[]=senior&seniority[]=mid` | values seen in data: `junior`, `mid`, `senior` |
| `workMode[]` | `workMode[]=remote` | job objects use `workModes`: `remote`, `hybrid`, `office` |
| `workloadType[]` | | mirrors `workloadTypes` (`full_time`, …) |
| `contractType[]` | | `employment_contract`, `b2b`, … |
| `city[]` | `city[]=Krak%C3%B3w` | URL-encoded Polish names |
| `role[]` | | mirrors `roles` (`frontend_developer`, …) |
| `category[]` | | mirrors `categories` (`frontend`, …) |
| `tag[]` / `benefit[]` / `company[]` | `tag[]=JavaScript` | tag = tech keyword; company = company slug |
| `sort` | `sort=newest` | `newest` confirmed; `relevance`, `salary`, `salary_desc` also returned 200 |
| `page` | `page=2` | pagination |

Both example URLs from the brief returned `HTTP 200` with 25 jobs on page 1.

## English locale — none (PL-only aggregator; client-side signal only)

Live-verified 2026-12-06:

- `Accept-Language: en-US,en;q=0.9` on `/search` changes nothing but per-request noise (`cf-ray`, `searchTimeMs`, challenge-platform tokens) — the embedded `jobs` data is **byte-identical**.
- `language[]=en`, `requiredLanguage[]=en`, `lang=en` query params are **ignored** (same 25-job page 1 as without); `/en/search` → **404**. The site has no EN locale and no language filter param (the client JS filter set has none either).
- Content language follows the upstream board/employer — descriptions are ingested verbatim; `summary` is the aggregator's paraphrase and matches the body's language.

**English lever (weak, client-side)**: each job carries `requiredLanguages[]` (e.g. `[{ "language": "en", "level": "unknown" }]`) — the upstream offer's required spoken language. Filter on it to bias toward English-friendly offers, but it says nothing about the description's language.

## Extracting required data from a listing (position name, company name, offer URL)

All three come straight from each job object in the listing flight payload:

- **Position name**: `title` — e.g. `"Senior AEM Frontend Developer (f/m/x)"`.
- **Company name**: `company.name` — e.g. `"Sii"`. (Full legal name `"Sii Sp. z o.o."` is available via the redirect server action, see below — usually unnecessary.)
- **Offer URL** (two options):
  1. **Internal stable URL** (recommended): on-site offer page `https://czyjesteldorado.pl/praca/<id>-<slug>` — e.g. `https://czyjesteldorado.pl/praca/495012-senior-aem-frontend-developer-f-m-x-sii-sp-z-o-o`. It returns `HTTP 200`, has `<link rel="canonical" href="…/praca/495012-…">`, and `<title>Senior AEM Frontend Developer (f/m/x) - Sii | Czy Jest Eldorado</title>`. Note: `/praca/<slug>` without the numeric `id-` prefix is **404**.
  2. Job objects also carry `url: "/redirect/<uid>"` (e.g. `/redirect/1ChgKWsYDnCqFtH7ZJKQHj`) — an interstitial page that resolves to the **external** ATS URL (see next section).
- Bonus: all job URLs are also discoverable via sitemaps: `https://czyjesteldorado.pl/sitemap.xml` → `/sitemap/jobs/1.xml` … `4.xml` (pattern `https://czyjesteldorado.pl/praca/<id>-<slug>`), plus company/tag/role/city/category sitemaps.

## Extracting job offer content

**No extra request needed for keyword/categorization purposes** — the listing payload already contains, per job:

- `description.summary`, `description.requirements`, `description.responsibilities`, `description.benefits`, `description.about`, `description.other` — markdown-formatted text (uses `**bold**`, `- bullets`).
- `keywords[]` — pre-extracted tech keywords (ideal for whitelisting/categorization).
- `cities[]`, `seniority`, `workModes`, `contractTypes`, `salary[]`, `requiredLanguages[]`, `categories[]`, `roles[]`.

If a per-offer page fetch is still desired: `GET https://czyjesteldorado.pl/praca/<id>-<slug>` → `HTTP 200`, and its flight payload contains the **identical job JSON object** (same keys), so the same parser works.

**External/ATS canonical URL** (optional): `/redirect/<uid>` is an interstitial page whose `RedirectClient` component calls a **Next.js Server Action** `resolveRedirect` (action ID `60b2a3ca4a6007bb1728e1b70f888401a5bd96a779`). It can be invoked with plain curl:

```bash
curl -sS 'https://czyjesteldorado.pl/redirect/1ChgKWsYDnCqFtH7ZJKQHj' \
  -X POST \
  -H 'Next-Action: 60b2a3ca4a6007bb1728e1b70f888401a5bd96a779' \
  -H 'Content-Type: text/plain;charset=UTF-8' \
  -H 'Accept: text/x-component' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  --data-raw '["1ChgKWsYDnCqFtH7ZJKQHj",null]'
```

→ `HTTP 200`, `content-type: text/x-component`, RSC stream body:

```
1:{"ok":true,"data":{"redirectUrl":"https://theprotocol.it/szczegoly/praca/senior-aem-frontend-developer-f-m-x-krakow-wadowicka-12,oferta,01000000-f91c-5c6e-68f6-08df512b68a5?utm_source=czyjesteldorado&eclid=1Chgp33RosuGvQAWnVMBxp&utm_term=senior&utm_campaign=protocol&utm_medium=cpc&campaignid=01K8RTYHQ3K7REZ6Y6YPSTGP58","offerId":495012,"title":"Senior AEM Frontend Developer (f/m/x)","company":"Sii Sp. z o.o.","source":"the_protocol2","eclid":"1Chgp33RosuGvQAWnVMBxp","value":180,"currency":"PLN"}}
```

⚠️ **Do not resolve redirects for every job in a scrape.** The response carries affiliate billing data (`value: 180, currency: "PLN"` — CPC), the client code explicitly handles `HTTP 429` with a ~60 s `retryAfterSeconds` countdown ("Przekroczono limit żądań"), and bulk resolution would register fake paid clicks with their upstream boards. The on-site `/praca/<id>-<slug>` URL should be used as the canonical offer URL instead.

## Job offer description (`description`)

**Primary source: the `description` sub-object of each job in the LISTING flight payload — 0 extra HTTP requests per offer** (re-verified live 2026-12-05 on 50 jobs = pages 1–2 of `?postedWithin=7d&sort=newest`, 25 jobs each, `nextPage` present on both). Keys: `about`, `summary`, `requirements`, `responsibilities`, `benefits`, `other`. The `/praca/<id>-<slug>` offer-page payload is **byte-identical** for all six fields (verified on offer 495540, 2026-12-05) — a per-offer fetch adds nothing.

**Population across the 50-job sample (2026-12-05):**

| field | populated | absent representation |
|---|---|---|
| `summary` | 50/50 | never absent |
| `requirements` | 50/50 | never absent |
| `responsibilities` | 50/50 | never absent |
| `benefits` | 43/50 | inconsistent: 5× `null`, 2× `""` |
| `other` | 24/50 | always `""` when absent |
| `about` | 0/50 | always `null` — effectively unpopulated; handle defensively but expect `null` |

Treat `null`, `""` and whitespace-only identically (a simple `if v and v.strip()`).

**`summary` is aggregator-generated, not employer-written text** (2026-12-05 evidence): 34/50 summaries share verbatim 4-grams with the offer's own `requirements`/`responsibilities` text (it paraphrases the body); lengths tightly clustered at 169–414 chars; zero bullets in 50/50; language always matches the body (50/50); uniform third-person style across all `source` values (`theprotocol.it`, `SOLID.Jobs`, …); and per 2026-12-04 it is empty during enrichment lag together with the other sections — i.e. it is produced by the same enrichment pipeline. Use it as a lead paragraph; do not treat it as a quoted employer section.

**Markdown is preserved**: `**bold**` marks technologies (observed in every populated section; `requirements` ~27 `**`-marks/job median), bullets are `- ` lines, newlines are literal `\n` inside the JSON strings. No `#`-style headings occur inside any section (0/50) — so adding DTO-level `##` section headings does not clash with in-text markup. Sections sometimes carry their own bold pseudo-heading in the first line (e.g. `**Wymagania:**`, `**Technical Expertise:**`) — harmless duplication if you add headings.

⚠️ **RSC chunked-string references (`T` rows) — the parser MUST resolve these** (verified 2026-12-05; not observed during the 2026-12-04 recon): section values over roughly ~1 KB may be emitted as a **reference**: the job JSON contains `"responsibilities":"$3e"` and the full text lives in later flight rows `3e:T51e,<1310 raw bytes>` (`T<hex bytecount>`; rows are **byte-length delimited with no newline separator**, and lengths are **UTF-8 byte counts** — slicing by Python code points corrupts the row boundaries). Observed on 8/25 jobs on page 1 (2026-12-05); a naive brace-matched parse silently yields 3-char `"$3e"` placeholders instead of the text. Resolution recipe (extends the flight-payload sketch below):

```python
def flight_texts(buf):   # buf = concatenated self.__next_f payload (str) — work on UTF-8 bytes
    buf = buf.encode('utf-8'); texts = {}; i = 0
    while i < len(buf):
        m = re.match(rb'([0-9a-f]+):T([0-9a-f]+),', buf[i:i+30])
        if m:
            ln = int(m.group(2), 16); s = m.end(); rid = m.group(1).decode()
            texts[rid] = texts.get(rid, '') + buf[i+s:i+s+ln].decode('utf-8')
            i += s + ln; continue
        nl = buf.find(b'\n', i); i = nl + 1 if nl != -1 else len(buf)
    return texts

def hydrate(o, texts):   # replace "$<hex>" string refs with resolved T-row text
    if isinstance(o, dict): return {k: hydrate(v, texts) for k, v in o.items()}
    if isinstance(o, list): return [hydrate(v, texts) for v in o]
    if isinstance(o, str) and re.fullmatch(r'\$[0-9a-f]{1,6}', o) and o[1:] in texts:
        return texts[o[1:]]
    return o

jobs = [hydrate(j, flight_texts(data)) for j in jobs]
```

**Enrichment-lag caveat (re-checked 2026-12-05):** 0/50 sampled jobs had an all-empty `description.*` — no contradiction of the 2026-12-04 finding (all sampled offers were ≥ ~1 day old; no sub-day-fresh offers were present in the listing at probe time). Keep the empty-description fallback (`keywords`, or the offer page) for ultra-fresh offers.

**Recommended composition into ONE `description` DTO value** (implemented 2026-12-06, revised same day): mirror the offer page's **section cards** — the page renders fixed Polish card headings in this order, live-verified 2026-12-06 (Huzzle 490363: `Podsumowanie oferty` → `Wymagania` → `Obowiązki` → `Benefity`; Astek 495327 additionally shows the `other` card as `Inne informacje`):

```python
CARDS = (   # (description field, card heading) — page render order
    ('summary', 'Podsumowanie oferty'),
    ('about', 'O firmie'),          # no card label exists on the page; never populated in samples — defensive
    ('requirements', 'Wymagania'),
    ('responsibilities', 'Obowiązki'),
    ('benefits', 'Benefity'),
    ('other', 'Inne informacje'),
)
def compose_description(d):   # d = job['description']; keep markdown; skip absent sections
    out = []
    for field, heading in CARDS:
        v = d.get(field)
        if v and v.strip(): out.append(f'## {heading}\n{v.strip()}')
    return '\n\n'.join(out) or ''   # '' only for enrichment-lag offers (all sections empty)
```

- Do **not** strip the markdown (`**`, `- `) — it is consistent, lightweight and consumer-friendly; the site itself strips it only for its schema.org JSON-LD output.
- The card order differs from the site's own JSON-LD `JobPosting.description` composition (JSON-LD: summary → responsibilities → requirements → benefits → other, no headings) — the DTO follows the **visible cards**, which is what the user reads.
- **Campaign offers** (`campaignId` set, e.g. 495406 from source `theprotocol.it`) do NOT server-render the description cards — their content arrives client-side after hydration; plain curl sees only the embedded job JSON (which does carry all `description.*` fields, so the DTO composition is unaffected).

**DTO mapping**: `description = compose_description(job["description"])` — 0 extra HTTP requests (listing-sufficient); fall back to the `/praca/<id>-<slug>` payload (same parser) only for enrichment-lag offers with all-empty sections.

## Assessing publication date

**A per-job absolute publication timestamp is available in both the listing and the offer page payloads — no relative-date parsing needed.**

- **Primary field: `postedAt`** (exact name, present on every job object, in both places):
  - In the `/search` listing flight payload: one `"postedAt":<epoch>` per job — verified present for all 25 jobs on page 1 (e.g. `"postedAt":1796295097`).
  - In the `/praca/<id>-<slug>` offer page flight payload: the identical field on the embedded job JSON (same value as the listing, verified: `1796295097`).
  - **Format: absolute Unix epoch seconds** → `1796295097` = `2026-12-03T10:51:37Z` (second-level precision, UTC).
  - No other candidate fields exist: `publishedAt` / `createdAt` / `updatedAt` / `renewedAt` / `expiresAt` were all absent from both payloads. The `postedWithin=7d` filter is evidently computed server-side against `postedAt`.
- **Secondary (offer page only): JSON-LD `datePosted`** — the `/praca/<id>-<slug>` HTML embeds `<script type="application/ld+json">` with `"@type":"JobPosting"` containing `"datePosted":"2026-12-03"` (ISO 8601 date, day-level). It agrees with `postedAt` (2026-12-03). The listing page has **no** JSON-LD for jobs. There are no `<time datetime=…>` elements and no `dateModified`/`validThrough` fields.
- **No relative dates in data**: dates in the payload are always absolute epochs. (The UI may render relative labels like "nowe", but the data layer never does.)

**Reliability caveats:**

- `postedAt` is very likely the **first-seen/ingest time on czyjesteldorado.pl** rather than the upstream board's original posting time (jobs are aggregated from external sources, e.g. `"source":"theprotocol.it"`). For freshly ingested offers these coincide closely; for offers eldorado picked up late, `postedAt` could be later than the true original publication date. Whether renewed/refreshed offers get their `postedAt` bumped is not discernible from a single snapshot (the `isStale` / `isNew` / `isExpired` flags exist alongside it and can be used as staleness hints).
- The epoch (`postedAt`, second-level) is strictly more precise than the JSON-LD `datePosted` (day-level); prefer the epoch.

**Fallbacks if `postedAt` were ever missing** (not the case today):

1. JSON-LD `datePosted` on the offer page (day-level ISO date) — the natural fallback.
2. `sort=newest` ordering on `/search` — **NOT a reliable postedAt proxy** (re-verified 2026-12-04, correcting an earlier claim): the payload order contains multiple inversions of `postedAt` within a single page (e.g. postedAt `1796295097` ranked before newer `1796305507`), and an 85-day-old offer (id 435287, `postedAt` = 2026-09-10) ranked mid-page-1 while being absent from `sort=relevance` for the same query. The `newest` sort is evidently keyed on a hidden recency column that is never exposed (see [Renewal date](#renewal-date-renewed_at--not-obtainable)) — unusable to rank by publication date.
3. Sitemap `lastmod` (`https://czyjesteldorado.pl/sitemap/jobs/*.xml`) is **not** a reliable per-job date: every URL in the jobs sitemaps carried the same `lastmod` = the crawl date (`2026-12-04`), i.e. a bulk daily refresh value.

## Renewal date (renewed_at) — NOT obtainable

**There is no renewal/refresh timestamp anywhere in the data. `renewed_at` must be set to `None` for this host.**

Evidence (all from live payloads, 2026-12-04):

- **Full recursive key-set enumeration of job objects** (listing pages: 6 pages × 25 jobs; offer pages: 2 jobs) — the *only* timestamp field is `postedAt`. No `lastSeenAt`, `firstSeenAt`, `seenAt`, `updatedAt`, `refreshedAt`, `renewedAt`, `scrapedAt`, `expiresAt`, `createdAt`, `publishedAt` — none exist. A wide regex scan of the entire flight payload for timestamp-ish key names (`*At*`, `*seen*`, `*refresh*`, `*renew*`, `*updat*`, `*modif*`, `*stamp*`, `*Date*`) matched only `postedAt` and `marketSalary.recencyFrom` / `marketSalary.recencyTo`.
- **`marketSalary.recencyFrom` / `recencyTo` are NOT renewal data**: they delimit the salary-benchmark window and are anchored to `postedAt` — verified on two jobs: `recencyTo` == `postedAt` exactly (job 435287: `1789046675` = `1789046675`; job 495406: `1796369988` = `1796369988`) and `recencyFrom` == `postedAt − 10368000` (exactly 120 days) in both. No independent last-seen signal.
- **Offer page adds nothing**: the `/praca/<id>-<slug>` flight payload carries the identical job key set (verified with recursive key diffs on jobs 435287 and 495406 — the only diffs were value-level: `views`/`clicks` counters and `duplicates`/`similarity` search-context nulls), and the same `postedAt`. The JSON-LD has `datePosted` (day-level, same as `postedAt`) with `dateModified: null`, `validThrough: null`.
- **`isStale` boolean is not usable**: `isStale: true` never occurred in 150 sampled listing jobs (all ages 0.07–85 days), and the 85-day-old offer 435287 has `isStale: false` — so it is not a simple postedAt-age threshold, and its semantics cannot be verified. It is a flag, not a date, in any case.
- **A hidden recency column exists but is never exposed**: `sort=newest` is *not* ordered by `postedAt` (inversions within a page; the 85-day-old offer 435287 ranks mid-page-1 and is absent from `sort=relevance`), implying the backend sorts on an internal recency value (possibly last-seen/re-detection) that is not serialized into any payload. The search-page client JS (`page-cec6bc318e03bf7e.js`) contains only the sort options `newest`/`relevance`/`salary` and no last-seen/refresh concepts.
- **Renewal/bump on the upstream board is invisible**: offer 435287 was re-surfaced to the top of "newest" 85 days after ingest yet kept `postedAt` = 2026-09-10 — i.e. even offers the aggregator plainly re-detected keep their first-seen timestamp.

Only cross-run snapshots could ever detect that an offer survived/re-appeared (or flipped `isExpired`); the renewal *moment* is unobservable. Conclusion: **`renewed_at = None`**.

## Technology stack

**Primary source: `keywords` — already in the LISTING payload, no extra HTTP request needed.**

- **Path**: each element of the listing `jobs` array carries `keywords`: a **flat string array** of pre-extracted technology keywords. Examples (live values):
  - job 495012: `["Adobe Experience Manager", "JavaScript", "TypeScript", "HTML5", "CSS3", "Git"]`
  - job 435287: `["React", "Java", "JavaScript", "TypeScript", "Redux", "RxJS", "Azure", "REST", "WebSocket", "Microservices"]`
  - job 493875: `["Microsoft Dynamics 365", "Dataverse", "C#", ".NET", "JavaScript", "Power Platform", "Azure DevOps", "Power Automate", "PCF", "Azure Functions"]`
- **Coverage**: non-empty on 149/150 sampled listing jobs (5–13 entries each); the single exception (id 494678, `source:"Allegro Sp. z o.o."` — a direct employer, not an ATS feed) had `keywords: []` but a full `description`.
- **No required/optional distinction**: `keywords` is a flat list with no musts/nices structure; there is no other structured tech field anywhere (`categories` are job types like `frontend`/`backend`, `roles` are role names like `fullstack_developer`, `company.tags` are employer labels like `"corporation"`, `benefits` are perks). A required-vs-optional split is **not obtainable** from structured data.
- **Keyword quality caveat**: the list mixes core techs with methods/frameworks/tools (`ITIL`, `GRC`, `ITSM`, `Agile`, `BPMN`, `UML`, `REST`, `API`, `AI`, `Jira`, `Confluence`). Filter against a technology whitelist (e.g. the project's `config/` keyword lists) if strict tech-only output is required.
- **`keywords` is not merely re-extracted from the embedded description** — it carries independent upstream signal (likely the source board's tag data): only 170/231 sampled keywords literally appear in the job's own description text; e.g. `SoapUI` is in job 494611's `keywords` but absent from its description; and job 495406 had `keywords` fully populated while its listing `description.*` was still empty (enrichment lag, see above). This makes `keywords` strictly more reliable than description parsing for fresh offers.

**Secondary source (optional, no extra HTTP request): the embedded markdown description.** The `description.*` fields (already in the listing payload) mark technologies with `**bold**` across all sections (`requirements`, `responsibilities`, `summary`, …). Extracting techs from it is pure text processing (e.g. match `**…**` spans or config keyword lists against the text) — but it adds little beyond `keywords` and inherits the enrichment-lag caveat (empty on ~3% of ultra-fresh offers until backfilled). Caveats:

- No required/optional structure in the markdown either — `description.requirements` mixes must-have and nice-to-have bullets in one section.
- A per-offer `/praca/<id>-<slug>` fetch adds **no** tech fields (key-set diff verified); it is only useful as a fallback when a very fresh offer's listing description is still empty.

**Recommended mapping**: `technology_stack = keywords` (whitelist-filtered), optionally ∪ techs parsed from `description.*`. Offer-page fetches are **not** needed for `technology_stack`.


## Minimal effort approach (recommended recipe with example curl commands)

1. **Fetch listing pages** with plain curl (any page size loop until `nextPage` is null):

```bash
curl -sS -o search_p1.html \
  'https://czyjesteldorado.pl/search?postedWithin=7d&seniority%5B%5D=senior&seniority%5B%5D=mid&city%5B%5D=Krak%C3%B3w&tag%5B%5D=JavaScript&sort=newest&page=1' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
```

2. **Parse the RSC flight payload** (no HTML parsing needed):
   - Extract all `<script>self.__next_f.push([…])</script>` chunks (regex `self\.__next_f\.push\((\[.*?\])\)</script>`, dotall), `json.loads` each, concatenate the second element of each array.
   - In the concatenated string find `"jobs":[` and brace-match each job object (`{"id":…`) to decode individual JSON objects.
   - ⚠️ Then hydrate `"$<hex>"` string refs (long `description.*` values are delivered as chunked `T` rows) using `flight_texts()` + `hydrate()` from the [Job offer description](#job-offer-description-description) section — without this, ~⅓ of descriptions silently become 3-char `"$3e"` placeholders (verified 2026-12-05).
   - Per job: `title` → position, `company.name` → company, `https://czyjesteldorado.pl/praca/<id>-<slug>` → canonical offer URL, `description.*` + `keywords` → full content for categorization, `postedAt` → unix timestamp.
   - Find `"nextPage":` in the same payload: integer → continue with `page=N+1`; `null` or 0 jobs → stop.

   Python sketch (verified working):

   ```python
   import re, json
   html = open('search_p1.html', encoding='utf-8').read()
   data = ''.join(json.loads(c)[1] for c in
       re.findall(r'self\.__next_f\.push\((\[.*?\])\)</script>', html, re.S)
       if len(json.loads(c)) > 1)
   jobs = []
   for m in re.finditer(r'\{"id":\d+,"uid"', data):
       i = m.start(); depth = 0
       for j in range(i, i + 30000):
           depth += (data[j] == '{') - (data[j] == '}')
           if depth == 0: break
       jobs.append(json.loads(data[i:j+1]))
   jobs = [hydrate(j, flight_texts(data)) for j in jobs]   # T-row ref resolution, see description section
   next_page = re.search(r'"nextPage":(\d+|null)', data).group(1)
   ```

3. **No per-offer requests are needed** — descriptions are already complete in the listing. Optionally fetch `/praca/<id>-<slug>` (same flight-payload parsing) if a per-offer recheck is required.
4. Optional: discover all current job URLs without search queries via `https://czyjesteldorado.pl/sitemap/jobs/{1..4}.xml`.

## Anti-bot / effort notes

- **Plain curl succeeds everywhere tested** (~25 requests during recon: all `HTTP 200`, real content, no challenge page, no 403). Only a browser-like `User-Agent` header was sent; no cookies, no tokens, no JS.
- Cloudflare fronts the site (`server: cloudflare`, `cf-cache-status: DYNAMIC`, `cf-ray` headers) but **no challenge/JS-check was triggered**. A standard Cloudflare challenge-platform script (`/cdn-cgi/challenge-platform/...`) is embedded but inert for plain GETs.
- No rate-limit headers observed on search pages during recon. **Unverified under sustained load** — add a modest delay (1–2 s between pages) and expect the possibility of Cloudflare throttling on abusive volume.
- The `/redirect/<uid>` server action is **explicitly rate-limited** (client code handles 429 + `retryAfterSeconds` ≈ 60) and is affiliate-billed per resolution — avoid it entirely by using `/praca/<id>-<slug>` canonical URLs.
- Search pages are `cache-control: private, no-cache` and `cf-cache-status: DYNAMIC`, so no CDN-staleness issues; responses reflect live data.
- Stealth/proxy/headless: **not needed** as of 2026-12-04.

## Query construction & value enumeration (2026-12-06)

Live-probed 2026-12-06 (~30 plain-curl requests, all `HTTP 200`, no challenge). Purpose: how `/search` can be queried programmatically, whether the filter value vocabularies (tech/city/work mode/seniority) can be enumerated, and what invalid values do. **TL;DR: this host is fully enumerable — one unfiltered `/search` request embeds a complete facet table (`{value, count}` per dimension) in the flight payload; design (B) (generate queries from canonical dimensions) is strongly supported.**

### Q1 — Query surface per dimension (verified live)

All filters are plain query params on `/search`; multi-select is `name[]=` repeated. Scalars `postedWithin`, `sort`, `page`, `q` take a single value (no brackets).

| Dimension | Param | Value format (verified example) | Matching semantics |
|---|---|---|---|
| tech | `tag[]` | display name, URL-encoded: `tag[]=JavaScript`, `tag[]=C%2B%2B` ("C++") | **case- and diacritic-insensitive** (`rust` == `Rust`, 63 jobs; `javascript` == `JavaScript`, 607; but `cpp` ≠ "C++" → 0) |
| city | `city[]` | display name with Polish diacritics, URL-encoded: `city[]=Krak%C3%B3w` | **case- and diacritic-insensitive** (`krakow` == `Kraków`, 2549; `czestochowa` == `Częstochowa`, 12 — the SEO slug works directly) |
| work mode | `workMode[]` | closed enum: `remote`, `hybrid`, `office` (+`other` in facets, count 8) | **case-SENSITIVE enum** — `workMode[]=Remote` is silently ignored (returns the unfiltered page!) |
| seniority | `seniority[]` | closed enum: `junior`, `mid`, `senior`, `lead`, `c_level`, `intern` (+`other`) | **case-SENSITIVE enum** — `seniority[]=Senior` is silently ignored |
| free text | `q` | `q=kubernetes` | works (prior recon) |
| freshness | `postedWithin` | `24h` / `3d` / `7d` / `14d` / `30d` (all 5 from the facet table) | scalar |
| extra (unused by pipeline) | `role[]`, `category[]`, `benefit[]`, `contractType[]`, `workloadType[]`, `company[]` | snake_case slugs (`frontend_developer`, `b2b`, company slug) | like the mirrors in job objects |
| `minSalary` | — | `minSalary=15000` and `minSalary[]=15000` were BOTH **ignored** (total identical to unfiltered 11 662, same job ids — 2026-12-06). Do not rely on it; treat as non-functional server-side. | |

- `workMode[]=remote` is a **separate query flavour** combined with tech/city — the site's own SEO pages do exactly this: `/praca/tag/python/zdalnie` links to `href="/search?tag%5B%5D=Python&workMode%5B%5D=remote"` (live 2026-12-06). This matches the user's config pattern of "remote" queries vs "city" queries.
- Cross-dimension semantics are **AND**: `city[]=Atlantis&tag[]=JavaScript` → 0 jobs.
- The trailing state object echoes the raw input: `"queryString":"postedWithin=30d&sort=newest&tag%5B%5D=rust","nextPage":2`, plus `"totalJobs":<int>` — but **queryString is a raw echo, NOT the canonicalized applied set** (ignored filter values still appear in it).
- ⚠️ **Brackets are mandatory**: `seniority=senior` (no `[]`) is **silently ignored** (total = unfiltered 11 662, identical job ids, 2026-12-06).

### Q2 — Enumeration: YES, fully enumerable. Three vectors (best per dimension)

**Vector 1 (BEST, 1 request): the `facets` object in every `/search` flight payload.** Any unfiltered search page embeds a complete filter-metadata table — per dimension, a `[{value, count}, …]` array of exactly the values the params accept, ordered by result count:

```bash
curl -sS 'https://czyjesteldorado.pl/search?postedWithin=7d&sort=newest' -H "$UA"   # ~650 KB
# flight payload → "facets":{ … } → brace-match the object after "facets":
```

Counts and shapes live on 2026-12-06 (7d window; the object sits right before `"totalJobs":3957`):

| facet key | #values | exact values (first few / all when short) |
|---|---|---|
| `category` | 31 | `backend`(498), `security`, `project_management`, `business_analytics`, `ai`, … snake_case |
| `workMode` | 4 | `hybrid`(2159), `remote`(1414), `office`(480), `other`(8) |
| `contractType` | 6 | `b2b`, `employment_contract`, `other`, `mandate_contract`, `internship`, `agency_contract` |
| `workloadType` | 3 | `full_time`, `other`, `part_time` |
| `seniority` | 7 | `senior`(1918), `mid`(1314), `lead`(333), `other`(201), `junior`(191), `c_level`(38), `intern`(28) |
| `role` | 97 | `software_engineer`(1006), `backend_developer`, … snake_case |
| `city` | **120 (capped)** | `Warszawa`(2246), `Kraków`(1021), `Wrocław`(784), `Trójmiasto`(736), … — **display names with diacritics = exact query values** |
| `tag` | **120 (capped)** | `Python`(826), `SQL`(822), `Jira`(459), `Java`(439), `REST`(435), … — **display names = exact query values** |
| `benefit` | 25 | `private_health_care`(1885), `sport_subscription`, … snake_case |
| `postedWithin` | 5 | `24h`(548), `3d`(2158), `7d`(4108), `14d`(7014), `30d`(12460) |

⚠️ **`city` and `tag` are top-120 capped**: still exactly 120 entries on a `postedWithin=30d` page with 11 662 jobs (roles grew 97→99, cities/tags did not budge) — so the long tail (rare cities/techs) is cut off. The cap is generous (tail entries have `count: 1`) and covers any realistic search config; the full long tail is recoverable via vector 2.

**Vector 2 (long tail, 1 + 6 requests): sitemaps.** `https://czyjesteldorado.pl/sitemap.xml` (1 001 B) → 11 children, all fetched 2026-12-06:

| child | entries | URL shape | usable as query values? |
|---|---|---|---|
| `/sitemap/static.xml` | — | static pages | — |
| `/sitemap/jobs/1..4.xml` | 4 files | `/praca/<id>-<slug>` | — |
| `/sitemap/companies/1.xml` | 2 584 | `/praca/firma/<company-slug>` (+`lastmod`) | `company[]=<slug>` |
| `/sitemap/tags/1.xml` | 231 | `/praca/tag/<slug>` | ⚠️ **NO for special-char techs** — `tag[]=cpp` → **0 jobs**; the real value is `C++`. Slugs are lossy (`csharp`, `dotnet`, `cpp`). |
| `/sitemap/roles/1.xml` | 100 | `/praca/stanowisko/<slug>` | `role[]=<slug>` (snake_case mirrors) |
| `/sitemap/cities/1.xml` | 73 | `/praca/miasto/<slug>` | **YES** — city matching is diacritic-insensitive, so `city[]=czestochowa` (slug) == `city[]=Częstochowa` (12/12 identical ids, 2026-12-06). 30 of the 73 city landing pages lie OUTSIDE the facet top-120 → this is the city long-tail vector. |
| `/sitemap/categories/1.xml` | 29 | `/praca/kategoria/<slug>` | `category[]=<slug>` |
| `/sitemap/combinations/1.xml` | 1 848 | `/praca/tag/<tagslug>/<cityslug\|zdalnie>` | SEO landing pairs, e.g. `/praca/tag/python/zdalnie` → `tag[]=Python&workMode[]=remote` |

**Recovery recipe for the exact tag display name of a sitemap slug** (needed only for special-char techs): fetch the landing page and read its `/search` link — `curl 'https://czyjesteldorado.pl/praca/tag/cpp'` → `href="/search?tag%5B%5D=C%2B%2B"` (3 occurrences, live 2026-12-06). Landing pages themselves are a **different surface**: only 10 preview jobs, no `facets`, no `nextPage` — never scrape them as if they were queries.

**Vector 3 (closed enums only, DO NOT USE): the search client JS chunk** `/_next/static/chunks/app/search/page-cec6bc318e03bf7e.js` embeds `seniority:["junior","mid","senior","c_level","intern"],workMode:["remote","hybrid","office"],contractType:[…]` — **incomplete/stale**: it lacks `lead` (facet count 333) and `other` (201) which the server demonstrably accepts. The facet table supersedes it.

**Derive-from-listing (rejected):** one unfiltered `postedWithin=30d` sweep = 11 662 jobs = ~467 pages × ~650 KB ≈ 290 MB to rebuild locally what vector 1 gives in one request. Never needed.

### Q3 — Invalid-value behavior per dimension (all live 2026-12-06, compared by job-id SET not just count)

| Dimension | Invalid value | Behavior | Class |
|---|---|---|---|
| `tag[]` | `CobolXYZ` | `200`, **0 jobs**, `totalJobs:0`, `nextPage:null` — no error | (iii) 0-results, indistinguishable from no-matches |
| `tag[]` | `cpp` (valid SEO slug, wrong value) | 0 jobs — same class; **a plausible-looking URL value silently empties the query** | (iii) |
| `city[]` | `Atlantis` | `200`, 0 jobs, `totalJobs:0` | (iii) |
| `seniority[]` | `principal` | **SILENTLY IGNORED**: `totalJobs` == unfiltered total (3 957 @7d / 11 662 @30d), page-1 job-id set byte-identical to unfiltered | (ii) DANGEROUS |
| `seniority[]` | `Senior` (wrong case) | silently ignored, identical ids | (ii) |
| `workMode[]` | `teleport` / `Remote` | silently ignored, identical ids | (ii) DANGEROUS |
| `seniority[]` | `senior` + `xyz` (mixed) | valid value applied (2 181 = `senior` alone), invalid value dropped | per-value drop |
| any array param without `[]` | `seniority=senior` | silently ignored, identical ids | (ii) |

**Runtime detection is available**: `"totalJobs"` in the state object is the ground truth — a silently-ignored filter leaves `totalJobs` equal to the unfiltered total for the same `postedWithin` window. `"queryString"` echoes the raw input (ignored values included), so it canNOT be used to detect drops. Cheaper still: validate every configured value against the facet table (vector 1) before querying.

### Q4 — URL shapes the site UI produces, and translation

- The UI's own links are exactly the query surface: `/search?tag%5B%5D=JavaScript`, `/search?city%5B%5D=Krak%C3%B3w`, `/search?tag%5B%5D=Python&workMode%5B%5D=remote` — URL-encoded display names, repeated `[]=` params for multi-select, otherwise pass-through. **Any UI `/search` URL translates trivially** (the pipeline already does this: same params, `&page=N` appended).
- The pretty routes (`/praca/tag/…`, `/praca/miasto/…`, `/praca/kategoria/…`, `/praca/stanowisko/…`, `/praca/firma/…`, `/praca/tag/<t>/<city|zdalnie>`) are SEO landing pages — 10-job previews, no facets, no pagination state. If a user pastes one of these, it must be translated via its embedded `/search` href, not scraped directly.
- Dimensions the current pipeline ignores but the board supports: `q`, `role[]` (97 values), `category[]` (31), `contractType[]` (6), `workloadType[]` (3), `benefit[]` (25), `company[]` (2 584 slugs), `minSalary` (ignored server-side — skip).

### Verdict — design (A) arbitrary URLs vs design (B) canonical dimensions

**Verdict: (B), unambiguous win on this host.** The four configured vocabularies are all enumerable from ONE unfiltered `/search` request (facet table) plus the sitemaps for the long tail; queries can then be generated with exact, pre-validated values. If (A) is kept as a fallback, note that URLs pass through trivially — but ONLY after validation, because of the traps below.

**Top traps (ordered by damage):**

1. **Silent-ignore on enums** — `seniority[]`/`workMode[]` typos (or wrong case: `Senior`, `Remote`) return the UNFILTERED result set with `HTTP 200`. A user asking for remote-only gets every job, silently. Detect via `totalJobs` == window baseline, or pre-validate against facets.
2. **Missing brackets** — `seniority=senior` without `[]` is silently ignored the same way.
3. **0-results for invalid tag/city** — `tag[]=CobolXYZ` or `city[]=Atlantis` give an empty-but-valid page (`200`, `totalJobs:0`), indistinguishable from a genuine no-match. Worse, a *plausible* value in slug form (`cpp` for C++) also empties the query — the sitemap slug is NOT the query value.
4. **Top-120 facet cap** — city/tag facet lists are truncated (exactly 120 entries at both 7d and 30d windows); the long tail needs the sitemaps (cities: slugs work directly; tags: recover the display name from the landing page's `/search` href).
5. **Client JS enums are stale** — the search chunk's `seniority` list omits `lead`/`other`; never use it as the vocabulary.
6. `minSalary` is dead server-side (both scalar and `[]` forms ignored) — ignore it.
