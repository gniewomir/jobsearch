# nofluffjobs.com — scraping reconnaissance

Investigation date: 2026-12-04. All evidence gathered via plain `curl` (no JS execution, no cookies, no proxies).

## How listings/jobs are rendered

- Angular SPA **with full server-side rendering (Angular Universal)**. Listing URLs return HTTP **200** with real, pre-rendered job cards in the raw HTML (~143 KB). Example: `https://nofluffjobs.com/pl/krakow/TypeScript?sort=newest&criteria=seniority%3Dmid,senior` → 200, `content-type: text/html; charset=utf-8`, `server: Apache`, `x-powered-by: Express`, served via **AWS CloudFront** (`x-cache: Miss from cloudfront`, POP `WAW51-P6`). **No Cloudflare, no challenge pages.**
- Raw HTML contains 20 offer links per page in the shape `href="/pl/job/<slug>"` (e.g. `href="/pl/job/senior-front-end-developer-react-onerail-poland-krakow-1"`). Dynamic `<title>` (e.g. `Praca TypeScript | Praca IT | Kraków | Najnowsze oferty z widełkami wynagrodzeń | No Fluff Jobs.`) confirms SSR.
- However, the site is backed by a **clean public JSON API** under `https://nofluffjobs.com/api/...` (same origin, no auth for reads) — this is the recommended path:
  - `GET /api/posting` → **all live postings in ONE response** (`{"postings": [...15769 items...], "totalCount": 15769, ...}`, ~121 MB gzipped-transfer, ~120 MB JSON). Each item already has: `id`, `name` (company), `title` (position), `url` (slug), `technology`, `category`, `seniority`, `location.places[]`, `salary` (`from`/`to`/`type`/`currency`/`period`), `fullyRemote`, `posted` (unix ms), `regions`.
  - `POST /api/search/posting` → filtered + paginated search (details below).
  - `GET /api/posting/{id}` → full single-offer JSON (details below).
  - Client bundle evidence: `main.js` contains `search(B,$){... this.http.post("/api/search/posting",K(B),{params:ne,headers:Ae}) ...}` with `Content-Type: application/postingSearch+json`; the body serializer is `K=F=>pick(F,["rawSearch","criteriaSearch","withoutPostingsData"])` and `prepareSearchParams` adds query params `page`, `sort`, `withSalaryMatch`, `includeNoSalary` (+`limit` for search, `pageFrom`/`pageTo`/`pageSize` for infinite variant with `Content-Type: application/infiniteSearch+json`).
  - An Angular HTTP interceptor silently appends **required** query params `salaryCurrency` (e.g. `PLN`) and `salaryPeriod` (**`MONTH`** — note: `MONTHLY` gets 400/500s) to every `/api/search/*` call.

## Pagination (advancing + end detection)

Two options:

**Option A (recommended): no pagination at all.** `GET https://nofluffjobs.com/api/posting` returns every live posting (~15.7k) in a single JSON document. Filter/segment client-side. End detection trivial: it's one response.

**Option B: POST search API.**

```bash
curl -sS -X POST \
  'https://nofluffjobs.com/api/search/posting?page=2&limit=20&salaryCurrency=PLN&salaryPeriod=MONTH' \
  -H 'Content-Type: application/postingSearch+json' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  -H 'Accept: application/json' \
  --data '{"rawSearch":"city=krakow seniority=mid,senior"}'
```

- Advancing: query params `page` (**1-based**) and `limit` (page size, default 20, values up to 30+ accepted).
- Response (HTTP 200, `application/json`): `totalCount`, **`totalPages`**, `postings[]`, `criteriaSearch`, `rawSearch` (canonical echo of your criteria string), `locationCriteria`, `divs`.
- Verified for `city=krakow seniority=mid,senior`: `totalCount: 538, totalPages: 27`; page=1 → 20 items, page=2 → 20 items (different), page=27 → 18 items (last partial page), page=28 and page=999 → **200 with `postings: []`** (no error).
- End detection: stop when `page > totalPages` OR `len(postings) == 0` OR `len(postings) < limit`.
- The SSR HTML route also accepts `?page=N`, but the raw HTML mixes in shared/recommended offer links (page=2 contained all 20 page-1 links plus 20 new ones; page=999 still returned 200 with 100 links from recommendation sections), so HTML pagination is unreliable — use the JSON API.

