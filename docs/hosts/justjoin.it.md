# justjoin.it — scraping reconnaissance

Investigation date: **2026-12-04** (live probing with curl + browser network capture).

## How listings/jobs are rendered

- justjoin.it is a **Next.js (App Router) SPA/SSR hybrid behind Cloudflare** (`server: cloudflare`, `cf-cache-status: DYNAMIC`, `vary: rsc, next-router-state-tree, ...`).
- Listing URLs like `https://justjoin.it/job-offers/krakow/javascript?published-date=7` return **HTTP 200, `content-type: text/html; charset=utf-8`, ~1.3 MB HTML**.
- The offer cards themselves are **not in the rendered HTML DOM markup** — they are client-hydrated. However, the **full offer data IS embedded in the server-rendered RSC flight payload** (`self.__next_f.push(...)` chunks — the first chunk is ~287 KB and contains complete offer objects with `title`, `companyName`, `slug`, `employmentTypes`, etc.). SEO JSON-LD blocks (`@type CollectionPage` + `ItemList`) also list every offer URL.
- The site also exposes a **plain JSON API used by the frontend**: `GET https://justjoin.it/api/candidate-api/offers?...` → **HTTP 200, `content-type: application/json; charset=utf-8`**, plus `GET .../offers/facets/count?...` for facet counts. Found via browser network capture (`performance.getEntriesByType('resource')`); config embedded in HTML exposes `baseApiUrl: "https://api.justjoin.it"` (legacy/other services; the offers gateway is proxied at `justjoin.it/api/candidate-api`).
- The RSC payload is a single escaped JSON string inside `<script>self.__next_f.push([1,"..."])</script>` — parseable but awkward; **use the JSON API instead**.

## Pagination (advancing + end detection)

The offers API uses **offset-style pagination** (not page numbers):

- `from=<offset>` — advances the window (verified: `from=10` on a 22-result query returned items 11–20, `meta.from: 10`).
- `itemsCount=<page size>` — page size, **default 10**. Verified: `itemsCount=20` → 20 items in one page; `itemsCount=100` → all 69 results in a single page. Params `limit`, `perPage`, `pageSize`, `cursor`, `offset`, `page` are **silently ignored** (they don't error, they just don't change results — dangerous pitfall).
- Response shape:

```json
{
  "data": [ /* offer objects */ ],
  "meta": {
    "from": 0,
    "totalItems": 22,
    "prev": {"cursor": null, "itemsCount": 10},
    "next": {"cursor": 10, "itemsCount": 10}
  }
}
```

- `meta.next.cursor` echoes the next `from` value; `meta.totalItems` gives the total up front.
- **End detection (verified):** requesting `from=1000` on a 22-result query returned **`data: []` (0 items) with `meta.next.cursor: null`**. So: stop when `data` is empty, or precompute the last page from `totalItems`.
- On the HTML listing page, the UI "load more" does RSC navigation; server-side it's the same `from` offset (the embedded first batch is the first 10–20 offers, but the API route gives full control).

## Filtering

URL path carries location + technology: `/job-offers/{city}/{category}` (e.g. `krakow/javascript`, `krakow/php`; use `all-locations` / no `city` param for whole Poland; `/job-offers/remote` exists for remote-only). Query string carries the rest. Verified API param names (via `/api/candidate-api/offers` — counts cross-checked against the UI facet counters):

| Filter | API param (verified) | Site URL param | Example / notes |
|---|---|---|---|
| City | `city=Krak%C3%B3w` | path segment | omit for all locations |
| Radius | `cityRadius=30` | UI radius control | km around city |
| Category | `categories=javascript` / `php` | path segment | `AI/ML` → `categories=ai` etc. |
| Published window | `publishedSinceDays=7` | `published-date=7` | 1, 7, 14, 30 |
| Working mode | `remoteWorkOptions=remote` (repeatable: `...&remoteWorkOptions=hybrid`) | `remote-work-options=remote` | `remote`, `hybrid`, `office` — OR-combined. `remote=true`, `workplaceTypes=...`, `workingModes=...` are silently IGNORED |
| Experience | `experienceLevels=senior` (repeatable, OR) | `experience-levels=senior` | `junior`, `mid`, `senior`, `manager` — verified Senior=13/22 vs UI "Senior13" |
| Contract type | `employmentTypes=b2b` | — | also `permanent`, `internship`, `mandate_contract`, `contract` |
| Work type | `workingTimes=full_time` | — | also `freelance`, `b2b_contract` |
| Salary only | `withSalary=true` | — | 16/22 offers had salary |
| Min salary | `minSalary=25000` | — | 22 → 7 results; `salaryFrom` is IGNORED |
| Language | `languages=en` / `pl` | — | |
| Skills | `attrTechTools=react`, `attrTechSkills=...`, `attrHumanSkills=...`, `attrReqDuties=...` | — | names from facet checkbox `name` attributes |
| Sorting | `sortBy=publishedAt&orderBy=descending` | UI "Sort by" | |
| Free-text search | **not identified** — `query`, `search`, `searchPhrase`, `keyword`, `title`, `q`, `s`, `phrase` all silently ignored | search box is a JS dialog; param unknown | not needed for category scraping |

