# solid.jobs — scraping reconnaissance

Investigation date: **2026-12-04** (all evidence below from live curl probing on 2026-12-04, ~14:03–14:06 and ~18:30–18:45 UTC+1; the renewal/technology sections are from the evening probe of the then-current 1,319 IT offers). The *Job offer description* section is from a follow-up probe on **2026-12-05** (~23:20 UTC+1, then-current 1,290 IT offers; 1 listing + 5 detail fetches, plain curl).

## How listings/jobs are rendered

`solid.jobs` is an **Angular (NgRx) SPA with partial SSR**, served by **ASP.NET Core on Azure** (no Cloudflare; headers show `request-context: appId=cid-v1:...`, antiforgery cookies `.AspNetCore.Antiforgery`, Application Insights).

- `GET https://solid.jobs/offers/it;categories=Programista;subcategories=JavaScript;experiences=Regular,Senior;remotePossible=Zdalnie`
  → **HTTP/2 200**, `content-type: text/html; charset=UTF-8`, ~213 KB HTML.
- The listing HTML is a **shell**: no offer links, no offer data. It only contains Angular bootstrap (`main-XVL3G2WQ.js`, `polyfills-RH5TRFE4.js`) and a `<script id="ng-state" type="application/json">` TransferState blob holding auxiliary data (canonical landing map from `/api/praca/canonical-map/it` with 338 landing pages, `/api/offers/popularity` hot/warm lists) — **not** the offers themselves.
- The offers are fetched client-side from a same-origin JSON API and **filtered entirely in the browser** (NgRx `filterOffers`/`isMatch` on the full division list).

**Key discovery — vendor media-type gated API.** The listing endpoint **requires a custom `Accept` header**; ASP.NET content negotiation returns `404 Endpoint not found` (RFC7807 `application/problem+json`) without it:

```
$ curl "https://solid.jobs/api/offers?division=it"
HTTP/2 404  {"title":"Endpoint not found","detail":"API endpoint nie istnieje.","instance":"/api/offers"}

$ curl -H "Accept: application/vnd.solidjobs.jobofferlist+json, application/json, text/plain, */*" \
       "https://solid.jobs/api/offers?division=it"
HTTP/2 200  → JSON array of 1314 offer objects (~2.3 MB)
```

The media-type names were found in the JS bundle (`getRequestHeaders(e)` → `` `application/vnd.solidjobs.${e}+json` ``): `jobofferlist` for the list, `jobofferdetails` for offer details.

## Pagination (advancing + end detection)

**There is no pagination.** `GET /api/offers?division=it` returns the **entire active offer list for the division in a single JSON array** (1,314 offers, ~2.3 MB, observed 2026-12-04). This was verified live: the full array arrives in one 200 response; the frontend then filters/sorts client-side (`sortOrder` param exists, default `default`, values not documented in the bundle).

- Advancing: **not needed** — one request per division (`division=it|engineering|marketing|sales|hr|logistics|finances|other`).
- End detection: **not needed** — the response is a complete JSON array; `len(array)` is the total.
- Incremental scraping: each item carries `id` (numeric, monotonic — newest observed offer id was 40535), `validFrom`, `validTo`, so you can diff on `id` / `validFrom` between runs; **diff `validTo` too** — an increase for a known `id` between runs means the offer was renewed/extended in that window (see *Renewal date* section below).
- A "too high page" test is not applicable (no page parameter exists).

## Filtering

Filters in the human URLs are **matrix params on the route** (`/offers/it;categories=Programista;subcategories=JavaScript;experiences=Regular,Senior;remotePossible=Zdalnie`) and are **applied client-side by the SPA** — the backend **ignores** filter query params:

```
$ curl -H "Accept: application/vnd.solidjobs.jobofferlist+json, ..." \
       "https://solid.jobs/api/offers?division=it&categories=Programista&subcategories=JavaScript&experiences=Regular,Senior&remotePossible=Zdalnie"
→ 200, 1314 items  (same count as unfiltered: filters ignored)
```

For a scraper, replicate the filtering **locally** against the JSON array. Relevant list-item fields and observed value vocabularies (from the 1,314 IT offers):

