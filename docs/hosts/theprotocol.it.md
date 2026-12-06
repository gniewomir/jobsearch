# theprotocol.it — scraping reconnaissance

Investigation date: 2026-12-04. All evidence gathered by live probing with `curl` and a real Chromium browser (to pass the site's Cloudflare challenge and inspect network traffic).

## How listings/jobs are rendered

- The public site `theprotocol.it` is a **Next.js (SSR) application** (not a pure CSR SPA). Listing pages contain a `__NEXT_DATA__` JSON blob (~125 KB) with the full first page of results under `props.pageProps.offersResponse`.
- **Plain curl on the main domain is blocked by Cloudflare**: `GET /filtry/...` returns `HTTP/2 403`, `server: cloudflare`, `cf-mitigated: challenge`, body = the "Just a moment..." JS challenge page. The same applies to `/sitemap_index.xml`, `/sitemaps/...` and offer pages (`/szczegoly/praca/...` → 403). Only `/robots.txt` bypasses the challenge.
- **However, the real backend API lives on a separate subdomain that is NOT challenged: `apus-api.theprotocol.it`** (discovered from browser network calls; the site also sends telemetry to `tracker.pracuj.pl` — the site belongs to Grupa Pracuj).
- Endpoints observed (from browser XHR log, all JSON):
  - `GET  https://apus-api.theprotocol.it/csrf-token` → 200, sets `_stemantiforgery` + `XSRF-TOKEN` cookies (ASP.NET Core antiforgery; tokens look like `CfDJ8...`)
  - `POST https://apus-api.theprotocol.it/offers/_search?pageNumber=2&orderby.field=Relevance&pageSize=50` → 200 `application/json` (this is the listing API; the SSR page embeds the identical JSON in `offersResponse`)
  - `GET  https://apus-api.theprotocol.it/offers/{id}` → 200 `application/json` (full offer details)
  - `POST https://apus-api.theprotocol.it/offers/ai-badges`, `POST .../offers/_search/rangeBox` — auxiliary, not needed
- Response headers from the API: `gp-origin: az-aks`, `cf-cache-status: DYNAMIC`, `server: cloudflare` — Cloudflare is in front but with no JS challenge on this host.

## Pagination (advancing + end detection)

Pagination is a query-parameter page model on `POST /offers/_search`:

- URL params: `pageNumber` (1-based), `pageSize` (max **50**; values >50 are silently reset to 25), `orderby.field`, `orderby.direction`.
- **`orderby.field` correction (2026-12-04, live-verified)**: only `Relevance` is accepted as a distinct value. Any other name (`PublicationDate`, `Date`, `Salary`, or plain nonsense) is **silently remapped to the server default `LastRefreshDateUtc`**. The response's `orderBy` echo reveals the effective field (e.g. `{"field": "LastRefreshDateUtc", "direction": "desc"}`), so there is no way to sort strictly by first-publication date — the default sort is by an internal *refresh* timestamp that can be newer than `publicationDateUtc` (see the renewal section below).
- The response contains a pagination block:
  ```json
  "page": {"number": 2, "size": 50, "count": 2},
  "offersCount": 97
  ```
  i.e. `page.count` = total number of pages, `offersCount` = total matching offers, `offers` = array for the requested page (max 50 items).
- Verified advancing: `pageNumber=1` → 50 offers; `pageNumber=2` → 47 offers (97 total, matches `page.count: 2`).
- **End detection (verified)**: requesting a deliberately too-high page returns `HTTP 200` with `"offers": []` and unchanged `page.count` (tested `pageNumber=99` → 200, empty array, 293-byte body). So stop when `offers` is empty or when `pageNumber > page.count`. A missing-cookie request instead returns `401`, which must not be confused with end-of-data.

## Filtering

Filters are sent as a **JSON body** on `POST /offers/_search` (URL path on the site like `/filtry/javascript;t/senior,mid;p/?et=java&et=.net` is just SEO packaging of the same filter model). Exact body captured from the browser for the example URL:

```json
{
  "typesOfContractIds": [],
  "positionLevelIds": [18, 4],
  "cities": [],
  "workModeCodes": [],
  "onlyWithProjectDescription": false,
  "expectedTechnologies": ["JavaScript"],
  "niceToHaveTechnologies": [],
  "excludedTechnologies": ["Java", ".NET"],
  "regionsOfWorld": [],
  "keywords": [],
  "specializationsCodes": [],
  "isSupportingUkraine": false,
  "fromExternalLocations": false
}
```

- `positionLevelIds` mapping (from `__NEXT_DATA__.props.pageProps.dictionary.positionLevels`, i.e. site's own dictionary): `trainee=1, assistant=3, junior=17, mid=4, senior=18, expert=19, lead=5, manager=20, head=6, executive=21`.
- `expectedTechnologies` / `excludedTechnologies` / `niceToHaveTechnologies` take display names, e.g. `"JavaScript"`, `"Java"`, `".NET"` (this is what the URL params `?et=java&et=.net` map to — `et` = excluded technologies).
- `keywords` is a full-text search field (tested `["react"]` → 144 results).
- Empty filter body returns the whole board: `offersCount: 4115`, `page: {size: 25, count: 165}` (as of 2026-12-04).
- The response echoes the applied filters in a `filters` object (e.g. `expectedTechnologies: ["JavaScript"]`, `excludedTechnologies: ["Java", ".NET"]`).
- The full filter dictionary (contracts, locations, workModes, regions, technologies, specializations) is embedded in the SSR page under `__NEXT_DATA__.props.pageProps.dictionary` (needs a browser to fetch, or use known values / one-off extraction).

### `/filtry/` URL grammar → filter body (live-verified 2026-12-04)

The SEO path is a `;`-separated segment grammar. Segment → body field:

| URL piece | `POST /offers/_search` body field |
|---|---|
| `/filtry/{tech}` | `expectedTechnologies: [<display name>]` (slug→display, e.g. `javascript`→`"JavaScript"`) |
| `;t/{levels}` | `positionLevelIds` (comma-separated urlNames → ids) |
| `;p/{city}` | `cities: [<urlName>]` (e.g. `krakow`) |
| `;p/zdalna` | `workModeCodes: ["home-office"]` (the `;p/` slot holds either a city or the remote-mode slug) |
| `;wp/{modes}` | `workModeCodes` (comma-separated: `zdalna`, `hybrydowa`, `stacjonarna`) |
| trailing bare `;rw` | `fromExternalLocations: true` |
| `?et={slug}` (repeatable) | `excludedTechnologies` |
| `?sort=date` | no-op — see below |

Live-verified details:

- `workModeCodes` mapping (from the site's own dictionary): `zdalna`→`home-office`, `hybrydowa`→`hybrid`, `stacjonarna`→`full-office`.
- `cities` accepts the URL slug directly — the API resolves urlNames (`"krakow"` ≡ `"Kraków"`, identical counts live-verified). Do NOT send `{"displayName":...,"urlName":...}` objects — the API then collapses the whole city filter and returns the entire board (4153 offers observed).
- **`;rw` ⇒ `fromExternalLocations: true`** (proven by exact title-set + order match with the live page). With a city filter this additionally admits offers that have *no* workplace in that city but can be done remotely: JavaScript senior+mid, Kraków, hybrid/onsite gives 26 offers with `false` and 30 with `true` — the 4 extras have no Kraków workplace at all but offer `zdalna`. Omit `;rw` from a URL to scrape strictly city-located offers.
- The `filters` echo omits `positionLevelIds` and `workModeCodes` entirely — don't expect them there.
- `?sort=date` is a no-op: the effective sort is the default `LastRefreshDateUtc` desc, identical to sending no `orderby` at all. URLs *without* a `sort` param are sorted by the site with `orderby.field=Relevance` (echoed in `orderBy`) — same result set, different order. The scraper sends no `orderby` for every URL (always freshest-first), which matches `sort=date` URLs exactly and satisfies the newest-first contract for the rest.
- Verified example — `/filtry/javascript;t/senior,mid;p/krakow;wp/hybrydowa,stacjonarna;rw?sort=date`:
  `{"positionLevelIds":[18,4],"cities":["krakow"],"workModeCodes":["hybrid","full-office"],"expectedTechnologies":["JavaScript"], … "fromExternalLocations":true}` → `offersCount: 30`, exactly the same 30 titles in the same order as the live SSR page. For `/filtry/javascript;t/senior,mid;p/zdalna;rw?sort=date` the body is `workModeCodes:["home-office"], cities:[], fromExternalLocations:true` → 41 offers, also an exact live-page match.
- City filtering matches offers that list the city among *any* of their locations (multi-city offers), with the `;rw`/remote caveat above.
- Listing `workModes` strings are localized inconsistently across offers (`"hybrid"`/`"hybrydowa"`, `"full office"`/`"stacjonarna"`, `"remote"`/`"zdalna"`) — cosmetic only; use the canonical `workModeCodes` above for filtering and don't pattern-match on the raw strings.


## English locale — no negotiation; per-offer `language` only

Live-verified 2026-12-06: **there is no way to ask the API for English content, and no server-side language filter.**

- `Accept-Language: en-US,en;q=0.9` on `POST /offers/_search` → **byte-identical** response to a request without it (same 3,861 `offersCount`, same language mix: 20 `en` / 30 `pl` in the first 50).
- `Accept-Language: en` on `GET /offers/{id}`, and `?languageCode=en` / `?language=en` query params on it → **byte-identical** detail responses.
- A `language` (string) or `languages` / `languageIds` / `languageCodes` (array) field added to the `_search` JSON body is **silently dropped**: full-board `offersCount` unchanged, no error, no trace in the `filters` echo — the filter model has no language facet.
- All employer text and section titles come back in the offer's own authored language (detail `language` field, `pl`/`en`), keyed by the offer, not by the request.

**The only English lever is client-side**: every listing element carries `language` (`"pl"`/`"en"`) — filter `offers[]` on `language == "en"` after fetching. No translated variant of a PL offer is obtainable.

## Extracting required data from a listing (position name, company name, offer URL)

From each element of `offers[]` in the `POST /offers/_search` response (also identical to `offersResponse.offers` in `__NEXT_DATA__`):

| Required datum | JSON field |
|---|---|
| Position name | `title` (e.g. `"Programista (K/M)"`) |
| Company name | `employer` (e.g. `"WB Electronics S.A."`) |
| Offer URL | `offerUrlName` → canonical URL is `https://theprotocol.it/szczegoly/praca/{offerUrlName}` (e.g. `.../szczegoly/praca/programista-k-m-skarzysko-kamienna,oferta,01000000-a71c-250c-5ff9-08df3f2bbdfa`) |
| Stable offer id | `id` (UUID, also used for the details API call) |
| Technology stack (`technology_stack`) | `technologies` — flat string array, e.g. `["GitHub Enterprise", "GitHub Actions", "Git", "Python", "Bash", "PowerShell", "Terraform", "Docker"]`. **Caveat: contains ONLY the required/expected technologies** (verified: identical, in order, to the detail's `technologies.expected`); optional and OS technologies are absent — see "Technology stack" below. |
| Renewal date (`renewed_at`) | **not available** — the listing element has no renewal field at all (only `publicationDateUtc`, which is the *initial* publication date). Detail-level fallback: `publicationDetails.lastPublishedUtc` — see "Renewal / refresh date" below. |

The details response also contains the absolute `offerUrl` field, so you can take the canonical URL from there as well. Other useful listing fields: `technologies`, `positionLevels`, `workplace` (city/region), `workModes`, `salary` (often null on theProtocol), `publicationDateUtc`. Full key set of a listing element (enumerated 2026-12-04, live): `id, groupId, title, employer, employerId, logoUrl, offerUrlName, aboutProject, workplace, positionLevels, typesOfContracts, technologies, new, publicationDateUtc, lastCall, language, salary, workModes, immediateEmployment, isSupportingUkraine, addons, isFromExternalLocations, badges, alpha` — note the absence of any renewal/refresh/updated field.

## Technology stack (`technology_stack`)

Live-verified 2026-12-04 by comparing listing elements with their `GET /offers/{id}` details:

- **Listing `offers[].technologies` = required (expected) technologies ONLY.** In all 7 fully-compared offers the flat string array was identical — same names, same order — to the detail's `technologies.expected[].name`. Example: `["Unix", "Linux", "Shell", "SQL", "Python"]`.
- **Optional technologies are NOT in the listing.** Offer `01000000-11a8-ec8d-de22-08df52216219` (Technical Support Engineer): listing `technologies` = the 5 expected ones; the detail adds `optional: [Airflow, Kafka, Zookeeper, Disaster Recovery]` and `os: [Linux]` — none of these appear in the listing. Confirmed at scale: `POST /offers/_search` with `niceToHaveTechnologies: ["Kafka"]` matched 216 offers, and none of the top ones showed Kafka in their listing `technologies` (they carry it under `optional`). `os` entries (Windows/Linux) are likewise never in the listing array.
- Since `JobOffer.technology_stack` wants required AND optional technologies, **the listing alone is insufficient — fetch `GET /offers/{id}` and union `technologies.expected[].name` + `technologies.optional[].name`** (add `os[].name` separately only if you also want operating systems). If only listing-level data were acceptable, `offers[].technologies` is a clean required-only subset.
- An empty listing array does NOT mean the offer has no stack: ~13/50 offers on page 1 had `technologies: []`, yet one probed such offer had `optional: [Active Directory]`, `os: [Windows]` in the detail.
- Names are dictionary display names, not normalized: `"Apache Kafka"` vs `"Kafka"`, `"SAP HCM (Human Capital Management)"` — treat them as opaque strings.
- Filter caveat: `expectedTechnologies` matches required techs; but `niceToHaveTechnologies` is NOT strictly "optional" — it also matched an offer that had `Apache Kafka` among *expected* and an empty optional list, so don't infer required/optional from filters; the detail's `technologies` object is ground truth.

## Extracting job offer content

`GET https://apus-api.theprotocol.it/offers/{id}` (no cookies needed — verified 200 with plain curl) returns rich JSON (~15–35 KB), including:

- `attributes.title.value` — position name; `attributes.employer.name` — company; `offerUrl` — canonical URL.
- **`textSections`** — array of `{type, plainText, elements}`: the **full description as plain text**, split into semantic sections: `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `about-project`, `technologies-expected`, `technologies-os`, `about-us-description`, `development-practices`, `recruitment-stages`, etc. `plainText` is title + items joined with `", "` — **no newlines/bullets**, so it is comma-mushed for real prose (see the `description` section below); `elements` holds the individual bullet/paragraph items (the clean source).
- `technologies` — `{expected: [{name}], optional: [{name}], os: [{name}]}` — clean lists for keyword categorization.
- `jsonSections` — stringified nested JSON with the same content in a structured model (dictionary-driven), plus `attributes.employment` (position levels, contract types, `salaryDetails`), `attributes.workplaces`, `publicationDetails`, `logo.uri`.

So no HTML parsing is needed at all — but do NOT concatenate `textSections[].plainText` verbatim (comma-mush, see below); build the description from `textSections[].elements` per the "Job offer description (description)" section.

## Job offer description (`description`)

Live-verified 2026-12-05 by fetching 1 listing page (50 offers) + 3 offer details from `apus-api.theprotocol.it` with plain curl. Bottom line: **the full description costs 1 extra HTTP request per offer (`GET /offers/{id}`)** — the listing's `aboutProject` is NOT a teaser but a complete copy of one section only.

### Section inventory — `textSections[].type` values actually observed

`about-project`, `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `about-us` OR `about-us-description`, `technologies-expected`, `technologies-optional`, `technologies-os`, `recruitment-stages`, `about-us-gallery` (prior recon also saw `development-practices`). 7–10 sections per offer in the samples; sections are simply absent when the employer didn't fill them — an offer without a project description has no `about-project` section at all (13/50 offers on page 1). **Array order is not stable across offers** (sometimes `technologies-*` first, sometimes `responsibilities`) — order explicitly by `type`.

### `plainText` format — correction (2026-12-05)

`plainText` is exactly `sectionTitle + ", " + join(elements, ", ")` (verified across 26 sections; with empty `elements` it degenerates to `sectionTitle + ", "`, e.g. `about-us-gallery` → `"This is how we work, "` with `elements: []`). Consequences:

- **No newlines, no bullet markers**; bullets/paragraphs routinely contain commas, so concatenating `plainText` values produces an unreadable comma-merged blob (`"...Service Desk;, zarządzanie komputerami, serwerami i urządzeniami mobilnymi;,"`). The 2026-12-04 claim "concatenate plainText for the full offer text" is corrected accordingly.
- `elements` is the clean per-item list: one string per bullet/paragraph (`multi-paragraph` sections like `about-us` can contain `""` empty-string paragraph separators — strip them or map to blank lines). Every observed element was a plain string.
- Localized section titles ("O projekcie" / "About the project") live in `jsonSections` — but `jsonSections` is a **stringified JSON split into single characters**: `''.join(jsonSections)` then `json.loads` → array of `{sectionType, title, subSections[], model{modelType, bullets/paragraphs}}`. `textSections` is its flattened equivalent, so there is no reason to touch it for the description.

### Listing `aboutProject` — complete `about-project` copy, free of charge

`offers[].aboutProject` is an **array of paragraph strings, byte-identical to the detail's `about-project.elements`** (verified on both sampled offers that have one, incl. an 11-paragraph one). Not truncated — but it is only that single section, not a description substitute. `aboutProject: []` ⇔ no `about-project` section in the detail (matches the `onlyWithProjectDescription` filter flag). Language is per offer (`pl`/`en` — detail `language` field; the sampled PL offer had PL text, EN offers EN text).

### Recommended composition for `JobOffer.description`

From the detail response, join with real newlines (skip absent sections; order explicitly by `type`):

1. `about-project`
2. `responsibilities`
3. `requirements-expected`
4. `requirements-optional`
5. `offered`
6. `benefits`
7. `about-us` / `about-us-description`
8. `development-practices` (if present)

**Skip** `technologies-expected`/`technologies-optional`/`technologies-os` (duplicated by `technology_stack`, see "Technology stack"), `recruitment-stages` (hiring process, not the job), `about-us-gallery` (boilerplate gallery caption, always `elements: []`). Per section: `"\n".join(e for e in elements if e)`; separate sections with a blank line; optionally prefix each with its localized title. Edge cases: `""` separators inside `elements` (strip); `textSections`/`plainText` were never empty in 26 sampled sections, but treat both as possibly-empty defensively.

### Minimal recipe

```bash
curl -sS 'https://apus-api.theprotocol.it/offers/01000000-add4-584c-ecca-08df52d3f69b' \
  -H 'User-Agent: Mozilla/5.0 ...' \
| python3 -c '
import json, sys
d = json.load(sys.stdin)
order = ["about-project", "responsibilities", "requirements-expected", "requirements-optional",
         "offered", "benefits", "about-us", "about-us-description", "development-practices"]
secs = {s["type"]: s for s in d["textSections"]}
print("\n\n".join("\n".join(e for e in secs[t]["elements"] if e)
                 for t in order if t in secs))'
```

**DTO mapping (implemented 2026-12-06, revised same day)**: `JobOffer.description` is rebuilt from `jsonSections` — the same render model the offer page uses — so each section is headed by its per-offer title (titles localized by the offer's language and employer-customized, e.g. "Takie dajemy możliwości rozwoju" for training-space, the company name for about-us; sections are identified by `sectionType`, **never by matching title text**), with subsections inline. **The jsonSections ARRAY order does not match the rendered page** — the site applies a fixed layout order (live-verified 2026-12-06 across four offer pages, PL and EN): `requirements` (the "Wymagania" block — technologies + narrative render together there) → `responsibilities` → `about-project` → `work-organization` → `development-practices` → `additional-module` (repeatable, custom titles like "Our values") → `offered` → `training-space` → `benefits` → recruitment-stages → about-us; the composition sorts by that order, appending rare/unknown types at the end. Skipped: the whole `technologies` parent (= technology_stack), `recruitment-stages`, and `about-us-gallery` subsections. Model types render via the shared `render_section_model` helper (pipeline/jobboards/base.py; same shape as it.pracuj.pl's `offer.sections[]` — multi-paragraph, bullets, open-dictionary, percentages). `jsonSections` is stringified JSON split into single characters — `"".join` then `json.loads`; on absence/parse failure the flat textSections composition (`elements` joined per section, `_DESC_SECTION_ORDER`) is the fallback. Cost: 1 extra HTTP request per offer (`GET /offers/{id}`). Pace detail fetches ≥2 s apart (Cloudflare 1010 risk — see "Anti-bot / effort notes"). **Revised later the same day: the composition emits HTML, not flat plain text** — section/subsection titles as `<h2>`/`<h3>` tags, content HTML-escaped, and the flat fallback wraps each section in a `<p>` — so the consumer's markdownify pass (pipeline/cli.py) renders titles as `##`/`###` markdown headings with blank-line separation (the earlier plain-text composition lost all section separation there).

## Assessing publication date

Publication dates are available as **absolute ISO 8601 UTC timestamps** in **both** the listing and the offer-detail responses — no relative strings ("2 dni temu"), no HTML scraping, no fallbacks needed.

**Listing** (`POST /offers/_search` → each `offers[]` element):
- `publicationDateUtc`: e.g. `"2026-11-10T13:08:38.087"` — ISO 8601 with millisecond precision, UTC (per field name; no explicit timezone suffix in the listing variant).
- Verified to be the **original posting date**: for offer id `01000000-a71c-250c-5ff9-08df3f2bbdfa` the listing value `2026-11-10T13:08:38.087` exactly matches the detail response's `dateOfInitialPublicationUtc`.
- Related coarse flags in the listing: `new` (bool — "Nowa" badge, recent offer) and `lastCall` (bool — offer about to expire).

**Offer detail** (`GET /offers/{id}` → `publicationDetails`):
```json
{
  "dateOfInitialPublicationUtc": "2026-11-10T13:08:38.087Z",
  "lastPublishedUtc":            "2026-11-10T13:08:38.087Z",
  "archivizationDateUtc":        "2026-12-10T22:59:59Z",
  "new": false,
  "active": true
}
```
- `dateOfInitialPublicationUtc` — original posting date, ISO 8601 with `Z` suffix, ms precision.
- `lastPublishedUtc` — last (re)publication date; **in all 10 offers probed (2026-12-04) it equaled `dateOfInitialPublicationUtc`** — including 4 offers that demonstrably *had* been refreshed server-side (see the renewal section below), so a refresh/bump does not necessarily update this field. No offer with `lastPublishedUtc != dateOfInitialPublicationUtc` was ever observed; its semantics as a renewal date remain unverified. Prefer `dateOfInitialPublicationUtc` for "when it was posted".
- `archivizationDateUtc` — expiry timestamp (observed exactly 30 days after publication on both samples; offers run for 30 days). Can back-derive the publication date (minus 30 days) if the other fields were ever missing.

**Sorting as recency proxy — corrected (2026-12-04)**: `orderby.field=PublicationDate` is silently remapped to the server default `LastRefreshDateUtc`, so it does NOT sort strictly by first publication. The earlier "verification" (first result minutes-old) actually exercised the default refresh sort. The default sort is still a deterministic *freshness* signal, but a refreshed older offer can rank above newer first-publications.

**Reliability/caveats**:
- Dates are absolute and precise (ms) — no day-level truncation observed.
- The listing's `publicationDateUtc` is the *initial* publication date, not the last update — verified equal to the detail's `dateOfInitialPublicationUtc` in every offer compared. Renewals are NOT observable at listing level; see the next section.
- Fallbacks exist but are unnecessary (and mostly blocked): the offer pages' HTML on the main domain (potential JSON-LD `datePosted`, `<time>` elements) sits behind the Cloudflare challenge, and sitemaps (potential `lastmod`) are challenged too. If only the listing API were used, `new`/`lastCall` badges plus the default `LastRefreshDateUtc` sorting give coarse recency ordering for free.

## Renewal / refresh date (`renewed_at`)

Investigated live 2026-12-04 — bottom line: **`renewed_at` is not obtainable at listing level, and is only *possibly* obtainable per-offer from the detail endpoint.**

- **No renewal field in the listing element.** Full key enumeration (above) plus grepping the raw listing JSON for `lastPublished`/`renew`/`updated`/`refresh`/`bump`/`lastMod` returns zero hits. The only date is `publicationDateUtc` (= initial publication).
- **The board demonstrably refreshes offers, but the refresh value is not exposed anywhere.** The server's default listing sort is the internal `LastRefreshDateUtc` (see the `orderBy` echo; unknown `orderby.field` values fall back to it), and it diverges from `publicationDateUtc`: in the 2026-12-04 default-order listing, offers published `2026-12-03T08:42`, `…T09:51`, `…T10:05`, `…T19:50` ranked ABOVE offers published `2026-12-04T11:00`–`14:28` — i.e. those old offers had a newer internal refresh timestamp. Yet no API response (listing element or offer detail) contains that timestamp's value.
- **Detail-level fallback**: `GET /offers/{id}` → `publicationDetails.lastPublishedUtc`. Probed 10 offers including the 4 refresh-anomalies above — in every one it EQUALED `dateOfInitialPublicationUtc`. So the only API-visible candidate for a renewal date has never been observed to differ, and refresh-driven re-ranking does not update it. Whether a genuine employer "renewal" would update `lastPublishedUtc` is **unverified** (no such offer observed).
- **Recommendation for `JobOffer.renewed_at`**: leave it `None` from listing-only scraping; if details are fetched anyway (needed for the full technology stack), set `renewed_at` from `publicationDetails.lastPublishedUtc` **only when it differs from `dateOfInitialPublicationUtc`**, else `None`. There is no other renewal signal — `new` is just a recency badge, `lastCall` means near-expiry.

## Minimal effort approach (recommended recipe with example curl commands)

1. **Get antiforgery cookies once per session** (required for `_search`; cheap, no rate limits observed):
   ```bash
   curl -sS -c cookies.txt 'https://apus-api.theprotocol.it/csrf-token' \
     -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
   XSRF=$(awk '$6=="XSRF-TOKEN" {print $7}' cookies.txt)
   ```
2. **Search listings** (repeat with `pageNumber=1..page.count`, `pageSize=50`):
   ```bash
   curl -sS -b cookies.txt \
     -X POST 'https://apus-api.theprotocol.it/offers/_search?pageNumber=1&orderby.field=Relevance&pageSize=50' \
     -H 'User-Agent: Mozilla/5.0 ...' -H 'Content-Type: application/json' \
     -H "X-XSRF-TOKEN: $XSRF" \
     --data '{"typesOfContractIds":[],"positionLevelIds":[18,4],"cities":[],"workModeCodes":[],"onlyWithProjectDescription":false,"expectedTechnologies":["JavaScript"],"niceToHaveTechnologies":[],"excludedTechnologies":["Java",".NET"],"regionsOfWorld":[],"keywords":[],"specializationsCodes":[],"isSupportingUkraine":false,"fromExternalLocations":false}'
   ```
   → gives `title`, `employer`, `offerUrlName`, `id`, `page.count`, `offersCount`. Stop when `offers` is empty.
3. **Fetch each offer's content** (no cookies needed):
   ```bash
   curl -sS 'https://apus-api.theprotocol.it/offers/01000000-a71c-250c-5ff9-08df3f2bbdfa' -H 'User-Agent: Mozilla/5.0 ...'
   ```
   → `attributes.title.value`, `attributes.employer.name`, `offerUrl`, and full text from `textSections[].plainText` + `technologies.expected/optional`.

Total: **one endpoint for listing + one endpoint for details**, plain `curl`, no JS execution, no HTML parsing, ~83 requests to enumerate the whole board (4115 offers / 50 per page + 1 request per offer).

## Anti-bot / effort notes

- **Main domain (`theprotocol.it`) is protected by a Cloudflare JS challenge** (`cf-mitigated: challenge`, 403 "Just a moment...") — plain curl (any path: listing page, offer page, sitemaps) fails. Headless browser with JS execution would be required to scrape HTML — do NOT go down this path.
- **API subdomain `apus-api.theprotocol.it` has no challenge**: plain curl with a browser User-Agent works (200 + real JSON). No CAPTCHA, no signed headers.
- `_search` POST requires the antiforgery pair: `_stemantiforgery` cookie + matching `X-XSRF-TOKEN` header, obtained from `GET /csrf-token`. Missing/omitting them → `401` with empty body. `GET /offers/{id}` needs no cookies at all.
- No IP blocking observed. A burst of 15 back-to-back search POSTs returned 200 every time (no 429); rate-limit behavior under heavy sustained load is unverified, but `__cf_bm` (Cloudflare bot management cookie) is set, so aggressive parallelism could eventually trip it — keep request rate modest and re-fetch `/csrf-token` if a 401/403 appears.
- **Transient Cloudflare `error code: 1010` ban (observed live 2026-12-04)**: a burst of ~10–15 rapid `GET /offers/{id}` requests in quick succession triggered `HTTP 403` with body `error code: 1010` ("access banned based on your browser's signature" — a TLS-fingerprint WAF rule, same family as it.pracuj.pl's gate) on *all* detail fetches, while `POST /offers/_search` kept returning 200. The ban lifted by itself after a few minutes. `curl_cffi` with `impersonate='chrome'` (already used for it.pracuj.pl) bypassed it immediately. So: pace per-offer detail fetches (needed anyway for the full technology stack), and switch to curl_cffi/impersonation if 1010s appear.
- Stealth/proxies: **not needed** as long as you use the API subdomain.

## Query construction & value enumeration (2026-12-06)

Investigated 2026-12-06 by live probing `apus-api.theprotocol.it` with plain curl (browser UA; ~40 polite requests, `pageSize=1` for count probes). Full board baseline that day: **`offersCount: 3861`**. Context: evaluating design (A) parse arbitrary user URLs vs (B) generate queries from canonical dimensions (technologies, cities, work modes, seniority).

### Q1 — query surface per dimension (re-verified, unchanged)

All filter dimensions travel as **JSON body fields on `POST /offers/_search`** — the `/filtry/...` URL is SEO packaging only (segment grammar in the section above, still valid):

| Dimension | Body field | Value format | Live-verified 2026-12-06 |
|---|---|---|---|
| Technology | `expectedTechnologies` / `excludedTechnologies` / `niceToHaveTechnologies` | display name, **case-insensitive** (`"JavaScript"` ≡ `"javascript"`, both → 149) | ✅ |
| City | `cities` | urlName (`"krakow"`) or display name (`"Kraków"`) — both → 535; **objects → DANGEROUS, see Q3** | ✅ |
| Work mode | `workModeCodes` | English code (`home-office`/`hybrid`/`full-office`); Polish urlName `"zdalna"` → **0** (not accepted); numeric `1` → 0 | ✅ |
| Seniority | `positionLevelIds` | numeric id (trainee=1, assistant=3, junior=17, mid=4, senior=18, expert=19, lead=5, manager=20, head=6, executive=21) | ✅ |

### Q2 — value enumeration: the API has a public dictionary endpoint

**`GET https://apus-api.theprotocol.it/dictionary/{name}`** — no cookies, no browser UA, no antiforgery needed (200 with curl defaults). The route exists but is undocumented; a wrong name leaks the full list:

```
$ curl -sS 'https://apus-api.theprotocol.it/dictionary/cities'
Unknown dictionary name: cities. Valid values are: workModes, contractTypes, locations,
positionLevels, technologies, specializations
```

(HTTP 400 for unknown dictionary names; 404 only for unknown top-level paths.) Per-dimension verdict:

| Dimension | Enumerable? | Vector + shape |
|---|---|---|
| Technologies | **Yes** | `GET /dictionary/technologies` → **302 entries** `{"code": "75", "name": ".NET", "isFavorite": true}` — `name` is exactly the `expectedTechnologies` value (display names, opaque: `"Apache Kafka"`, `"SAP HCM (Human Capital Management)"`, `"COBOL"`). |
| Work modes | **Yes** | `GET /dictionary/workModes` → 3 entries `{"code": "home-office", "name": "zdalna"}` — `code` is the filter value. |
| Specializations | **Yes** | `GET /dictionary/specializations` → ~25 entries `{"code": "backend", "name": "Backend"}` — `code` is the filter value. |
| Cities | **Partially / open dictionary** | `GET /dictionary/locations` → only **21 popular cities** `{"code": "282", "name": "Kraków"}` (codes are NOT the filter format — `cities: ["282"]` → 0). But the filter is **open**: any city present on the board resolves — `cities: ["skarzysko-kamienna"]` (not in the 21) → 2 offers, and the `filters` echo canonicalizes it (`displayName: "Skarżysko-Kamienna"`). Validation oracle: a **resolved** city echoes back a different `displayName`/`urlName` than the input; an invalid one (`"atlantis"`) echoes the raw string verbatim. Discovery = aggregate `workplace` values from scraped offers. |
| Seniority | **Not via API dictionary** | `GET /dictionary/positionLevels` → a *different, coarser* model: 4 entries `{"itName": "junior", "code": "1", "name": "młodszy specjalista (Junior)"}` (junior/mid/senior-expert/leadership). Its codes do NOT match the filter id space — the filter ids (trainee=1 … executive=21) come from the SSR dictionary (prior recon). Additionally discovered live: **`positionLevelIds: [2]` is a hidden 10th id = "blue collar"** (the 1 matching offer carries `positionLevels: [{"value": "blue collar"}]`). |
| Contract types | **Dictionary ≠ filter** | `GET /dictionary/contractTypes` → `{"code": "1", "name": "umowa o pracę"}, {"code": "2", "name": "kontrakt B2B"}` — but the filter does NOT obey these codes: `typesOfContractIds: [1]` → 13 offers, `[2]` → 209, while in-the-wild listing `typesOfContracts[].id` values are **0–3** (`[0]` → 2305, `[3]` → 2203, `[1]` → 13, `[2]` → 209). Offer details name only "umowa o pracę"/"kontrakt B2B" (no ids). Vocabulary unclear — treat as not reliably enumerable. |
| Regions | **No** | `regionsOfWorld` has no API dictionary (not among the 6 valid names); SSR-only (challenged). Invalid `"mars"` → 0. |
| Keywords | Free text (open by design) | — |

Also verified 2026-12-06: `robots.txt` (bypasses Cloudflare) still lists only offer sitemaps (`/sitemap_index.xml`, `/sitemaps/CurrentOffers/sitemap_index.xml`) — both remain **403-challenged** for curl, and neither robots nor any reachable surface exposes `/filtry/` landing pages. Sitemap is not an enumeration vector.

### Q3 — invalid-value behavior per dimension

Probed with nonsense values, compared against the full-board 3861:

| Probe | Result | Classification |
|---|---|---|
| `expectedTechnologies: ["CobolXYZ"]` | **0 offers**; echo repeats `["CobolXYZ"]` verbatim | (iii) empty set — distinguishable from ignored, indistinguishable from no-match without the dictionary |
| `expectedTechnologies: ["COBOL"]` (valid, rare — in dictionary) | **3 offers** | confirms 0 ≠ ignored: check dictionary membership + `offersCount` |
| `cities: ["atlantis"]` | **0 offers**; echo `{"displayName": "atlantis", "urlName": "atlantis"}` (unresolved) | (iii) + (iv): the echo IS a validity oracle (resolved cities get canonical `displayName`) |
| `positionLevelIds: [999]` | **0 offers**; echo omits the field | (iii) |
| `workModeCodes: ["space-office"]` | **0 offers** | (iii) |
| `specializationsCodes: ["unicorn-herding"]` | **0 offers** | (iii) |
| `typesOfContractIds: [999]` | **0 offers** | (iii) |
| **`positionLevelIds: ["junior"]` (string, not int)** | **3861 — SILENTLY IGNORED, FULL BOARD** | (ii) DANGEROUS |
| **`expectedTechnologies: [["JavaScript"]]` (nested array)** | **3861 — SILENTLY IGNORED, FULL BOARD** | (ii) DANGEROUS |
| `typesOfContractIds: ["1"]` (numeric string) | 13 = same as int 1 | coerced (inconsistent with the above!) |

Net: **well-typed but unknown values → 0 results everywhere (no dimension ignores unknown values), so validation is reliable via `offersCount` + echo** — BUT **type-shape errors are silently dropped and return the full board**. This is the same trap as the previously documented city-object collapse (`{"displayName":...,"urlName":...}` objects → whole board). `positionLevelIds` is the sharpest edge: a seniority *string* id yields 3861 offers as if unfiltered. No dimension returns an explicit 4xx for a bad value.

### Q4 — slug→display mapping & URL grammar limits

- `expectedTechnologies` is **case-insensitive** (`"javascript"`, `"cobol"` resolve identically to `"JavaScript"`/`"COBOL"`), so the hardcoded `_TECH_DISPLAY_NAMES` table matters only where the `/filtry` slug differs from the lowercased display name in **more than case**: **hyphenated slugs do NOT resolve** — `"apache-kafka"` → 0 offers while `"Apache Kafka"` → 35 (and `"machine learning"` with a space → 12). Since the filtry slug presumably hyphenates multi-word techs (main domain unverifiable — challenged), the robust derivation is: `slug.replace('-', ' ')` then **case-insensitive match against `GET /dictionary/technologies` names** (302 entries). The handcrafted table can be replaced by this dictionary lookup (keep as fallback only). Tech dictionary `code` values are NOT accepted (`["75"]` → 0).
- The `/filtry` URL grammar **cannot express**: `keywords`, `typesOfContractIds`, `regionsOfWorld`, `specializationsCodes`, `niceToHaveTechnologies`, `onlyWithProjectDescription`, `isSupportingUkraine` — only tech (`{tech}` + `?et=`), levels (`;t/`), city-or-remote (`;p/`), work modes (`;wp/`), `;rw`. A user pasting URLs can never configure keywords/contracts/regions; a canonical-config design can (directly in the JSON body).

### Verdict — design (A) vs (B) for this host

**(B) generate queries from canonical config is clearly better here.** The API is body-driven and every core dimension is enumerable or validatable without any URL grammar: technologies via `/dictionary/technologies` (302 names), work modes via `/dictionary/workModes`, cities via the echo-resolution oracle (open dictionary, 21 popular seeds from `/dictionary/locations`), seniority via the known SSR id list (1,3,17,4,18,19,5,20,6,21 — plus hidden `2`="blue collar"). Generating the JSON body directly also unlocks keywords/contracts/regions that URLs cannot express.

If (A) is kept for this host anyway, validate every parsed value before sending: exact `str` types (ints for `positionLevelIds`!), dictionary membership for techs/modes, echo-oracle check for cities — and treat `offersCount ≈ full board` as a config bug, not a result.

**Top traps:**
1. **Type-shape errors silently return the FULL BOARD** (`positionLevelIds: ["junior"]` → 3861; city objects; nested arrays) — validate types client-side, never send unvalidated casts.
2. Unknown-but-well-typed values give **0 results with no error** — indistinguishable from no-match; validate via dictionaries + echo, not by result count alone.
3. **API dictionaries are not all filter dictionaries**: `/dictionary/positionLevels` (codes 1–4, coarse) and `/dictionary/contractTypes` (codes 1–2) do NOT match the filter id spaces — only `technologies`, `workModes`, `specializations` names/codes are directly usable.
4. Hyphenated tech slugs don't resolve (`apache-kafka` → 0); only case-insensitive display names (or hyphen→space + dictionary match) do.
5. `cities` must be **strings** (urlName or display name) — never the dictionary objects or numeric location codes.
6. `regionsOfWorld` and contract-type vocabularies are not enumerable via the API (SSR-only / mismatched) — if those dimensions are needed, hardcode known values and re-verify occasionally.

```bash
# enumeration recipe (2026-12-06) — no cookies, no UA needed:
curl -sS 'https://apus-api.theprotocol.it/dictionary/technologies'   # 302 names
curl -sS 'https://apus-api.theprotocol.it/dictionary/workModes'      # 3 codes
curl -sS 'https://apus-api.theprotocol.it/dictionary/locations'      # 21 popular cities
curl -sS 'https://apus-api.theprotocol.it/dictionary/specializations'
curl -sS 'https://apus-api.theprotocol.it/dictionary/cities'         # 400: leaks valid names
```