Pitfall: unrecognized params are **silently ignored** (no error, same result set), so always sanity-check that a filter actually changes `totalItems`. One exception: `sortBy` **is validated** — invalid values (e.g. `lastPublishedAt`, `relevance`, `createdAt`) return HTTP 400 with `{"errors":{"SortBy":["The value '...' is not valid."]}}`. Verified valid values: `publishedAt` (default) and `salary`. There is **no way to sort by first-publication date** server-side.

## English locale — locale-agnostic API; `languages=en` filters workplace language

Live-verified 2026-12-06:

- The candidate API ignores `Accept-Language` completely: listing requests with `Accept-Language: pl-PL,pl` and with `Accept-Language: en-US,en;q=0.9` returned **byte-identical** responses, and so did an offer-detail fetch. There is no locale or translation knob — `body` comes back in whatever language the employer wrote it (body language is independent of `languages[]`, see "Job offer description").
- The site itself is English-first; nothing to negotiate.
- The only language-related request parameter is **`languages=en`** (repeatable, ISO codes): a **workplace-language filter, not a locale switch** — verified on `categories=javascript&publishedSinceDays=7`: 60 offers unfiltered → 24 with `languages=en`. OR semantics: an offer declaring both `pl` and `en` matches `languages=en` (sampled hits carried `[pl C1, en C1]`-style lists).

**English lever**: `languages=en` selects offers whose declared *spoken workplace* language includes English — a reasonable proxy for English-language jobs, but it says nothing about the body language (see the description-section caveat).

## Extracting required data from a listing (position name, company name, offer URL)

From each element of `data[]` in `/api/candidate-api/offers`:

- **Position name**: `title` — e.g. `"Senior Full-Stack Engineer (React/Node.js) — Media Products"`
- **Company name**: `companyName` — e.g. `"BRAVER IT"`
- **Offer URL**: build `https://justjoin.it/job-offer/{slug}` from `slug` — e.g. `"braver-it-senior-full-stack-engineer-react-node-js---media-products-krakow-javascript-29338814"`
- Useful extras: `guid` (stable ID), `city`, `latitude`/`longitude`, `workplaceType` (remote/hybrid/office), `experienceLevel`, `category.key`, `employmentTypes[]` (salary: `from`, `to`, `currency`, `type`, `unit`), `requiredSkills[]`, `niceToHaveSkills[]`, `languages[]`, `publishedAt`, `lastPublishedAt`, `expiredAt`, `locations[]` (multilocation variants), `isPromoted`.

## Extracting job offer content

**Single-offer JSON API (verified, plain curl, HTTP 200):**

```
GET https://justjoin.it/api/candidate-api/offers/{slug}
```

Returns the full offer object. Key fields:

- `title` — position name
- `companyName` — company
- `url` — **canonical offer URL, returned directly** (e.g. `https://justjoin.it/job-offer/braver-it-senior-full-stack-engineer-...-29338814`)
- `body` — **the full job description as HTML** (`<p>...` string; strip tags or parse for keyword matching)
- `requiredSkills` — array of `{skillId, name, level, group}` (e.g. `{name: "React", level: 4, group: "tech_tools"}`)
- `niceToHaveSkills`, `languages`, `employmentTypes` (salary), `companySize`, `informationClause`, `applyUrl`, `category.key`, `city`, `countryCode`, `workplaceType`, `experienceLevel`, `publishedAt`, `expiredAt`, `canonicalSlug`
- **`canonicalSlug` correction (live-verified 2026-12-05):** for multilocation offers, each city variant is its own canonical offer — the detail response of every variant returns `canonicalSlug == requested slug` (checked on the EPAM 3-city offer: Gdańsk, Wrocław and Kraków variants each self-canonicalize; no field points to a single "master" variant). The earlier note ("use when a multilocation slug was requested — the response tells you the canonical one") is wrong for the current API — see the multilocation caveat in the description section below.

Plain-curl check of the offer HTML page also works: `https://justjoin.it/job-offer/{slug}` returns HTTP 200 with the description text present in the raw SSR HTML (`<title>` = "position — company"), but the JSON API is cleaner.

## Job offer description (`description`)