## Filtering

Filtering happens via the **`rawSearch` criteria string** in the POST body. Multiple filters are **space-separated**; multiple values per filter are **comma-separated**. Syntax: `key=value1,value2`. Verified keys (echoed back in response `criteriaSearch`):

| Key | Example | Result |
|---|---|---|
| `seniority` | `seniority=mid,senior` | 538 hits (with city=krakow) |
| `city` | `city=hybrid,krakow` | accepts `remote`, `hybrid`, city slugs (`krakow`, …) |
| `requirement` (tech skill) | `requirement=TypeScript` | 1649 hits; `keyword=TypeScript` auto-maps to requirement |
| `category` | `category=frontend` | 384 hits |
| `company` | `company=Software Mansion` | parsed as `company=software` + `keyword=mansion` (multi-word falls back to keyword search, totalCount 1) |
| others (from JS bundle) | `salary`, `country`, `province`, `employment`, `jobLanguage`, `jobPosition`, `id`, `keyword` | present in `criteriaSearch` object; `jobLanguage` live-verified 2026-12-06 — ISO codes only, filters server-side, non-ISO values crash with HTTP 500 (see "English locale") |

Other filters via query params: `sort=NEWEST` (matches `?sort=newest`), `region`, `withSalaryMatch=true`, `includeNoSalary=false`. Salary display via `salaryCurrency=PLN&salaryPeriod=MONTH` (**required**; missing `salaryCurrency` → 400 `"Required parameter 'salaryCurrency' is not present."`, wrong `salaryPeriod=MONTHLY` → 500, correct is `MONTH`).

The user-facing URL `?criteria=seniority%3Dmid,senior` decodes exactly to a rawSearch string (`seniority=mid,senior`), so URL → API body mapping is trivial.

## English locale — `jobLanguage=en`: the only server-side language filter among these boards

Live-verified 2026-12-06:

- **`rawSearch` supports `jobLanguage=<ISO 639-1 code>` and it filters server-side**: `city=krakow seniority=mid,senior` → 501 hits; adding `jobLanguage=en` → 472; `jobLanguage=pl` → 155; `jobLanguage=de` → 4. The applied value is echoed in `criteriaSearch.jobLanguage`. Sum(en)+sum(pl) > total ⟹ offers can carry multiple declared languages (OR matching).
- **Value vocabulary is strict ISO codes**: `english` and `angielski` do not filter-and-ignore — they **crash the search with HTTP 500 "Internal server error"** (same failure family as `salaryPeriod=MONTHLY` → 500). Use `en`, `pl`, `de`, …
- **Semantics caveat**: the filter keys on the employer-*declared* job-language field, not the body language — 5/5 sampled `jobLanguage=en` hits had `recruitment.languages: []` with English bodies, and per "Job offer description" the declared languages never predict body language anyway. Treat `jobLanguage=en` as "offers declaring English", not "offers written in English".
- No other locale surface: `Accept-Language: en-US,en;q=0.9` and `?language=en` on `GET /api/posting/{url}` → **byte-identical** responses; no EN UI — `https://nofluffjobs.com/en` redirects into `/pl/…` (the stray `en` path segment even gets rewritten into `?criteria=keyword=en`, i.e. the URL grammar treats it as a keyword, not a locale). The leading path segment of site URLs is the locale and only `pl` is valid.

**English lever**: add `jobLanguage=en` to the `rawSearch` string (e.g. `"city=krakow seniority=mid,senior jobLanguage=en"`) for a genuine server-side English filter — with the declared-vs-body caveat above.

## Extracting required data from a listing (position name, company name, offer URL)

From either listing source, each posting object has:

- **position name**: `title` (e.g. `"Senior Front-End Developer (React)"`)
- **company name**: `name` (e.g. `"OneRail Poland Sp. z o.o."`)
- **offer URL**: build from the **`url` field** → `https://nofluffjobs.com/pl/job/<url>`; `GET /api/posting` items also have `location.places[].url` with the same slug. The offer page confirms canonical: `rel="canonical" href="https://nofluffjobs.com/pl/job/senior-front-end-developer-react-onerail-poland-krakow-1"`. **Caveat (2026-12-04): use `url`, not a slugified `id`** — the two can differ. Example: id `frontend-developer-mindbox-Kraków` but url `frontend-developer-mindbox-krakow-9` (disambiguation suffix); fetching `/api/posting/frontend-developer-mindbox-krakow` (id-derived slug) returns `{"status":"DOES_NOT_EXIST"}`, the `url` slug works.
- Bonus fields for categorization: `technology`, `category`, `seniority` (array: `["Senior"]`), `fullyRemote` (bool), `salary` (`from`, `to`, `type` = `b2b`/`permanent`, `currency`, `period`), `location.places[].city`, `posted` (unix ms), `regions`.
- **renewal date**: `renewed` (nullable epoch ms) — see "Assessing renewal date (renewed_at)" below.
- **technology stack (partial only)**: `tiles.values[]` entries with `"type": "requirement"` — hard-capped at 3 values, no optional techs; see "Assessing technology stack" below.

From SSR HTML instead: each card is an `<a href="/pl/job/<slug>">` with the position title in the link text and company name in an adjacent element — doable but strictly worse than the JSON.

## Extracting job offer content