- `division` — e.g. `IT`
- `mainCategory` — e.g. `Programista`, `Analityk`, `DevOps`, `Tester`, `Data Science`, `UX/UI Designer`, `Administrator`, `Security`, `Support`, `Architekt`, `Manager/Agile`, `Pozostali specjaliści IT`
- `subCategory` — e.g. `JavaScript`, `Java`, `Python`, `React`, `.NET`, `PHP`, `Node.js`, `Golang`, `DevOps`, `Tester manualny`…
- `experienceLevel` — observed: `Junior`, `Regular`, `Senior`, `Staż`
- `remotePossible` — observed: `W całości`, `Możliwa w całości`, `Możliwa częściowo`, `Hybrydowo`, `Brak`, `Dowolnie`, `Stacjonarnie lub zdalnie` (note: the public URL uses `Zdalnie`/`Hybrydowo`/`Stacjonarnie` — a UI-side mapping; API values differ)
- `companyCity`, `requiredSkills` (`[{name, skillType, skillLevel}]`), `requiredLanguages`, `salaryRange` / `normalizedSalaryRange` (`{lowerBound, upperBound, currency, employmentType, salaryPeriod}`)

The frontend filter param set (from bundle `getSearchObject()`): `cities, categories, subcategories, experiences, contractTypes, remotePossible, searchTerm, parsedSearchTerm, positionFilter, minimumSalary, maximumSalary`.

## English locale — none; per-offer `language` only in the detail response

Live-verified 2026-12-06:

- The API ignores `Accept-Language` entirely: listing (`/api/offers?division=it`) and detail (`/api/offers/{id}/{slug}`) responses are **byte-identical** with and without `Accept-Language: en-US,en;q=0.9`; `?language=en` on the detail is equally a no-op. There is no locale/translation surface (consistent with this API ignoring filter params wholesale).
- The description joiner heading `Kogo poszukujemy?` is hardcoded Polish even on `language: en` offers (see "Job offer description") — no knob changes it.
- The only language datum is `jobOfferDetails.language` (`pl`/`en`) — and it exists **only in the detail response**; the 29-key listing item has no language field.

**English lever**: none server-side — English is not requestable and not filterable. Detect after the detail fetch (`language == "en"`, or heuristically from the text); at listing level the language is unknowable.

## Extracting required data from a listing (position name, company name, offer URL)

All three come straight from the single `/api/offers?division=it` array. Verified example item (id 37711):

```json
{
  "id": 37711,
  "jobOfferKey": "9e7894d1-3880-466e-b1fd-56d808971819",
  "jobTitle": "Senior Ontology Engineer",
  "companyName": "Andersen Lab",
  "jobOfferUrl": "andersen-lab-senior-ontology-engineer",
  "jobOfferShortUrl": "sg8jnjj4",
  "experienceLevel": "Senior",
  "remotePossible": "W całości",
  "companyCity": "Warszawa",
  "validFrom": "2026-09-02T13:08:04.8606204+02:00"
}
```

- **Position name**: `jobTitle`
- **Company name**: `companyName`
- **Canonical offer URL**: `https://solid.jobs/offer/{id}/{jobOfferUrl}` — e.g. `https://solid.jobs/offer/37711/andersen-lab-senior-ontology-engineer`. Verified: the offer page `<link id="canonical-url" rel="canonical" href="https://solid.jobs/offer/40533/itfs-analityk-systemowy">` matches this pattern, and the slug part is not validated (`/offer/40533/wrong-slug-here` still returns 200 with the right offer).
- Short redirect alternative: `https://solid.jobs/o/{jobOfferShortUrl}` → `301` → the canonical offer URL (verified: `/o/7eojfpoz` → `Location: https://solid.jobs/offer/40533/itfs-analityk-systemowy`).

## Extracting job offer content

**Preferred: details API.** `offerDetailsApi(e,i) = /api/offers/{id}/{jobOfferUrl}` (from bundle), also confirmed in SSR TransferState (`u: https://solid.jobs/api/offers/40533/itfs-analityk-systemowy, s: 200`). Requires the **`jobofferdetails`** vendor media type:

```bash
curl -H "Accept: application/vnd.solidjobs.jobofferdetails+json, application/json, text/plain, */*" \
     "https://solid.jobs/api/offers/40533/itfs-analityk-systemowy"
```

→ **HTTP/2 200**:

```json
{ "isFound": true, "isExpired": false,
  "jobOfferDetails": { "id": 40533, "jobOfferKey": "...", "jobTitle": "Analityk Systemowy",
    "jobDescription": "<ul><li>Prowadzenie analiz systemowych i biznesowych...</li></ul>",
    "candidateProfile": "<ul><li><strong>Min. 4 lata doświadczenia</strong> (poziom Mid),...</li></ul>",
    "benefits": {"medicalCare": true, "freeCoffee": true, ...},
    "requiredSkills": [...], "requiredLanguages": [...], "locations": [{...}],
    "salaryRange": {...}, "companyName": "ITFS", "companyAbout": "...", ... } }
```

- **Full job content** = `jobOfferDetails.jobDescription` + `jobOfferDetails.candidateProfile` (both HTML strings; verified lengths 1,375 and 1,132 chars for offer 40533), plus structured extras: `benefits` (booleans), `requiredSkills`, `requiredLanguages`, `locations`, `workHours`, `officeHours`, `tags`, `salaryRange`, `companyAbout`, `seo`, `jsonLd`.
- **Missing offer detection**: `{"isFound": false, "isExpired": false}` with **HTTP 200** for unknown id (`/api/offers/99999999/does-not-exist` → 200, isFound=false). Expired offers return `isExpired: true` (also HTTP 200) — check `isFound`/`isExpired`, not the status code.
- **Fallback: the offer page itself is fully SSR'd.** `GET https://solid.jobs/offer/40533/itfs-analityk-systemowy` → 200, ~182 KB HTML that contains the rendered description text (verified: the string "Prowadzenie analiz systemowych…" appears in the raw HTML), the `<title>Analityk Systemowy @ITFS – SOLID.Jobs</title>`, a JSON-LD block, and the same details embedded in the `ng-state` TransferState script. Plain HTML parsing also works if you don't want the vendor Accept header.
- There is also an unfiltered **RSS feed** `https://solid.jobs/rss/job-offers` (200, `application/rss+xml`, ~1.7 MB, all divisions, no filters, limited fields: title/link/categories/salary in description) and a canonical-landing index `https://solid.jobs/api/praca/canonical-map/it` (338 SEO landing pages) — useful extras, not needed for the core scrape.

## Job offer description (`description`)

**Re-verified 2026-12-05 by live probing (1 listing + 5 detail fetches).** The **listing has no description-ish field at all** — the 29-key list-item schema (full key set in the *Renewal date* section below) carries only `jobTitle` as free text; even a truncated SEO snippet is absent. The full offer text is only obtainable from the **details API** (`/api/offers/{id}/{jobOfferUrl}` with the `jobofferdetails` vendor `Accept` header, flags-not-status semantics — see *Extracting job offer content*), i.e. **cost = 1 extra HTTP request per offer**; no bulk/batch endpoint for details exists (the listing is the only bulk vector).

**The two content fields** (both in `jobOfferDetails`):

- `jobDescription` — **"what you'll do"**: the responsibilities/tasks block (samples open with duty lists: `<ul><li>Przeprowadzanie testów manualnych…</li>…`, `<ul><li>Prowadzenie projektów wdrożenia…</li>…`).
- `candidateProfile` — **"who we want"**: the requirements block (observed internal headings: `Wymagania kluczowe:`, `Mile widziane:`, `Requirements:`, `Who we are looking for:`).

Both are **HTML fragments, never full documents** (no `<html>`/`<body>`/`<!DOCTYPE>`; observed tags: `ul`, `li`, `p`, `h2`, sometimes rich-text-editor inline `style` attributes). Language follows `jobOfferDetails.language` (`pl` or `en`; `pl` dominates — 1 of 5 sampled offers, id 38362 "Business Analysis Trainee" @ Andersen Lab, was `en` with English text in both fields).