**Live-verified 2026-12-05** (plain curl, 6 offers across 13 requests, English + Polish boards).

**The listing response carries NO description — per-offer detail fetch is REQUIRED.** Full key enumeration of one `data[]` element (30 keys: `applyFirstVariant`, `applyMethod`, `applyUrl`, `category`, `city`, `companyLogoThumbUrl`, `companyName`, `companyProfileSlug`, `employmentTypes`, `experienceLevel`, `expiredAt`, `guid`, `hybridWorkSchedule`, `isOpenToHireUkrainians`, `isPromoted`, `isRemoteInterview`, `isSuperOffer`, `languages`, `lastPublishedAt`, `latitude`, `liveStatusesEnabled`, `locations`, `longitude`, `niceToHaveSkills`, `publishedAt`, `requiredSkills`, `slug`, `street`, `title`, `workingTime`, `workplaceType`) — **no `body`, `description`, `summary`, or snippet field, not even truncated**. So unlike dates and skills (both complete at listing level), `description` costs **1 extra HTTP request per offer** (`GET /api/candidate-api/offers/{slug}`).

**`body` is the complete employer-written description, as HTML, in one blob.**

- Complete: it embeds everything the employer typed — about-us intro, responsibilities, requirements, nice-to-have, benefits ("We offer"), salary notes, contact instructions — as one HTML string. There are no separate structured fields for these sections; section headings inside `body` are plain text (e.g. "Requirements") styled via classes, not semantic markup.
- Format: HTML from a Quill editor. Observed tags across 6 bodies: only `p`, `ul`, `li`, `strong`, `em`, `br`, `a`. **Pitfall: there are no `<h1>`–`<h6>` tags — headings are `<p class="ql-header-2">` / `<p class="ql-header-3">`**; a parser looking for heading tags will find none. `<br>` appears unnormalized (`<br>`, not `<br/>`).
- Size: 3.4–8.5 KB HTML / ~3–7 KB plain text per offer (6-offer sample). Strip tags with a whitelist-aware parser or `re.sub(r'<[^>]+>', ' ', body)` + HTML-entity unescape; the raw text needs whitespace collapsing (Quill emits copious `\n`s).
- Language: mostly English; can be Polish or mixed (Polish diacritics found in 1/6 bodies). **The body language is independent of the `languages[]` field** — `languages=pl` is the spoken *workplace* language; two offers from the `languages=pl` result had fully English bodies. Don't infer body language from `languages`.

**Other description-ish fields on the detail response — classified (all 43 keys enumerated):**

| Field | Content | Belongs in `description`? |
|---|---|---|
| `body` | the full job description (above) | **yes — this alone** |
| `informationClause` | RODO/GDPR data-processing clause, Polish legal boilerplate, 0.4–1.7 KB | no — legal |
| `customConsent` | privacy-policy URL or empty string | no — legal |
| `futureConsent` | "future recruitment" consent checkbox text, or empty | no — legal |
| `companyProfileShortDescription` | company-profile blurb, HTML, sometimes empty (`""`) | no — company, not offer (optional prepend if wanted) |
| `videoUrl`, `bannerUrl`, `coverImage` | media URLs, usually `null` | no — media |