`GET https://nofluffjobs.com/api/posting/<slug>` (slug = the listing item's **`url` field**, NOT a slugified `id` — see the caveat above) → HTTP 200, `application/json`, one rich document. Verified structure:

- **position name**: `title`; **company name**: `company.name`
- **canonical URL**: `postingUrl` / `defaultUrl` (slug; prepend `https://nofluffjobs.com/pl/job/`)
- **full description (HTML)**: `details.description` (HTML string, e.g. 1101 chars starting `<p><b>Why Join OneRail Poland?</b></p>...`)
- other content useful for keyword filtering: `requirements.description` (HTML), `requirements.musts[]` / `nices[]` (arrays of `{value, type}` — e.g. `['React','JavaScript','TypeScript','MobX','Jest']`), `specs.dailyTasks[]`, `benefits.benefits[]`, `benefits.officePerks[]`, `essentials.contract`, `essentials.originalSalary.types.{permanent,b2b}.{range,period}`, `basics.{seniority,technology,category}`, `location.{places,remote,hybridDesc}`, `recruitment.languages[]`, `posted`, `expiresAt`, `status`.

The plain offer HTML page is also fully SSR'd (200, ~607 KB, contains the description text — e.g. "Why Join OneRail Poland" appears 6×) with a canonical link, so HTML scraping of offers is viable as a fallback.

## Job offer description (`description`)

Investigated live 2026-12-05 (33 detail responses sampled: 3 via `city=krakow seniority=mid,senior`, 30 via `city=warszawa`; plain `curl`, no anti-bot friction — see "Anti-bot / effort notes").

**Not available at listing level.** Full key enumeration of a `POST /api/search/posting` item (same shape as `GET /api/posting` items): `category, flavors, fullyRemote, help4Ua, highlighted, id, location, logo, name, onlineInterviewAvailable, posted, reference, regions, renewed, salary, searchBoost, seniority, technology, tiles, title, topInSearch, url` — **no description-ish key whatsoever**. A per-offer detail fetch (`GET /api/posting/{url}` — the `url`-slug caveat from "Extracting job offer content" applies) is **unavoidable**: one extra HTTP request per offer, ~10–17 KB JSON each. This is the *same single fetch* as the technology-stack recipe ("Assessing technology stack"), so `technology_stack` and `description` share one request.

**All description-ish fields in the detail response, classified** (33/33 responses had a `details` and a `requirements` object):

- **Prose HTML → belong in a `description` DTO value** (exactly two fields):
    - `details.description` — the employer's **main description**, rendered on the offer page as the "Opis oferty" section. Canonical proof: the SSR page's JSON-LD `JobPosting.description` (`@graph` node) is **byte-identical** to `details.description` (verified on `scrum-master-safe-verita-hr-krakow`, 197 chars both).
    - `requirements.description` — the "Opis wymagań" section: narrative requirements complementing `musts[]`/`nices[]` (the tag lists render separately as "Obowiązkowe"/"Miłe gdyby mają"… i.e. structured skill chips, not prose).
- **Testimonial chrome → exclude**: `details.position`, `details.quote`, `details.quoteAuthor` — a hiring-manager quote block, populated only rarely (2/33, 3/33 respectively), all usually `""`.
- **Structured extras → exclude** (keep as typed data if ever needed): `requirements.musts[]`/`nices[]`, `specs.dailyTasks[]` (plain-string array, "Zakres obowiązków" — 0/33 empty but still structured), `benefits.benefits[]` (11/33 empty) / `benefits.officePerks[]`, `essentials.contract` / `essentials.originalSalary`, `methodology[]` (`{name, values[]}`), `recruitment.*`, `recruitmentProcess.stages[]`.

**Recommended composition** — join the two prose fields with a horizontal-rule separator, skipping empties:

```
description = "<hr>".join(x for x in (details.description, requirements.description) if x)
```

This mirrors the on-page section order ("Opis oferty" → "Opis wymagań") and keeps the value valid HTML. Both inputs are prose HTML fragments — **loose markup**: nested `<span>`s (often `<span><b>…</b></span>` wrappers), `<ul>`/`<li>`, `<h3>` inside `<ul>` observed, plus literal newlines and emoji (`🔹`) — so strip/sanitize rather than parse strictly if re-rendering. No `lang` attributes.

**Size & reliability** (33 details, 2026-12-05): `details.description` 197–3,979 chars (median ~1,030), `requirements.description` 294–2,244 (median ~1,060); combined 491–5,964 chars (median ~2,130). **Both fields were present and non-empty in 33/33 offers** — far more reliable than the structured siblings (3/33 had `musts: []`, 19/33 `nices: []`, 11/33 `benefits.benefits: []`; e.g. `senior-project-manager-healthcare-ework-group-warszawa` has `musts: []`/`nices: []` yet both prose fields fully populated). Code defensively anyway — empties were never observed but are schema-wise possible.

**Language: per-offer, mixed board.** 19/33 sampled descriptions contained Polish diacritics, 14/33 were English. Do NOT infer language from `recruitment.languages[]`/`requirements.languages[]` (e.g. `junior-net`-style PL offers can list only `en`); detect from the text itself or leave untagged.

**Recipe** (shared with the tech-stack fetch — one request fills both DTO fields):

```bash
curl -sS "https://nofluffjobs.com/api/posting/java-developer-in-test-performance-load-testing-j-labs-software-specialist-krakow" \
  -H 'Accept: application/json' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
# jq: .details.description + "<hr>" + .requirements.description
```

**DTO mapping (implemented 2026-12-06, revised same day)**: `JobOffer.description` mirrors the offer page's sections, in the page's own order, each under its site heading (fixed chrome of the /pl/ pages — headings live-verified 2026-12-06 on the Addepto offer, in this order): `<h2>Opis wymagań</h2>` + `requirements.description` → `<h2>Zakres obowiązków</h2>` + `specs.dailyTasks` as `<ul>` → `<h2>Opis oferty</h2>` + `details.description` → `<h2>Metodologia</h2>` + `methodology[]` as `<ul>` of "name: values" → `<h2>Udogodnienia w biurze</h2>` + `benefits.officePerks` as `<ul>` → `<h2>Benefity</h2>` + `benefits.benefits` as `<ul>`. Empty sections are skipped, like the page hides empty panels. Excluded: musts/nices chips ("Obowiązkowe"/"Mile widziane" — covered by `technology_stack`) and the structured panels `essentials` ("Szczegóły oferty"), `specs.workProfile` ("Podział czasu pracy") and `benefits.equipment` ("Sprzęt"). One detail fetch per offer, shared with `technology_stack`. Fallback if the API ever gates: the SSR offer page's JSON-LD `JobPosting.description` carries `details.description` verbatim (main section only).

## Assessing publication date

Publication dates are available as **absolute epoch-milliseconds timestamps** in both the listing responses and the offer-detail response — no relative-date parsing needed.

**Listing responses** (`GET /api/posting` items and `POST /api/search/posting` `postings[]` items):

- `posted` — unix epoch **milliseconds**, absolute, second-level precision. Example: `1796048011574` → `2026-11-30T14:13:31Z` (original publication date).
- `renewed` — renewal/refresh date, also epoch ms, nullable — NOT a publication date; covered in "Assessing renewal date (renewed_at)" below.

**Offer-detail response** (`GET /api/posting/{id}`):

- `posted` — epoch ms, same value as in the listing (example: `1795096309500` → `2026-11-19T13:51:49Z`; re-verified 2026-12-04, identical to the listing `posted` on 7/7 offers probed).
- `renewed` — **always `null` in practice** (7/7 offers probed on 2026-12-04, including offers whose listing `renewed` was non-null and days old; persisted under a cache-buster query param, so not a CDN-staleness artifact). The detail response **cannot supply the renewal date** — listing only.
- `postedOrRenewedDaysAgo` — integer, **relative**, day-level precision = days since renewed-else-posted (verified: an offer posted 15 days earlier but refreshed the same morning returned `0`; one refreshed 3 days earlier returned `3`). Coarse display helper only; don't use it when `posted`/`renewed` are available.
- `expiresAt` — ISO 8601 date-time string (e.g. `"2027-01-03T23:59:59"`) — offer expiry, not publication, but useful as a sanity bound (offers live ~45 days).
- `analytics.lastBump` / `lastBumpType` / `emissionDay` — ad-bump metadata, NOT publication dates (verified `lastBump: 0` on an offer published weeks earlier); ignore.

**Semantics**: `posted` is the original publication date, identical in listing and detail responses. `renewed` (listing only) is a later re-publication/refresh date — see the next section.

## Assessing renewal date (renewed_at)

Available **only at listing level** — top-level `renewed` on each posting item, present in BOTH `GET /api/posting` and `POST /api/search/posting` responses. Unix epoch **milliseconds**, nullable. Verified on the full live snapshot (15,917 items, 2026-12-04):

- `renewed` is a **stored timestamp of the offer's last re-publication/refresh**, not a value computed at read time — 10,253 offers carry values that lag the snapshot time by 1–14 days (e.g. `junior-net-developer-netcompany-poland-warsaw-3`: posted `2026-11-25T10:20:40Z`, renewed `2026-12-01T10:20:40Z` — nothing since, for 3 days).
- **Two flavours**:
    - **anniversary-aligned** (the vast majority): `renewed = posted + N·24h` with the **millisecond-exact time-of-day preserved** — automatic refreshes firing at the original posting time. Example: `frontend-developer-mindbox-krakow-9`: `posted: 1794839908774` (`2026-11-16T14:38:28Z`), `renewed: 1796395108774` (`2026-12-04T14:38:28Z`, +18d exact).
    - **off-grid** (672/15,917 ≈ 4%): arbitrary business-hours timestamps, presumably manual/batch renewals — e.g. `senior-manual-tester-rits-center-warszawa-1`: posted `2026-11-19T12:28:56Z`, renewed `2026-12-04T09:58:21Z` (+14.9 days, not aligned). Off-grid times cluster in the working day (09:00 UTC is the single most common minute).
- `renewed > posted` holds universally (0 violations in 15,917 items; minimum observed gap = exactly 24h) and `renewed` is never in the future.
- `renewed: null` means **never refreshed yet** — all 962 null items in the snapshot were <1.8 days old (none older than 2 days), i.e. `null` ⟹ effectively a fresh posting.
- Refresh cadence varies per offer (lag = snapshot-time − renewed spans 0–14 days: ~4k offers refreshed within the last 24h, long weekly-ish tails; most never refreshed again after the last stored value). So a non-null `renewed` reliably means "the offer was re-pushed at that exact moment" — but the push is usually an automated refresh, not an editorial change.

**Detail endpoint does not mirror it**: see above — `renewed` is `null` on the detail endpoint even when the listing value is non-null. `postedOrRenewedDaysAgo` on the detail response is the only (indirect) corroboration there.

**Extraction recipe**: `renewed_at = parse_epoch_ms(renewed)` when non-null, else `None`; `published_at = parse_epoch_ms(posted)`. **No per-offer detail fetch needed** — and none is possible, the detail response can't supply it.

**Sorting caveat**: `?sort=NEWEST` orders by `coalesce(renewed, posted)` descending, NOT by `posted` — a null-renewed offer posted 3h ago sorts *below* offers posted weeks ago that were refreshed that morning (verified: in a 30-item NEWEST page, two fresh null-renewed offers sat at positions 28–29, under offers up to 18 days old). The bulk `GET /api/posting` response is not sorted at all. So the yielded stream is not newest-by-first-publication; consumers must re-sort client-side or size the staleness window accordingly.

## Assessing technology stack

**Listing level is NOT sufficient** for the full stack — a per-offer detail fetch is required.

**Listing payload** (both `GET /api/posting` and `POST /api/search/posting` items):

- `technology` — single main technology per offer (e.g. `"C++"`, `"Java"`), classification only.
- `tiles.values[]` — display tiles; entries with `"type": "requirement"` carry technology names, but the array is **hard-capped at 3 values** (histogram over 15,917 live offers: 404 items with 0, 493 with 1, 688 with 2, 13,370 with 3; never more). They are exactly the **first 3 must-haves** (`musts[0:3]`) of the offer — verified against details: `software-engineer-verita-hr-krakow` tiles `["Java","Spring","Kafka"]` = `musts[0:3]` of 8 musts; `frontend-developer-mindbox-krakow-9` tiles `["HTML","CSS","JavaScript"]` = `musts[0:3]` of 9 musts. **Optional (nice-to-have) technologies never appear in the listing.**

**Detail payload** (`GET /api/posting/{url-slug}`) — the full stack:

- `requirements.musts[]` — required technologies, array of `{"value": "Java", "type": "main"}`.
- `requirements.nices[]` — optional technologies, same shape (e.g. `["CI/CD","JavaScript","TypeScript","React"]`).
- Both can be empty (verified: an Engineering Operations offer had `musts: []`, `nices: []` — its listing tiles had no `requirement` entries either). `requirements.description` (HTML) also exists.

**Verification listing vs detail (4 offers)**: tiles == `musts[0:3]` in every case; where an offer has ≤3 musts total (e.g. XTB C++: musts `["C++"]`, nices `[]`) the listing happened to be complete — but there is no way to know at listing level whether the 3 tiles are all the musts, and nices are always missing.

**Recipe**: `technology_stack = [m.value for m in requirements.musts] + [n.value for n in requirements.nices]` from `GET /api/posting/{url}` — **one detail fetch per offer is unavoidable** for the full required+optional stack. If only the required subset matters, listing tiles are free but truncated to the first 3 musts.

**Fallbacks** (verified, if a date field were ever missing):

- The SSR offer page embeds **JSON-LD** with `"datePosted": "2026-11-19"` (ISO date, day-level precision) — same day as the API's `posted`.
- No `<time>` elements found in the offer HTML; sitemap lastmod not checked (unnecessary given API coverage).
- `sort=newest` ordering itself is a crude recency proxy (renewals included).

## Minimal effort approach (recommended recipe with example curl commands)

1. **One request gets the whole board**: `curl -sS --compressed https://nofluffjobs.com/api/posting` (~121 MB JSON, 15,769 offers) → filter locally on `seniority`/`technology`/`location`/`title`. The payload includes `posted` + `renewed` (all dates needed) and `tiles.values` (top-3 musts only — full tech stack needs step 3). If that's too heavy, use the search API (step 2) to pull only matching slices.
2. **Filtered search** (538 matching offers in 27 pages):

```bash
curl -sS -X POST \
  'https://nofluffjobs.com/api/search/posting?page=1&limit=20&salaryCurrency=PLN&salaryPeriod=MONTH' \
  -H 'Content-Type: application/postingSearch+json' \
  -H 'Accept: application/json' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  --data '{"rawSearch":"city=krakow seniority=mid,senior"}'
# loop page=2,3,... until page > totalPages or postings empty
```

3. **Full offer content per shortlisted job**:

```bash
curl -sS https://nofluffjobs.com/api/posting/senior-front-end-developer-react-onerail-poland-krakow-1 \
  -H 'Accept: application/json'
# → title, company.name, postingUrl, details.description + requirements.description (→ description DTO value,
#   see "Job offer description (`description`)"), requirements.musts/nices, etc.
```

Minimal headers: any realistic `User-Agent` worked; `Content-Type: application/postingSearch+json` is required only for the POST search; no cookies, no tokens, no auth.

## Anti-bot / effort notes

- Plain curl with a normal browser User-Agent gets **200 + real content on every endpoint tried** (HTML pages, all-listings API, search API, offer API). No Cloudflare, no JS challenge, no captcha, no login.
- Auth-requiring endpoints exist (`/api/named-criteria` → **401**) but nothing needed for scraping is gated.
- Server sets cookies (`country_iso=PL`, `nfj_new_user=true`) — informational, not required (all API calls succeeded without sending them back).
- Rate limits: a burst of 25 back-to-back search POSTs → **25× 200**, no throttling, no 429s. Behavior under sustained heavy load unverified — keep a polite delay (~1 req/s) and you're far below any observed limit.
- No IP blocking observed from a residential Polish IP; proxies/stealth presumably unnecessary.