**Recommended composition — reuse the site's own.** `jobOfferDetails.jsonLd` (a JSON string, schema.org `JobPosting`; see *Extracting job offer content*) carries a `description` key which, **verified 5/5 sampled offers (ids 37751, 37781, 37752, 38362, 40142), is byte-identical to**:

```
jobDescription + '<br/><br/><strong>Kogo poszukujemy?</strong><br/>' + candidateProfile
```

so the recommended DTO mapping is:

```
JobOffer.description = jobOfferDetails.jobDescription
                     + '<br/><br/><strong>Kogo poszukujemy?</strong><br/>'
                     + jobOfferDetails.candidateProfile
```

(duties first, requirements second — matches the site's own JSON-LD/SEO composition). Caveats:

- The joiner heading **`Kogo poszukujemy?` is Polish even on `language: en` offers** (verified on id 38362) — the site hardcodes it. Strip or replace it downstream if a language-neutral description matters; concatenating the two fragments with a plain `<br/><br/>` is equally valid.
- Shortcut: `json.loads(jobOfferDetails.jsonLd)["description"]` yields the exact same composite string in one step (`jsonLd` was present 5/5) — but composing from `jobDescription`/`candidateProfile` directly avoids a JSON-parse dependency.
- The value is HTML — keep as-is or strip tags downstream; fragments are well-formed.

**What does NOT belong in `description`** (same details response, keep as structured extras or ignore):

- `companyAbout` — HTML fragment, but *about the employer* (marketing copy, 235–1,782 chars in samples), not the offer; exclude (or a separate future field).
- `benefits` — 16 structured booleans (`medicalCare`, `sportSubscription`, `trainingBudget`, …), already structured.
- `seo` — `{title, description, imageUrl}`; `seo.description` is a **truncated (~160-char) plain-text snippet** derived from the same content, not a source.
- `tags` — `[]` on all samples; useless.
- `workHours` / `officeHours` — short structured strings (e.g. `Elastyczne godziny pracy` / `7-20`).

**Edge cases (5/5 offers, 2026-12-05):** `jobDescription` and `candidateProfile` were present **and non-empty on every sampled offer** (lengths: `jobDescription` 430–3,267 chars, `candidateProfile` 443–1,868), including an internship offer (`Staż`, id 38362) and a zero-required-skills offer (id 40142: 1,370/1,482 chars — the no-skills listing cases from the *Technology stack* section do **not** imply thin descriptions). No `null`/missing occurrence was seen, but both are employer free text — treat empty-string/missing defensively (concatenate whichever is non-empty; `description` = `None` only if both are). The fields are absent wholesale only when `isFound: false` / `isExpired: true` (HTTP 200 — check flags per *Extracting job offer content*), where `jobOfferDetails` may be null/empty.

**Detail schema variance (corrects the 44-key note in the *Renewal date* section below):** today's 5 offers carry **42–45 keys each** (one has an extra `companyUrl` — a provider key like `"itfs"` alongside `companyWebsiteUrl`); union 46, always-present core 42; per-offer optional keys: `companyUrl`, `externalPortalApplyLink`, `secondarySalaryRange`, `normalizedSecondarySalaryRange`.

**Minimal recipe:**

```bash
curl -H "Accept: application/vnd.solidjobs.jobofferdetails+json, application/json, text/plain, */*" \
     "https://solid.jobs/api/offers/37751/redge-technologies-mlodszy-tester-mlodsza-testerka-aplikacji" \
| jq -r '.jobOfferDetails | .jobDescription + "<br/><br/><strong>Kogo poszukujemy?</strong><br/>" + .candidateProfile'
```

**Total cost:** listing (1 request per division) + **1 request per offer** whose description you want; plain curl, no anti-bot (see *Anti-bot / effort notes*).

## Assessing publication date

**A per-offer absolute publication timestamp is available in both the listing and the offer-detail responses — no fallbacks needed.**

- **Field name (both responses): `validFrom`** — format **ISO 8601 with timezone offset and .NET-style 7-digit fractional seconds**, e.g. `"validFrom": "2026-12-04T14:07:40.3138637+01:00"`. It is an **absolute** timestamp (not relative), second/sub-second precision. The companion field `validTo` is the expiry (typically `validFrom` + 31 days — observed for 276/1314 IT offers; 46/62/124/186-day variants exist for extended/premium packages).
- The listing response contains **only** `validFrom` / `validTo` as date fields (full listing key set verified: no `publishedAt`, `createdAt`, `dateAdded` etc.). The details response likewise carries only `validFrom` / `validTo` (plus non-timestamp `numberOfDataProcessingDays` / `numberOfFutureRecruitmentDataProcessingDays`).
- **Why `validFrom` = publication date (verified, not just inferred):**
  - The newest offer at probe time (id 40533, scraped minutes after it appeared) had `validFrom: 2026-12-04T14:07:40+01:00` — i.e. "just now", matching its creation moment, and its RSS `pubDate` in `/rss/job-offers` is exactly `Fri, 04 Dec 2026 14:07:40 +0100` (same offer, byte-for-byte same instant).
  - The SSR offer page's JSON-LD `JobPosting` schema confirms it: `datePosted = "2026-12-04"` (day-level truncation of `validFrom`) and `dateModified = "2026-12-04T14:07:40+01:00"` (identical to `validFrom`), `validThrough = "2027-01-04T14:07:40+01:00"` (identical to `validTo`).
- **Original posting vs. renewal caveat — RESOLVED (2026-12-04 evening probe, see next section): `validFrom` is the offer's creation/first-publication time and is NEVER reset by renewal.** Renewed/extended offers keep their original `validFrom` months later (verified on offers created 2026-07-02 that were extended on 2026-12-04: `validFrom` still `2026-07-02T12:41:33`, matching RSS `pubDate`, sitemap `lastmod` and JSON-LD `dateModified`). Treat `validFrom` as the true first publication date.
- **Fallbacks if you don't want the vendor Accept header:** JSON-LD `datePosted` (day-level, `YYYY-MM-DD`) and `dateModified` (full ISO 8601) in the SSR offer page HTML; RSS `pubDate` in `/rss/job-offers` (RFC 822, matches `validFrom`, but that feed is unfiltered/all-divisions). **Sort-order caveat (corrected):** the listing array is NOT sorted by `validFrom` — it arrives sorted by the *current validity anchor* (≈ `validTo` descending, i.e. recency of the last publication-or-renewal event), so renewed offers float to the top above newer-but-unrenewed ones. Observed array head (2026-12-04 ~18:32): `40534, 40535` (fresh, created that day), then `34943, 37722, 37723, 34939` (created 2026-07-02/09-02, renewed that afternoon). Array position is therefore a *last-activity* recency proxy, NOT a first-publication one — do not early-terminate on it when freshness is defined by first publication; sort client-side on `validFrom` instead. (The earlier "sorted newest-first by validFrom" observation only held at the head because no renewal had happened minutes before that probe.) No `<time>` elements or relative ("X days ago") strings exist in the SSR HTML.

## Renewal date (`renewed_at`) — NOT obtainable as a field

**No renewal/refresh/last-modification timestamp is exposed anywhere.** Verified:

- **Listing key set** (union across all 1,319 IT items, 2026-12-04): exactly 29 keys — `id, jobOfferKey, division, mainCategory, subCategory, jobTitle, experienceLevel, minimalExperienceInField, salaryRange, normalizedSalaryRange, isSalaryNormalized, secondarySalaryRange, normalizedSecondarySalaryRange, workload, remotePossible, requiredSkills, requiredLanguages, validFrom, validTo, billingProfileKey, companyName, companyAddress, companyCity, companyLogoUrl, jobOfferUrl, jobOfferShortUrl, officeLatitude, officeLongitude, isPremium`. No `renewed`/`renewedAt`/`refreshedAt`/`lastModified`/`modifiedAt`/`renewalDate`/`dateUpdated`/`createdAt`/`publishedAt`. Only `validFrom`/`validTo` are temporal.
- **Detail key set** (5 offers fetched 2026-12-04: 44 keys each, 45 on one with the optional `externalPortalApplyLink`; **corrected 2026-12-05**: the count actually varies **42–46 keys per offer** — union 46, always-present core 42, optional `companyUrl`/`externalPortalApplyLink`/`secondarySalaryRange`/`normalizedSecondarySalaryRange`; see *Job offer description* section), likewise no renewal candidate; the only extra timestamps are still just `validFrom`/`validTo` (`numberOfDataProcessingDays`/`numberOfFutureRecruitmentDataProcessingDays` are durations, not dates).
- **All prior verification vectors carry `validFrom`, not a renewal time:** RSS `pubDate` = `validFrom` byte-for-byte even for renewed offers (34943: `Thu, 02 Jul 2026 13:42:32 +0200` despite being extended on 2026-12-04); sitemap `sitemap-offers.xml` per-URL `lastmod` = date of `validFrom` (34939: `2026-07-02`); JSON-LD `dateModified` = `validFrom` (never updated by renewal).

**However, a renewal/extension mechanic DOES exist** — and it rewrites `validTo`, not `validFrom`:

- Smoking gun: **a cluster of 182 offers created on 21 distinct days (2026-06-03…2026-09-03) share `validTo` = `2026-12-05T14:30:05/06` to the second** (companies incl. Antal, Avalio, Blackbird, TeamQuest…). Offers created three months apart cannot share an expiry second under original-publication semantics — `validTo` must have been rewritten in one bulk event (`validTo = renewal_time + package_days`; with a 31-day package that batch renewal happened ~2026-11-04T14:30 CET).
- In total **153 clusters of ≥3 offers share a `validTo` within 60 seconds**; smaller examples: 14 offers by Jit Team/Toyota Connected/Sollers/Motorola/Luxon (all created 2026-08-04 15:19–17:08) with `validTo` `2026-12-07T04:30:1x`; 12 offers (1dea, HSBC, Connectis…) created 2026-09-01…10-02 with `validTo` `2027-01-03T19:30:1x`. Renewal is routine and mostly done in agency-side bulk actions.
- Renewal acts as a **bump**: renewed offers jump to the top of the default listing (see sort-order caveat above).
- Single offers are renewed too: 34939/34941/34942/34943 (created 2026-07-02) and 37722/37723 (created 2026-09-02) were extended on 2026-12-04 at 15:30/16:30 (their `validTo` second-clusters split into two batch moments, hours before the probe).

**Why the renewal moment still cannot be recovered:** `validTo = anchor + package_days` is one equation with two unknowns. Package tiers observed: 31/46/61–62/92–93/123–124/155/186 days, and the package length bought at renewal is unobservable per offer — a single snapshot cannot distinguish "fresh, published with a 46-day package" from "renewed 15 days ago with a 31-day package". Even second-level clusters only prove a *shared* anchor, not its date (e.g. the `2026-12-08T11:30` cluster must have used a ≥46-day package, since a 31-day reading would put its renewal in the future).

**Practical recipe:** set `renewed_at = None` for this host. If renewal *detection* matters, the only route is **cross-run `validTo` diffing**: persist `validTo` per `id`; if it increases between two scrape runs, the offer was renewed/extended inside that window and `renewed_at` can be bracketed to (previous run, current run). No per-offer detail fetch helps — the detail response carries the same `validFrom`/`validTo` and nothing else.

## Technology stack (`technology_stack`) — fully available in the listing, no detail fetch needed

- **Field: `requiredSkills[]`** on each listing item — `[{name, skillType, skillLevel}]`. Despite the name it carries **BOTH required and optional technologies**: `skillType` vocabulary across the 1,319 IT offers (8,923 skill entries): `expert` (1,230), `advanced` (5,391), `basic` (2,042), **`nice-to-have` (260)**. `skillLevel` is a redundant mirror of `skillType` (`Expert`/`Advanced`/`Basic`/`NiceToHave`).
- **`nice-to-have` = optional technologies.** Verified example (id 40526, "Data Architect" @ apreel): `advanced`: `Data Engineering`, `SQL`, `Migracja danych`, `Data modeling`; `nice-to-have`: `ERP`. Some offers are *only* optional (id 34943, "Sales Assistant" @ TeamQuest: two `nice-to-have` skills, zero required).
- **Coverage:** 1,295/1,319 offers (98.2%) carry ≥1 skill; 24 have `requiredSkills: []` (→ `technology_stack` = empty list); 134 offers (~10%) include ≥1 `nice-to-have`; up to 28 skills on one offer.
- **Listing is sufficient — verified 5/5 sampled offers** (ids 34939, 34943, 40146, 40526, 40534, covering nice-to-have, empty, and plain cases): `jobOfferDetails.requiredSkills` in the detail response is **identical** to the listing array, entry for entry. No per-offer detail fetch is needed for the stack.
- **No other structured tech data exists:** the detail response has no separate technologies array; `tags` is `[]` on all samples; technologies otherwise appear only as free text inside `jobDescription`/`candidateProfile` HTML. `requiredLanguages[]` (e.g. `Polski`/`Angielski`) is a separate field — exclude it from the stack.
- **Caveat:** skill names are free-text employer input and mix hard technologies (`PowerShell`, `AWS`, `TypeScript`) with soft skills/domains (`Zarządzanie zespołem`, `Incident Management`, `Diagnostyka systemów`) — the API has no tech/soft classification, so a noise-free pure-tech stack is not achievable. Recommended extraction for `JobOffer.technology_stack`: take every `requiredSkills[].name` (all skill types, nice-to-have included), preserving nothing else.


## Minimal effort approach (recommended recipe with example curl commands)

Two GETs per scrape run; no cookies, no tokens, no JS execution:

```bash
# 1. Whole active IT offer list in one request (1,314 offers, ~2.3 MB)
curl -H "Accept: application/vnd.solidjobs.jobofferlist+json, application/json, text/plain, */*" \
     "https://solid.jobs/api/offers?division=it" > offers-it.json

# 2. For each interesting offer (id + jobOfferUrl from step 1): full description
curl -H "Accept: application/vnd.solidjobs.jobofferdetails+json, application/json, text/plain, */*" \
     "https://solid.jobs/api/offers/40533/itfs-analityk-systemowy" > offer-40533.json
```

- The **only required header** is the vendor `Accept` (verified: no `User-Agent`, no `App-Version`, no cookies needed — all still return 200). Drop or keep the extra accepted types freely; a bare `Accept: application/vnd.solidjobs.jobofferlist+json` works, plain `Accept: */*` gets 404.
- Filter locally on `subCategory`/`experienceLevel`/`remotePossible`/`companyCity` (the API ignores filter params — verified).
- Canonical URL: `https://solid.jobs/offer/{id}/{jobOfferUrl}`.
- Incremental runs: remember max `id` and/or `validFrom`; diff the arrays. Also persist `validTo` per `id` — an increase between runs flags a renewal/extension (the only renewal signal this host exposes).
- `technology_stack` = all `requiredSkills[].name` (every `skillType`, `nice-to-have` included) — listing-sufficient, no detail fetches needed.
- `description` = `jobDescription` + `'<br/><br/><strong>Kogo poszukujemy?</strong><br/>'` + `candidateProfile` from a per-offer detail fetch (+1 HTTP request per offer; see *Job offer description* section).
- `renewed_at` = None (no field; see *Renewal date* section).
- The listing array is ordered by last-activity (≈ `validTo` desc), not by first publication — **re-sort client-side on `validFrom`** before yielding newest-first.
- Loop divisions for full site coverage: `it, engineering, marketing, sales, hr, logistics, finances, other`.

## Anti-bot / effort notes

- **Plain curl succeeds everywhere**: listing API, details API, offer pages, RSS — all `HTTP/2 200` with real content. **No Cloudflare**, no challenge pages, no 403s, no CAPTCHAs on public GETs (reCAPTCHA exists only for application forms).
- **No rate-limit headers** observed (`x-ratelimit`, `retry-after` absent), no IP blocking observed at ~20 rapid requests from one IP. Behavior under heavy load **unverified** — be polite anyway (1–2 rps, cache per-run results).
- Cookies (`antiforgery`, `XSRF-TOKEN`) are set by responses but are **not required** for any GET.
- The only "gotcha" is the vendor `Accept` header (`application/vnd.solidjobs.jobofferlist+json` / `...jobofferdetails+json`) — without it the API answers 404 "Endpoint not found", which can be mistaken for blocking.
- No robots-related JS traps encountered; `sitemap.xml` style discovery not needed given the API.