**Recommended DTO mapping:** `description = strip_html(detail.body)` — `body` verbatim if HTML is acceptable in the DTO. `informationClause`/`customConsent`/`futureConsent` are boilerplate (likely identical across a company's offers) and would only pollute keyword matching — exclude them.

**Edge cases:**

- **Multilocation offers are N separate offer objects sharing one `body`.** The EPAM 3-city offer appears in the listing as 3 elements with distinct `slug`, `guid`, `id`, `publishedAt`/`lastPublishedAt`, even distinct `requiredSkills`; each detail response has a single-element `locations[]` (its own city) and `canonicalSlug == requested slug`. `title` and `body` are byte-identical across variants (4016 chars in both Gdańsk and Kraków details). **There is no shared parent key** — dedupe description fetches by `(companyName, title)` or body hash if you don't want N identical descriptions for N locations (the detail response itself gives you no cross-variant pointer).
- **Empty/`null` `body`: not observed** (6/6 non-empty), but treat defensively — `"body" not in d or not d["body"]` is a real possibility for malformed offers.
- Fallback: the offer HTML page's JSON-LD (`JobPosting`) carries a `description` field with the same HTML, slightly normalized (`<br>` → `<br />`, 3894 vs 4128 chars on the framna offer) — usable without the JSON API but requires parsing a ~1 MB HTML page; the JSON API is cleaner.
- Cost summary: dates and skills need **0** extra requests; description needs **1 per offer** (× number of location variants). At `itemsCount=100` a full page of 302 javascript offers = up to 302 detail requests — keep the polite ~1 req/s delay (see anti-bot notes).

**Minimal recipe:**

```bash
curl "https://justjoin.it/api/candidate-api/offers/{slug}" \
  -H "User-Agent: Mozilla/5.0" | jq -r '.body'
```

## Assessing publication date

There are **two date fields, both in the listing and the detail response** — no relative strings, no conversion needed, and **no per-offer fetches required**.

- **`publishedAt`** — the **latest (re)publication timestamp**. Present in every element of the listing `data[]` AND in the offer-detail response; byte-identical in both (cross-checked for 6 offers, 2026-12-04). Format: ISO 8601 UTC with microseconds — e.g. `"2026-12-04T11:29:23.421629Z"` (parse with `datetime.fromisoformat` after replacing `Z` with `+00:00`; `jobboards.base.parse_iso_datetime` handles it).
- **`lastPublishedAt`** — the **original first-publication date** (despite the name suggesting the opposite). Also ISO 8601, also present in every listing element AND in the detail response, byte-identical in both.
- **Which field drives what (live-verified 2026-12-04 — this corrects an earlier note in this doc):**
  - **Sorting** keys on `publishedAt`: default sort `sortBy=publishedAt&orderBy=descending`; an offer renewed today sorts to the top even though it was first posted weeks ago.
  - **The `publishedSinceDays=N` filter keys on `lastPublishedAt`** (the *original* posting date), NOT on `publishedAt`. Proof: offer `istyon-...` (first published 11-24, re-published 12-04, i.e. `publishedAt` = today) is **absent** from the `publishedSinceDays=7` result (70 offers) but **present** in `publishedSinceDays=14`; a sibling offer first published 12-01 is present in the 7-day window despite the same renewal pattern. All 15 offers in the `publishedSinceDays=1` window had `publishedAt == lastPublishedAt`.
  - Practical consequence: `publishedSinceDays=N` bounds **first-publication** recency — renewed old offers do **not** sneak into the window (unlike it.pracuj.pl, where the filter keys on the renewal date). This is the correct field for "first posted within N days" scraping.

### Detecting renewals (renewed_at)

- **Fresh post ⟺ `publishedAt == lastPublishedAt`** (exactly equal, 18/100 offers in a javascript 30-day sample).
- **Renewed post ⟺ `publishedAt > lastPublishedAt`** (82/100 in the same sample; the reversed order was never observed). For renewed offers:
  - `published_at` (first publication) ← `lastPublishedAt`
  - `renewed_at` (bump) ← `publishedAt`
  - never-renewed offers: `published_at` ← `publishedAt` (== `lastPublishedAt`), `renewed_at` ← `None`.
- **Evidence that `lastPublishedAt` is the *original* posting (not merely the previous bump):**
  - Offer-page JSON-LD (`JobPosting`) `datePosted` equals `lastPublishedAt` **microsecond-exactly** for renewed offers (istyon: `2026-11-24T15:23:54.695615Z`; staffly: `2026-11-09T15:09:56.366085Z`), while their `publishedAt` is a later bump. For the fresh braver-it offer, `datePosted` == `publishedAt` == `lastPublishedAt`.
  - Renewal deltas (`publishedAt − lastPublishedAt`) cluster at whole-day multiples of the renewal cycle — 4–5, 10, 15, 20, 25, 30 days (e.g. 18 offers at exactly 15.0d, 8 at exactly 20.0d). Under a periodic bump, offers with a 20–30-day delta must have been bumped 4–6 times, yet `lastPublishedAt` still shows the original date — so it stays fixed at first publication across multiple renewals. `publishedAt` for renewed offers is typically the original timestamp shifted forward by whole days (time-of-day preserved ±seconds — e.g. staffly: `11-09T15:09:56` → `12-04T15:10:06`), consistent with a batch/planned renewal; a few offers show odd offsets (e.g. 8d 18h), likely genuine re-post actions. 82% of a 30-day sample being "renewed" indicates renewals are routine, largely automatic — **do not treat a differing `publishedAt` as a human-edited signal.**
- **Renewal history is NOT exposed**: only first publication + latest bump; intermediate bumps are invisible (no API field, no JSON-LD trace).
- **Ordering caveat for consumers:** the API stream is ordered by `publishedAt` (renewal), so renewed offers resurface at the top of the stream carrying old first-publication dates — the stream is **not** sorted by first publication, and `sortBy=lastPublishedAt` is rejected (400). If the scraper maps `published_at ← lastPublishedAt` and yields in API order, early termination on `published_at` is unsound mid-batch (a renewed offer at the head has an old first-publication date). Two sound options: (a) set `publishedSinceDays` equal to the consumer's staleness threshold and simply drain the whole window (the filter already bounds first-publication recency), or (b) collect the batch and re-sort by `lastPublishedAt` before yielding.
- **Companion fields:**
  - `expiredAt` — ISO 8601, posting-window end, equal to JSON-LD `validThrough`. **Variable, not a fixed formula** (an earlier note here claimed `publishedAt + 30 days`): staffly = `lastPublishedAt + 30d` to the microsecond (`2026-11-09T15:09:56.366085Z` → `2026-12-09T15:09:56.366085Z`), while istyon = `2027-02-21T22:59:59.999999Z` (≈ 79d after the bump, end-of-day style). Treat it as opaque.
- **Fallbacks (not needed, but available):**
  - Offer page HTML JSON-LD (`application/ld+json`, `JobPosting` schema) contains `"datePosted"` — exactly equal to `lastPublishedAt` (verified on fresh and renewed offers).
  - Recency proxy without trusting the fields: `publishedSinceDays=N` enforces the first-publication window server-side; combined with `sortBy=publishedAt` the API order is the board's own "effective recency" order.
- **Caveats:** no day-level-only or epoch variants seen anywhere — the value is precise to microseconds. `publishedAt` alone overstates novelty for renewed offers (82% of a 30-day sample); `publishedAt != lastPublishedAt` is the renewal detector.

## Extracting the technology stack (technology_stack)

**The listing response is complete — per-offer detail fetches are NOT needed for skills.**

From each element of `data[]` in `/api/candidate-api/offers`:

- **Required technologies:** `requiredSkills[]` — array of `{skillId, name, level, group}` (e.g. `{name: "React", level: 4, group: "tech_tools"}`).
- **Optional technologies:** `niceToHaveSkills[]` — same object shape (e.g. `{name: "Docker", level: 1, group: "tech_tools"}` for the clurgo devops offer).
- Both keys are present on **every** listing element (100/100 in probing), though either can be an empty array. `niceToHaveSkills` is sparsely used by employers (0/100 javascript, 1/100 devops offers had any).
- **Verified identical to the detail response** (2026-12-04): for 6 offers (fresh + renewed, incl. one with 5 required + 5 nice-to-have), `requiredSkills` and `niceToHaveSkills` from the listing matched `/api/candidate-api/offers/{slug}` exactly — every `skillId`, `name`, `level`, `group`. The detail response adds no skill data beyond what the listing carries.
- The historical justjoin `skills` / `markers` top-level arrays are **gone** in the current candidate API — don't look for them.

**Recommended mapping:** `technology_stack = [s.name for s in requiredSkills + niceToHaveSkills if group filter passes]`, deduped. Filter by `group` — not all skills are technologies:

| `group` value | Meaning | Example values | Include in stack? |
|---|---|---|---|
| `tech_tools` | concrete technologies | `SQL`, `Git`, `TypeScript`, `Playwright`, `Node.js` | **yes** |
| `tech_skills` | broader tech competencies | `CI/CD`, `REST API`, `AI`, `API` | **yes** |
| `null` / missing | employer free-text entries | `Claude Code / AI-assisted programming`, `Supabase`, `Angular 21`, `Monorepo` | **yes** (still technologies) |
| `human_skills` | soft skills | `Problem Solving`, `Team Leadership`, `Rozwiązywanie problemów` | no |
| `languages` | spoken languages | `English`, `German` | no (also duplicated in the separate `languages[]` field) |
| `req_duties` | responsibilities | `maintenance` | no |

`level` (1–5) is seniority-of-knowledge, not relevance — irrelevant for stack extraction. Skill `name`s are mostly English but can be Polish (esp. human skills); free-text (`group: null`) names are uncontrolled.

## Minimal effort approach (recommended recipe with example curl commands)

**1) List offers (JSON, one request per category — page through with `from`):**

```bash
curl "https://justjoin.it/api/candidate-api/offers?city=Krak%C3%B3w&cityRadius=30&categories=javascript&publishedSinceDays=7&sortBy=publishedAt&orderBy=descending&itemsCount=100" \
  -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
```

- If `len(data) < totalItems`, fetch again with `from=<len so far>` until `data` is empty (`meta.next.cursor: null`).
- Drop `city`/`cityRadius` for all-Poland; change `categories=php` etc. Multi-filter: `&experienceLevels=mid&experienceLevels=junior&remoteWorkOptions=remote&withSalary=true&minSalary=25000`.

**2) For each offer, get full content (JSON — only if the description body is needed; dates and skills are already complete from the listing):**

```bash
curl "https://justjoin.it/api/candidate-api/offers/braver-it-senior-full-stack-engineer-react-node-js---media-products-krakow-javascript-29338814" \
  -H "User-Agent: Mozilla/5.0"
```

- Extract: `title`, `companyName`, `url` (canonical), `body` (HTML description → keyword whitelist/blacklist). Dates (`publishedAt`/`lastPublishedAt`) and skills (`requiredSkills`/`niceToHaveSkills`) are identical in the listing — no need to fetch detail for `renewed_at` or `technology_stack`.

**3) Loop:** iterate `from += itemsCount` until empty page. No JS execution, no cookies, no tokens needed.

## Anti-bot / effort notes

- **Plain curl succeeds everywhere**: listing page HTML (200), offers API (200 `application/json`), single-offer API (200) — tested repeatedly from a residential Polish IP with and without a browser User-Agent (a request without any UA header also returned 200 + real data).
- No challenge pages, no 403s, no CAPTCHAs observed. Cloudflare is in front (`server: cloudflare`) but `cf-cache-status: DYNAMIC` with no bot-management blocks during probing.
- **No cookies, tokens, or special headers required.** The API sets `session-id`/`ghost-id` cookies in responses but works fine without sending any.
- No `rate-limit`/`retry-after` headers observed; `api-supported-versions: 1.0` header present. **Untested under load** — keep a polite delay (~1 req/s) and re-check for 429s if scaling up. Stealth/proxies presumably unnecessary.
- Keep a realistic `User-Agent` anyway as cheap insurance; it was accepted without issue.
- Risk note: this is a public, versioned candidate API (`api-supported-versions: 1.0`) but undocumented; param/endpoint changes are possible — validate `totalItems` sanity checks in the scraper.

## Query construction & value enumeration (2026-12-06)

Live-probed 2026-12-06 (plain curl, ~70 requests, no blocks). Focus: the query surface per dimension, whether valid value vocabularies can be enumerated programmatically, invalid-value behavior, and the URL-grammar-vs-API gap. Baselines used throughout: all-Poland `publishedSinceDays=7` → `totalItems` **2344**; `categories=javascript&publishedSinceDays=7` → **60**; no `publishedSinceDays` (all time) → **10000** (a hard cap, see traps).

### Q1 — Query surface per dimension (verified + corrections)

| Dimension | API param | Multi-value | Value format (verified) |
|---|---|---|---|
| Technology | `categories` | repeatable, **OR** (`js=60` + `php=6` → `js&php=66`) | lowercase slug, **case-sensitive** (`categories=JAVASCRIPT` → 0!) |
| City | `city` | **single-valued only** — repeating keeps the FIRST value silently (`city=krakow&city=warszawa` → 624 = krakow alone); CSV → 0 | **case-insensitive + accent-tolerant**: `krakow` = `Krakow` = `Kraków` = `KRAKOW` → all 624. URL slug (ascii, hyphenated) works directly — no display-form table needed |
| Work mode | `remoteWorkOptions` | repeatable, **OR** (`remote=30` + `hybrid=27` → 57) | lowercase, **case-sensitive** (`REMOTE` → 0). Matches `workplaceType` exactly (`remoteWorkOptions=remote` → 30/30 offers have `workplaceType=="remote"`) |
| Seniority | `experienceLevels` | repeatable, **OR** (`senior=33` + `manager=3` → 36) | lowercase, **case-sensitive** (`SENIOR` → 0). **6 valid values**, not 4: `intern, junior, mid, senior, manager, c_level` |
| Recency | `publishedSinceDays` | single | **any integer 1..90** (`2`→277, `3`→695, `31`→6229, `89`→10000 all work; `91`+ → HTTP 400). Absent → all-time with `totalItems` capped at 10000 |

Corrections to earlier notes: the previously documented experience-level set (junior/mid/senior/manager) misses `intern` and `c_level`; `publishedSinceDays` is not restricted to the UI buckets {1,7,14,30} but is bounded above at 90.

### Q2 — Enumerating the vocabularies programmatically

**One request enumerates seniority + work mode (+ employment, working time, languages, skills):**

```bash
curl -s "https://justjoin.it/api/candidate-api/offers/facets/count" \
  -H "User-Agent: Mozilla/5.0" | jq '.experienceLevels'
# → [{"key":"intern","count":47},{"key":"junior","count":675},{"key":"mid","count":6593},
#    {"key":"senior","count":11976},{"key":"manager","count":908},{"key":"c_level","count":383}]
```

The facets response (no params, ~11 KB) has exactly 8 groups: `workplaceTypes` (office/hybrid/remote/**mobile** — mobile currently 0 offers), `employmentTypes` (b2b/permanent/mandate_contract/contract/internship/freelance), `workingTimes`, `experienceLevels` (6), `languages` (33 ISO codes with counts), `publishedSinceDays` (buckets 1/7/14/30), `skillGroups`, and `skillGroupValues` — a **complete skill taxonomy** per group, each entry `{key, count, id, labelPl, labelEn}` (e.g. tech_tools Python/SQL/AWS/… with counts). **There are NO categories or cities groups** — same 8 keys no matter what filter params are passed. Facets also *respect* filter params (e.g. `?city=lodz` shrinks the experienceLevels sum 19682→707), giving per-context conditional counts. Caveat: facet counts are computed over all offers and do **not** equal listing `totalItems` (facet key "7" says 4407 while a 7-day listing says 2344 — the listing filter keys on `lastPublishedAt`, facet counts appear keyed on the renewal date) — treat them as advisory.

**Sitemaps enumerate technologies + cities (URL slugs — the same values the API accepts):**

```bash
curl -s https://justjoin.it/robots.txt   # → Sitemap: https://justjoin.it/sitemaps/{active-jobs,categories,core-pages,locations,locations-categories,top-locations,top-companies}.xml
curl -sL https://justjoin.it/sitemaps/categories.xml          # 302-redirects to public.justjoin.com CDN — must follow redirects
curl -sL https://justjoin.it/sitemaps/locations.xml           # same; index → /sitemaps/locations/part0.xml
```

- `categories.xml` → **24 category slugs**: `admin ai analytics architecture c data devops erp game go java javascript mobile net other php pm python ruby scala security support testing ux`. Non-obvious: `c` (C/C++), `go` (Golang), `net` (.NET/C#), `data`, `ai`, `game`, `mobile` (no kotlin/swift/flutter), **no rust, no node** (under javascript), no aws/cloud (devops).
- `locations.xml` → **134 city slugs**, e.g. `bialystok bielsko-biala czestochowa dabrowa-gornicza gdansk gdynia gorzow-wielkopolski katowice krakow lodz lublin poznan ruda-slaska rzeszow szczecin warszawa wroclaw zielona-gora …` — ascii-folded lowercase, multiword with hyphens. **Trap: includes foreign cities** (`amsterdam, barcelona, berlin, brno, budapeszt, copenhagen, dublin, dusseldorf, frankfurt, hamburg, kijow, londyn, madryt, monachium, paryz, praga, stuttgart, wieden`) — a Poland-only config needs its own city list or an explicit allowlist.
- `locations-categories.xml` → only **768** city×category pairs (the subset with live offers) — use `locations.xml`/`categories.xml` for the full vocabularies, not this one.
- `/sitemap.xml` and `/sitemap_index.xml` do **not** exist as XML — they return a normal 1.7 MB HTML page (soft-fallback); only the `/sitemaps/*.xml` paths from robots.txt are real.
- Derive-from-listing (`data[].city`, `data[].category.key` — shape `{"key":"java","parentKey":null}`) works but needs paging through ~10k capped offers; unnecessary given the sitemaps. Fallback vector: any listing-page SSR HTML embeds the full filter UI as server-rendered checkboxes (`id="experienceLevels-intern"`, `id="remoteWorkOptions-remote"`, `id="employmentTypes-b2b"`, …) — one HTML fetch yields the closed value sets.

### Q3 — Invalid values per dimension (danger classification)

Verified against a same-query-without-the-param baseline:

| Probe | Result vs baseline | Class |
|---|---|---|
| `categories=cobolxyz` (js base 60) | **0** — not 60, not an error | (iii) 0-results, indistinguishable from valid-but-no-matches |
| `categories=JAVASCRIPT` (base 60) | **0** | (iii) — case-sensitivity turns a "valid" word into a silent zero |
| `city=Atlantis` (base 2344) | **0** | (iii) |
| `city=Krakow` ascii vs `Kraków` | identical 2333 — spelling tolerant | n/a (no danger) |
| `experienceLevels=ceo` (js base 60) | **0** | (iii) |
| `remoteWorkOptions=teleport` (js base 60) | **0** | (iii) |
| `publishedSinceDays=abc` | **HTTP 400** `{"errors":{"PublishedSinceDays":["The value 'abc' is not valid."]}}` | (i) explicit error |
| `publishedSinceDays=91`/`999` | **HTTP 400** with a **misleading body**: `"Items count cannot exceed 90 (provided: 999)","instance":"/candidate-api/justjoinit/offers"` | (i) explicit error (don't be fooled by the message — it's the publishedSinceDays bound; `itemsCount` itself accepts ≥200) |
| unknown param NAMES (`limit`, `page`, `q`…) | silently ignored (unchanged totals) — the 2026-12-04 finding stands | (ii) DANGEROUS, applies to names only |

**Refinement of the 2026-12-04 pitfall note:** "unrecognized params are silently ignored" holds for param *names* only. Unrecognized param *values* are NOT ignored — they return 0 results with HTTP 200. The worst case is still silent: a typo'd or wrongly-cased *value* yields an empty scrape that looks like "no jobs match".

**No filter echo exists**: the listing response has exactly `data` + `meta` (`from`, `totalItems`, `prev`, `next`) — nothing echoes the applied filters. The only validation oracle is `sortBy`/`publishedSinceDays` (HTTP 400) and vocabulary membership known from sitemaps/facets.

**Łódź anomaly (stored-spelling variants):** employers type the primary city as `"Łódź"` **or** ascii `"Lodz"` (6/100 sampled offers on a title-case query). Totals are spelling-dependent: `city=lodz` → 682, `city=Łódź` → 682, `city=LODZ` → 682, but `city=Lodz` → **886** (the title-case ascii string additionally matches the ascii-stored offers). No single spelling provably returns the union; if per-city totals matter, be aware city matching also strings-matches employer-typed variants.

### Q4 — URL grammar vs API: the slug→display mapping is NOT needed

- The API accepts the **ascii URL slug directly** as the city param — verified for all 12 hardcoded cities plus fold-lossy ones: `krakow`≡`Kraków` (2333), `wroclaw`≡`Wrocław` (2121), `lodz`≡`Łódź` (682), `bialystok`≡`Białystok` (204), `gdansk`, `gdynia`, `poznan`, `katowice`, `lublin`, `bydgoszcz`, `szczecin`, plus `czestochowa` (8), `ruda-slaska` (1, multiword hyphen form works; `Ruda%20Slaska` also works), `zielona-gora` (44). Case-insensitive + accent-fold-tolerant in both directions. **The hardcoded `_CITY_SLUGS` table in `pipeline/jobboards/justjoin_it.py` is unnecessary — and harmful:** it raises `ValueError` for any slug outside its 12 entries, although the API would accept all 134 sitemap cities as-is.
- Category path segment == `categories` value exactly (24 slugs above).
- The URL grammar carries dimensions the current parser ignores. The SSR flight payload of `https://justjoin.it/job-offers/krakow/javascript?remote-work-options=remote&experience-levels=senior&published-date=30` confirms kebab-case site params map to camelCase API params, and the page renders canonical hrefs like `/job-offers/krakow/javascript?experience-levels=senior&published-date=30`. Present in the grammar: `published-date`, `experience-levels`, `remote-work-options`, `employment-type`, `working-time`, `with-salary`, `min-salary`, `language`. Also `/job-offers/remote` and `/job-offers/remote/{category}` exist as a remote-only pseudo-city path.

### Verdict — design (A) arbitrary user URLs vs (B) canonical dimensions

**Verdict: (B) is the better fit for justjoin.it, and it is fully automatable.** Every dimension is a closed, programmatically enumerable vocabulary (facets endpoint → seniority/work-mode/employment/languages/skills in ONE request; sitemaps → 24 categories + 134 cities in THREE requests; `publishedSinceDays` any int 1..90). Query generation from canonical dimensions is trivial and every generated value is valid by construction.

**(A) is more feasible than the current code assumes** — city slugs and category segments can be passed straight through to the API with zero translation — but it inherits silent failure modes: query params must be renamed kebab→camelCase and validated (unknown *names* are silently dropped, so `experience-level=senior` in a handcrafted URL silently scrapes ALL seniorities), wrongly-cased values silently return 0 offers, repeated `city` values silently keep only the first, and an unknown city slug that today raises `ValueError` would instead silently return 0 if merely passed through. Design (A) would need the exact same vocabulary tables as (B) just to *diagnose* user mistakes — at which point generating the URLs (B) is the smaller, safer system.

**Top traps (both designs):**
1. Invalid/wrong-case *values* → HTTP 200 with 0 results — validate against the enumerated vocabularies before scraping; never treat `totalItems: 0` as "no jobs".
2. Unknown param *names* silently ignored — a typo'd filter name means unfiltered (too many) results, not an error.
3. `city` is single-valued; first occurrence wins on repeat (silent).
4. `publishedSinceDays` bounded 1..90 (HTTP 400 beyond, with a misleading "Items count" error message); **without it `totalItems` caps at 10000** — always set a recency window for complete scraping.
5. Sitemap city vocabulary includes 18 foreign cities — a Poland-only pipeline needs an explicit allow/deny list.
6. `Łódź` totals depend on the spelling variant used (682 vs 886).
7. Facet counts ≠ listing totals (different date keying) — never use facets to predict exact result counts.
