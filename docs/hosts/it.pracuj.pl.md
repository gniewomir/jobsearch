# it.pracuj.pl — scraping reconnaissance

Investigation date: **2026-12-04** (live probing with curl + curl_cffi + headless browser via CDP).

## How listings/jobs are rendered

- `it.pracuj.pl` (and `www.pracuj.pl`) are **Next.js apps behind Cloudflare**. The listing page is **server-side rendered** (job titles/companies are present in the raw HTML — verified: 353 KB HTML contains `"PHP / C# Developer"`), with client chunks served from `listing-it.gpcdn.pl` and hydration via React Server Components. So it is a hybrid SSR app, **not** a purely empty JS shell — but the HTML is useless to a plain HTTP client because of Cloudflare (below).
- **Plain curl on any HTML page → Cloudflare managed challenge**: `HTTP/2 403`, `cf-mitigated: challenge`, `server: cloudflare`, body is the "Just a moment..." challenge page (~6 KB). Same result with a full, realistic Chrome header set (Accept, sec-ch-ua, Sec-Fetch-*, Accept-Language, etc.) — the challenge is **TLS-fingerprint-based**, not header-based. `robots.txt` and `sitemap.xml`: robots.txt returns `200` to plain curl; `sitemap.xml` gets the 403 challenge, i.e. rules are path-scoped.
- **The real data plane is a JSON API gateway: `https://massachusetts.pracuj.pl`** (ASP.NET behind Cloudflare, sets `__cf_bm` cookie, sends `gp.route-template` response header). Discovered from the live page's network traffic:
  - `GET /jobOffers/listing/grouped?...` → **the full listing JSON** (200 to plain curl, no cookies/tokens needed)
  - `GET /jobOffers/listing/count?...` → `{"offersCount":11,"jobCenterOffersCount":0}`
  - `GET /jobOffers/listing/count/grouped?...&groupBy=itth&groupBy=wm&...` → facet counts
  - `GET /api/companies/metadata?ids=...` → employer metadata (200, open)
  - `GET /subservices/jobOffers/counts` → `{"main":74491,"it":6453,"blue":15354,"sales":16936,"engineering":13740}` (200, open)
  - `GET /offer/{offerId}/composed?languageCode=pl` → **full job offer JSON** — this one path IS Cloudflare-challenged for plain curl (consistent 403 `cf-mitigated: challenge`, even with Origin/Referer/browser headers), but returns 200 with **Chrome TLS impersonation (curl_cffi)** — no cookies or tokens required.
  - `https://alabama.pracuj.pl/forms/{offerId}/clauses` → application-form clauses (200, open; `[]` for this offer)
- Offer detail pages (`www.pracuj.pl/praca/...,oferta,{id}`) are Next.js SSR (`__NEXT_DATA__` ~31 KB, React Query `dehydratedState` with query key `["jobOffer","{id}","pl"]`); their runtimeConfig confirms `API_CLIENT_GATEWAY = https://massachusetts.pracuj.pl`.
- Note: it.pracuj.pl aggressively cross-promotes its sibling **justjoin.it** (Grupa Pracuj) — the listing page opened `justjoin.it/job-offers/krakow/javascript?published-date=7&remote=true` in a new tab during probing. Not a redirect (the it.pracuj.pl tab stayed put), but be aware the brand is being funneled toward justjoin.it.

## Pagination (advancing + end detection)

The listing API is page-number based:

- **`pn`** = page number (1-based), **`rop`** = rows (grouped offers) per page (site uses 50).
- Verified with `itth=33` (79 offers → 53 grouped): `pn=1&rop=50` → 53 groups? — page 1 held 50 groups, `pn=2` → 3 groups, next page empty. With `rop=2`: `pn=1` → 2 offers, `pn=2` → 2 offers, `pn=6` → 1 offer (11th of 11), `pn=7` → **empty**.
- Response shape: `{"groupedOffers":[...], "offersTotalCount":11, "groupedOffersTotalCount":11}`.
- **End detection (both work):**
  1. `groupedOffers` array is empty (too-high page still returns `200` + empty array, never an error).
  2. `len(groupedOffers) < rop` → last page.
  3. Precompute pages from `offersTotalCount` / `groupedOffersTotalCount` and `rop`.
- No cursor, no tokens — stateless page numbers.

## Filtering

The site's URL params map 1:1 to API query params (observed from the live page's own API calls for `it.pracuj.pl/praca/krakow;wp/ostatnich 7 dni;p,7?rd=30&wm=home-office,full-office,hybrid&itth=40`):

- `wp=Krak%C3%B3w` — workplace (city; also accepts region codes)
- `p=7` — publication period in days (facet keys observed: 1, 3, 7, 14, 30; "ostatnich 7 dni" = last 7 days)
- `itth=40` — IT technology filter ID on the it vertical: **40 = PHP** (page title "Praca PHP"), **33 = JavaScript** (title "Praca JavaScript", 79 hits). Other IDs visible in `groupBy=itth` facet (37→437 hits, 36→339, 268→211, 214→167, …). A page's itth→name mapping can be read from the rendered `<title>` ("Praca {tech}") or facet endpoint.
- `wm=home-office&wm=full-office&wm=hybrid` — work modes (repeatable param; also `mobile`)
- `rd=30` — radius in km around `wp`
- `pn`, `rop` — pagination (see above)
- `iwhpl=true`, `subservice=1` — subservice vertical selector; `subservice=1` = it.pracuj.pl (main=0; `/subservices/jobOffers/counts` shows the vertical IDs)
- Additional facet groups available via `count/grouped?groupBy=...`: `ws` (work schedule), `et` (employment type), `tc` (contract type), `ao` (?), `sef`, `df`, `ua`, `wpl`, `its` (IT specialization: backend/frontend/ai-ml/fullstack/…), `ap`, `hs`.

Example count call the site itself makes:
`GET https://massachusetts.pracuj.pl/jobOffers/listing/count?rd=30&wm=home-office&wm=full-office&wm=hybrid&itth=40&wp=Krak%C3%B3w&p=7&pn=1&rop=50&iwhpl=true&subservice=1`

## English locale — `languageCode=en` localizes labels & teasers, never employer text

Live-verified 2026-12-06: **both API endpoints honor a `languageCode=en` query param** (the site's own calls default to `languageCode=pl`):

- **Listing** (`/jobOffers/listing/grouped`): display strings localize — `positionLevels` ("Starszy specjalista / Starsza specjalistka (senior)" → "Senior specialist (Senior)"), `typesOfContract` ("Kontrakt B2B" → "B2B contract"), `workModes` ("Praca hybrydowa (2 dni w mies. stacjonarnie)" → "Hybrid work (2 days per mth. on-site)"), `salaryDisplayText` ("26 000–32 000 zł netto (+ VAT) / mies." → "… net (+ VAT) / mth."), `primaryTargetSiteText`, and `aiSummary` on every group (5/5 sampled). Some offers additionally return English `jobTitle` / `jobDescription` / `aboutProjectShortDescription` variants (1/5 `jobTitle`s, 2/5 `jobDescription`s differed in a Kraków JavaScript sample; EN-authored offers are identical under both codes).
- **Detail** (`/offer/{id}/composed`): same taxonomy localization (`attributes.categories[].name` "Administrowanie systemami" → "Administration of systems", `employment.*` labels), plus `attributes.description` (the teaser) in English. **`aiSummary` is machine-translated into English even for PL-authored offers** (offer 1005213522: Polish summary under `languageCode=pl`, idiomatic English under `languageCode=en`) — this corrects the earlier "Polish even for EN offers" note below: `aiSummary` follows `languageCode`, not the offer's language.
- **Employer-authored content is NOT translated**: `textSections` and `sections` (the `description` DTO source, incl. employer-written section titles like "Twój zakres obowiązków") are **byte-identical** under `languageCode=pl` and `languageCode=en` — they stay in the employer's authored language.
- Invalid codes fall back silently: `languageCode=xx` → HTTP 200 with the Polish payload (`aiSummary` equals the `languageCode=pl` value).
- `languageCode` does not filter: it changes no result set (it's a content-language selector). There is no language *filter* either — `language` / `lang` / `el` listing params are ignored (counts unchanged).

**English lever**: append `languageCode=en` to both endpoints — zero extra requests, English labels/salary strings/aiSummary and English title/description variants where they exist; expect the description body itself to remain in the employer's language (which on the IT vertical is frequently English anyway). **The pipeline requests `languageCode=en` on both endpoints since 2026-12-06** (`pipeline/jobboards/it_pracuj_pl.py` — `_FIXED_PARAMS` on the listing + `DETAIL_URL`). Re-verified at the switch: offers whose `jobTitle` localizes ("Deweloper / Deweloperka ServiceNow" → "ServiceNow Developer", "PHP Developer (m/k)" → "PHP Developer (m/f)") still return **byte-identical** `textSections`/`sections` under both codes — the description body is single-language authored and never switches, so `languageCode=en` is a safe "prefer English if it exists" selector.

## Extracting required data from a listing (position name, company name, offer URL)

All from `GET https://massachusetts.pracuj.pl/jobOffers/listing/grouped?{same params}` (plain curl, HTTP 200, `application/json`):

- Position name: `groupedOffers[].jobTitle`
- Company name: `groupedOffers[].companyName` (plus `companyId`, `companyProfileAbsoluteUri`)
- Offer URL: `groupedOffers[].offers[].offerAbsoluteUri` — canonical single-offer URL, e.g. `https://www.pracuj.pl/praca/php-c%23-developer-warszawa-prosta-68,oferta,1005250898` (offer id = the trailing number after `oferta,`; also in `offers[].partitionId`)
- Useful extras: `technologies[]` (**expected/required techs only** — see "Technology stack" below), `lastPublicated` / `initialPublicated` (ISO timestamps), `expirationDate`, `salaryDisplayText`, `workModes[]`, `positionLevels[]`, `typesOfContract[]`, `offers[].displayWorkplace`, `isRemoteWorkAllowed`, `aiSummary` (HTML), `aboutProjectShortDescription` and `jobDescription` (**teasers, not content: truncated to ~246 chars incl. a literal `...` suffix — see "Job offer description" below**).

Note: one "grouped offer" can contain multiple `offers[]` (same job in several locations); iterate `offers[]` for distinct offer URLs.

## Extracting job offer content

Full offer JSON (needs TLS impersonation, see below):

`GET https://massachusetts.pracuj.pl/offer/{offerId}/composed?languageCode=pl` → ~15–20 KB JSON:

- `offer.attributes.jobTitle` — position name
- `offer.attributes.displayEmployerName` — company name
- `offer.attributes.offerAbsoluteUrl` — canonical offer URL
- **Full description**: `offer.textSections[]` — each `{sectionType, plainText, textElements[]}` with `sectionType` ∈ `about-project`, `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `recruitment-stages`, `about-us-description`, `technologies-expected`, `technologies-optional`, `work-organization-work-style` (non-exhaustive — 2026-12-05 probing also saw `technologies-os`, `work-organization-team-members`, `development-practices`, `training-space`, `additional-module` (can repeat within one offer), `about-us-gallery`; full list in "Job offer description" below). `plainText` is complete/untruncated (e.g. `about-project` = 347 chars here vs 246 truncated in the listing). Concatenate `plainText` of all sections for keyword whitelisting/categorization; for a `description` DTO use the filtered subset (next section).
- Also: `offer.sections[]` (structured sections with titles for rendering), `offer.aiSummary` (HTML), `offer.attributes.description` (truncated), `offer.attributes.employment` (positionLevels/workModes/typesOfContract), `offer.attributes.workplaces[]`, `offer.attributes.applying.applyUrl`, `offer.publicationDetails.*` (dates, `isActive`), `offer.attributes.categories[]` / `leadingCategory` (e.g. "Administration of systems").

Alternative (worse): fetch the offer HTML page `https://www.pracuj.pl/praca/...,oferta,{id}` with curl_cffi (200, SSR'd) and parse the DOM or the embedded `__NEXT_DATA__` → `props.pageProps.dehydratedState.queries[].state.data` (same payload as the API). The API endpoint is cleaner.

## Job offer description (`description`)

**Live-verified 2026-12-05** on 3 offers (1005240339, 1005239472, 1005250898; PHP filter, Kraków) — listing entries compared byte-for-byte against their detail responses.

**The full description exists only in the detail response.** The listing carries three teaser fields:

- `groupedOffers[].jobDescription` — **byte-identical** to the detail's `offer.attributes.description` on all 3 offers. It is the detail's `responsibilities` section flattened (newlines → `", "`) and cut to ~243–246 content chars **plus a literal `...` suffix** (total len 246–249) — the ellipsis is in the data, not a display artifact.
- `groupedOffers[].aboutProjectShortDescription` — same truncation of the `about-project` section, with the leading section-title token (`O projekcie, ` / `About the project, `) stripped; same `...` suffix.
- `aiSummary` — **not the employer's text**: an AI-generated 2nd-person paraphrase ("Masz 4+ lat doświadczenia…"), HTML (`<ul><li>…<b>`), and it came back **in Polish even for the English-language offer** (KUBO, 1005250898) under `languageCode=pl` — the summary follows the `languageCode` request param, not the offer's language (`languageCode=en` returns an English summary, see "English locale"). Noise for the DTO — skip it (fine as a UI preview).

**Full text: `offer.textSections[].plainText`, filtered by `sectionType`.** All `sectionType` values seen across the 3 offers (non-exhaustive — offers vary): `about-project`, `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `about-us-description`, `work-organization-work-style`, `work-organization-team-members`, `development-practices`, `training-space`, `additional-module` (can appear **multiple times** with different content — iterate the array, don't dict by `sectionType`), `technologies-expected`, `technologies-optional`, `technologies-os`, `recruitment-stages`, `about-us-gallery`.

**DTO filter — skip** `technologies-expected`, `technologies-optional`, `technologies-os` (already covered by `technology_stack`, see that section), `recruitment-stages` (process meta, not the job), and `about-us-gallery` (photo gallery; `plainText` is a title-only stub — e.g. `"Tak się u nas pracuje, "` — with `textElements: []`). **Include** everything else, notably `about-project`, `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `work-organization-*`, `development-practices`, `training-space`, `additional-module`, `about-us-description` (company boilerplate, borderline — it renders on the offer page, keep it).

**Order:** preserve the response's array order — it matches the rendered offer page (`about-project` → work-organization* → `responsibilities` → requirements* → `offered`/`benefits` → extras → `about-us-*`). Don't hardcode an order.

**`plainText` format caveats:**

- One single line — **no newlines**; `plainText` is the section's `textElements` joined by `", "`. Sections are the only place to get line structure: join sections with `"\n\n"`.
- Don't try to strip a leading "title" token: some sections carry one (`about-project` → `"About the project, …"`, `technologies-*` → `"Expected, …"`), others **don't** (`requirements-expected` starts directly with the first requirement) — stripping by the first `", "` would delete real content.
- `textElements` can end in commas themselves → `",,"` artifacts in the joined text; harmless for search, strip only if cosmetics matter.
- Language follows the employer's authored language (Polish for most, English for 1005250898); the `languageCode=pl` param does not force Polish.
- Missing sections are normal (optional types are simply absent — same as `technologies-optional` in the stack section); `plainText` was present on every section in all samples, but treat missing/empty as `""`, never as an error.

**Cost:** a full `description` requires the per-offer detail fetch (`/offer/{id}/composed`) — **1 extra HTTP request per offer, and it must be curl_cffi** (the endpoint is fingerprint-gated, see "Anti-bot / effort notes"). A listing-only pipeline can never produce a full `description`; the truncated `jobDescription` + `aboutProjectShortDescription` are acceptable only as a teaser/keyword pre-filter fallback (strip the trailing `...` if you store them).

Recipe (extends the one in "Minimal effort approach"):

```python
DESC_SKIP = {"technologies-expected", "technologies-optional", "technologies-os",
             "recruitment-stages", "about-us-gallery"}
description = "\n\n".join(s["plainText"] for s in o["textSections"]
                          if s["sectionType"] not in DESC_SKIP
                          and s.get("plainText", "").strip())
# → 3 753 / 6 066 / 2 520 chars for the 3 sampled offers (vs ~246-char listing teasers)
```

**DTO mapping (implemented 2026-12-06):** `description` is rebuilt from `offer.sections[]` — the same render model the offer page uses — so section order = page order, each section headed by its per-offer `title` (sections are identified by `sectionType`, **never by matching title text** — titles are employer-written and vary per offer, e.g. "Recruitment for", "Tak organizujemy naszą pracę"), subsections inline under the parent. Model types rendered: `multi-paragraph` (paragraphs newline-joined), `bullets` (newline-joined), `open-dictionary`/`open-dictionary-with-icons` (item names comma-joined, `customItems` last — matches plainText order), `percentages` (`"80% New features"`). Skipped: the whole `technologies` parent (= technology_stack), `recruitment-stages`, and `about-us-gallery` subsections (gallery). `sections[]` was present on 529/529 sampled details; the flat textSections walk (`DESC_SKIP`, response order) survives only as a fallback for its absence. Detail fetch mandatory; listing `jobDescription`/`aboutProjectShortDescription` only as truncated teaser fallback; `aiSummary` never. **Revised later the same day: the composition emits HTML, not flat plain text** — section/subsection titles as `<h2>`/`<h3>` tags, content HTML-escaped, and the flat fallback wraps each section in a `<p>` — so the consumer's markdownify pass (pipeline/cli.py) renders titles as `##`/`###` markdown headings with blank-line separation (the earlier plain-text composition lost all section separation there).

## Assessing publication date

Publication dates are **absolute ISO 8601 UTC timestamps** and are available in **both** responses — no relative-only dates anywhere in the data plane, so no conversion is needed.

**Listing** (`jobOffers/listing/grouped` → `groupedOffers[]`, per grouped offer):

- `initialPublicated` — e.g. `"2026-11-18T13:24:06.527Z"` — **original posting date**
- `lastPublicated` — e.g. `"2026-12-03T13:24:06.527Z"` — **last publication/renewal date** (equals `initialPublicated` when never refreshed)
- `expirationDate` — e.g. `"2026-12-18T22:59:59Z"`

**Offer detail** (`/offer/{offerId}/composed` → `offer.publicationDetails`, same values):

- `dateOfInitialPublicationUtc` = listing's `initialPublicated`
- `lastPublishedUtc` = listing's `lastPublicated`
- `expirationDateUtc` / `expirationDateTimeUtc`, plus `isActive` (bool)

**Original vs renewal (important):** pracuj.pl lets employers re-publish/refresh offers, and the two fields diverge when that happens (verified: a RUBLON offer with `initialPublicated=2026-11-18` and `lastPublicated=2026-12-03`). The site's recency filter (`p=7`, "ostatnich 7 dni") and the rendered "Opublikowana : 3 grudnia 2026" label key on **`lastPublicated`** — so an old offer that was refreshed still shows up in "last 7 days". Use `initialPublicated` when you want the true first-posting date; use `lastPublicated` for "when did the recruiter last touch it". For dedup/freshness of a daily scrape, `lastPublicated` is the right recency signal.

**Renewal detection (`renewed_at`) — re-verified live 2026-12-04, listing only, no detail fetches needed:**

- Mapping: `renewed_at = lastPublicated` **iff** `lastPublicated != initialPublicated`, else `None` (equal ⇒ never refreshed, fresh post). `published_at = initialPublicated`.
- `lastPublicated != initialPublicated` reliably indicates a renewal: in a 12-offer PHP/Kraków sample, 11/12 had differing values (gaps of 3–15 days); the one fresh offer had identical values (`2026-12-04T09:35:34.123Z` on both fields).
- Listing values are **byte-identical** to the detail response's `publicationDetails.dateOfInitialPublicationUtc` / `lastPublishedUtc` for all 7 offers compared via curl_cffi — no drift, no timezone shift.
- The `p=7` filter was re-verified to key on `lastPublicated`: with `p=30` the sample had 12 offers; with `p=7` it had exactly the 11 whose `lastPublicated` ≥ 7 days back — including offers first posted 2026-11-09/11-13 (renewed in December) while excluding the one last touched 2026-11-20. Renewed old offers therefore **reappear** in recency windows.
- Renewals look like scheduled bumps, not edits: on every renewed offer the gap is an exact multiple of days and the **time-of-day (incl. the synthetic millisecond part) is preserved** exactly (e.g. `11-18T13:24:06.527Z` → `12-03T13:24:06.527Z`, 15 days). Day-level reliable; ignore sub-second precision.

**Reliability caveats:**

- Timestamps carry a millisecond part that looks synthetic (`.123Z` identical on both fields of one offer; `.88Z` on another) — treat the values as **day-level reliable**, don't trust sub-second precision.
- The dates are UTC ("Z"); the UI renders them as Polish day-level strings ("4 grudnia 2026") in local time, so near-midnight publications can differ by one calendar day between a naive UTC read and the site's display.
- `initialPublicated` is per grouped offer; all `offers[]` inside a group share it.

**Fallbacks (verified, if a response ever omits the fields):**

1. JSON-LD on the offer HTML page (fetch with curl_cffi): `<script type="application/ld+json">` contains a schema.org `JobPosting` with `datePosted` = `initialPublicated` value (e.g. `"datePosted":"2026-12-01T09:35:34.123Z"`) and `validThrough` = expiration — so JSON-LD gives the **original** date, not the renewal.
2. `GET https://massachusetts.pracuj.pl/OfferPage/SeoContent?offerId={id}&mode=split&languageCode=pl` (200, open to plain curl) — contains `title`/`description`/`breadcrumbs` but **no date**, so it is not useful for this.
3. The `p=1|3|7|14|30` filter can serve as a coarse recency proxy (bucket the offer into "published/refreshed within N days") if fields were ever missing — they currently are not.
4. Sitemap `lastmod` is not a fallback here: `sitemap.xml` is Cloudflare-challenged for plain HTTP clients.

## Technology stack (`technology_stack`)

**Live-verified 2026-12-04 on 7 offers (PHP filter) + 62 listing groups (PHP + JavaScript filters).**

**Listing (required techs only):**

- Path: `groupedOffers[].technologies[]` — flat string array, at the **group** level (shared by all `offers[]` in a group).
- Example: `["PHP", "C#", ".NET", ".NET Core", "SQL", "Git"]` (KUBO, offer 1005250898).
- Present and non-empty on all 62 groups probed (12 PHP/Kraków, 50 JavaScript/Kraków) — but it captures **only the "Expected" (wymagane) technologies**. Verified: for all 7 offers compared, listing `technologies[]` was exactly equal (same names, same order) to the detail response's expected-technology list.
- Free-form values appear too (the model is an "open dictionary"), e.g. `"OOP"`, `"Claude code"`, `"AI/LLM-powered services"`, `"shell scripting"` — expect non-canonical names and mixed casing (`"Git"` vs `"GIT"`, `"React"` vs `"React.js"`).

**Detail (where the optional techs live):**

- Required: `offer.textSections[]` → `sectionType == "technologies-expected"` → `textElements[]` (plain text variant: `plainText` = `"Expected, PHP, C#, ..."` — first token is the section title, use `textElements` instead).
- Optional: `offer.textSections[]` → `sectionType == "technologies-optional"` → `textElements[]`, e.g. `["Azure", "JavaScript", "Docker"]`. **The section is ABSENT when the employer provided no optional techs** (1 of 7 offers) — treat as empty, not as an error.
- Structured alternative (same data, richer model): `offer.sections[]` → `sectionType == "technologies"` → `subSections[]` → `subSections[].model.customItems[].name` for `technologies-expected` / `technologies-optional`. The `model` is `{"modelType": "open-dictionary", "dictionaryName": "ItTechnologies", "customItems": [...], "items": []}` — names may live in either `customItems` (free-form) or `items` (dictionary picks with `code`/`name`/icons; observed non-empty only in a third subsection type `technologies-os`, which carries operating systems: `Windows`/`macOS`/`Linux` — arguably out of scope for `technology_stack`).
- So the full required + optional stack is: `textElements` of `technologies-expected` + `technologies-optional` (dedupe if desired).

**Verdict:** the listing alone is **not sufficient** for the full stack — it gives the required subset only. To fill `technology_stack` with required + optional, a per-offer detail fetch (`/offer/{id}/composed` via curl_cffi impersonate='chrome') is required. If a listing-only pipeline is acceptable for a use case, `groupedOffers[].technologies[]` is a clean required-techs fallback. This mirrors the situation on theprotocol.it (listing = expected only; optional needs detail).

## Minimal effort approach (recommended recipe with example curl commands)

**Recipe: use the JSON API directly; you never need the HTML site.**

1. **List offers** (plain curl works — no cookies, no tokens, no JS):

```bash
curl "https://massachusetts.pracuj.pl/jobOffers/listing/grouped?rd=30&wm=home-office&wm=full-office&wm=hybrid&itth=40&wp=Krak%C3%B3w&p=7&pn=1&rop=50&iwhpl=true&subservice=1" \
  -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
# → {"groupedOffers":[{ "jobTitle":"PHP / C# Developer", "companyName":"KUBO",
#      "offers":[{"partitionId":1005250898, "offerAbsoluteUri":"https://www.pracuj.pl/praca/...,oferta,1005250898"}], ...}],
#    "offersTotalCount":11, "groupedOffersTotalCount":11}
```

2. **Advance**: loop `pn=1,2,...` until `groupedOffers == []` (or `len < rop`, or `pn > ceil(groupedOffersTotalCount/rop)`).

3. **Fetch full offer content** — `/offer/*` is Cloudflare-fingerprint-gated, so use `curl_cffi` (Chrome TLS impersonation), **not** plain curl/requests:

```bash
pip install curl_cffi
python - <<'EOF'
from curl_cffi import requests as cr
r = cr.get("https://massachusetts.pracuj.pl/offer/1005250898/composed?languageCode=pl",
           impersonate="chrome", timeout=30)
o = r.json()["offer"]
print(o["attributes"]["jobTitle"], "|", o["attributes"]["displayEmployerName"])
print(o["attributes"]["offerAbsoluteUrl"])
text = "\n".join(t["plainText"] for t in o["textSections"])   # everything incl. techs/recruitment — for a description DTO use the DESC_SKIP filter ("Job offer description")
techs = [t for sec in o["textSections"]
         if sec["sectionType"] in ("technologies-expected", "technologies-optional")
         for t in sec.get("textElements", [])]                # required + optional stack
EOF
```

4. Use one shared HTTP session (cookies are not required; `__cf_bm` is set automatically and can be ignored). Keep a sane delay (e.g. 1–2 s between detail fetches) as a courtesy — 25 rapid listing requests returned all 200 with no 429, but behavior under sustained load is unverified.

Tip: `curl_cffi`'s `impersonate="chrome"` also fetches the listing/HTML pages fine, so you can use it uniformly for everything; plain curl suffices for everything except `/offer/{id}/composed`. Swapping `languageCode=pl` → `languageCode=en` on either endpoint localizes labels/teasers/aiSummary without changing result sets — see "English locale".

## Anti-bot / effort notes

- **Cloudflare in front of everything** (`server: cloudflare`, `cf-ray` served from WAW edge, `__cf_bm` bot-management cookie).
- **HTML pages (`it.pracuj.pl`, `www.pracuj.pl`)**: plain curl/requests → `403` + `cf-mitigated: challenge` ("Just a moment..."). Full browser headers don't help; it's TLS/JA3 fingerprinting. curl_cffi with `impersonate="chrome"` returns `200` with full SSR content, so **a headless browser is NOT needed**; stealth beyond TLS impersonation is not needed.
- **API gateway `massachusetts.pracuj.pl`**: listing/count/facet/metadata endpoints are **open to plain curl** (200 JSON, no cookies/tokens, no challenge). Only the detail endpoint **`/offer/{id}/composed`** is fingerprint-gated (consistent 403 challenge for curl/Python-requests even with browser headers incl. Origin/Referer); curl_cffi Chrome impersonation passes it statelessly (verified on multiple offers).
- **No rate limiting observed**: 25 back-to-back listing requests → all 200, no 429, no challenge escalation, no `Retry-After` headers. Unverified under heavy sustained load; no evidence of IP blocking from a residential IP.
- **No auth/tokens anywhere** for public listing/offer data. No API key, no GraphQL, no session cookies needed.
- `robots.txt` (served 200 to curl) is Cloudflare-managed "content signals": `search=yes, ai-train=no, use=reference`, with `Disallow: /` for GPTBot, CCBot, ClaudeBot, anthropic-ai, etc. — factor this into your scraping policy/compliance decisions.
- The justjoin.it takeover popup on it.pracuj.pl is a UI nuisance only; scraping via the API never touches it. Grupa Pracuj appears to be funneling it.pracuj.pl traffic to justjoin.it, so expect the it.pracuj.pl frontend to eventually be retired — the massachusetts API is the stable interface to pracuj.pl offer data.

## Query construction & value enumeration (2026-12-06)

Live-probed 2026-12-06 (~50 requests to `massachusetts.pracuj.pl` + a few curl_cffi fetches of `it.pracuj.pl` pages; all counts below were observed that day, subservice=1 unless noted). Scope: how the board can be queried, whether the value vocabularies (technologies, cities, work modes, seniority) are enumerable, and how invalid values behave — input for the design decision "accept arbitrary user URLs (A) vs generate queries from canonical dimensions (B)".

### Q1 — Query surface per dimension

Baseline for comparison throughout: `GET /jobOffers/listing/count?pn=1&rop=50&iwhpl=true&subservice=1` → `{"offersCount":6078,...}`.

| dimension | API param | value space | semantics | notes |
|---|---|---|---|---|
| technology | `itth` (repeatable) | integer IDs from the `itTechnologies` dictionary (see Q2) | **union (OR)**: `itth=33&itth=40` → 256 = 230+39−13 overlap; a bogus extra ID adds nothing (`itth=40&itth=99999` → 39) | NOT the label; "php" is not accepted, only IDs |
| city/region | `wp` (repeatable?) | city **display names** (`Kraków`, URL-encoded) and **region names** (`małopolskie` → 1903) | intersection with other dims | ASCII near-misses silently under-match (`wp=Krakow` → 4 vs `Krak%C3%B3w` → 11 — known trap, the slug resolver in the pipeline exists for this); see Q2 for enumeration |
| work mode | `wm` (repeatable) | `home-office` \| `full-office` \| `hybrid` \| `mobile` (dictionary-confirmed) | **union (OR)**: `wm=home-office&wm=hybrid` → 5324 (2056 + 4346 − overlap) | counts: hybrid 4346, home-office 2056, full-office 1974, mobile 30 |
| recency | `p` | `1` \| `3` \| `7` \| `14` \| `30` (dictionary `periods`) | window on `lastPublicated` (see "Assessing publication date") | anything else → **HTTP 400 with empty body** (explicit error, e.g. `p=99`) |
| radius | `rd` | km integer; no cap observed | widening: `wp=Kraków` no-rd → 1878, `rd=30` → 1894, `rd=999` → 2259 | ignored (no effect) when no `wp` is set |
| seniority | — | **NOT EXPRESSIBLE.** Verified exhaustively (see below) | — | position levels exist only as *display data* |
| IT specialization | `its` (repeatable?) | slug codes: `backend`, `frontend`, `fullstack`, `ai-ml`, … (22 values, dictionary-confirmed; semantic slugs) | `its=backend` → 727, `its=frontend` → 75 | bonus dimension, works |
| employment type | `et` (repeatable) | IDs 1–21 (facet-observed; no labels in open endpoints) | `et=17` → 369 | |
| work schedule | `ws` | `0` pełny etat \| `1` część etatu \| `2` dodatkowa (dictionary `workSchedules`) | `ws=1` → 80 | |
| contract type | `tc` (repeatable) | `0`–`7` (dictionary `contractTypes`; **`3` = kontrakt B2B** → 3607) | | |
| boolean flags | `sef`, `ao`, `df`, `ua`, `wpl`, `ap`, `hs` | `true`/`false` | `sef=true` → 105; unrecognized non-booleans → 400 | identified params, unidentified meaning |
| pagination | `pn`, `rop` | page / rows per page | see "Pagination" | |
| content language | `languageCode` | `pl`/`en` (+silent fallback) | not a filter | see "English locale" |
| `es` | recognized, **unidentified**: `es=0..4` → 200 (only `es=1` changes scope: 47261 offers — some widened-search mode), `es=5+` → 400 | | | |

**Seniority — honest answer: the listing API cannot filter by it.** Probed as filter params: `positionLevel`, `positionLevels`, `pl`, `pp`, `po`, `pos`, `ps`, `plev`, `level`, `ep`, `lv`, `experienceLevel`, `exp` — with values `senior`, `starszy`, AND the *real* positionLevel dictionary codes (`pl=17` junior, `pl=4` mid, `pl=18` senior): **all returned the unfiltered baseline 6078** (silently ignored, the dangerous class). `groupBy=pl` and `groupBy=positionLevel` on `count/grouped` → `[]` (no such facet). The 11-value `positionLevels` dictionary exists (junior 17 / mid 4 / senior 18 / expert 19 / manager 5,20 / director 6 / …) but is used only to *label* offers — the listing returns `groupedOffers[].positionLevels[]` per offer. **Seniority can only be applied post-hoc** by matching those display strings; it cannot narrow the query.

**Path grammar codes (Q1/Q4).** The `label;code` URL grammar is generic, not a closed set of `wp`/`p`: live-verified via curl_cffi that the frontend resolves all of

- `krakow;wp` → `wp=Kraków` (label IS the value; needs the resolver),
- `ostatnich 7 dni;p,7` → `p=7` (value inside the code part),
- `php;itth,40` → `itth=40` (SEO slug is decorative; the code part carries the ID),
- `backend;its,backend` → `its=backend`,
- `kontrakt b2b;tc,3` → `tc=3`.

Pattern: `;{param},{value}` in a path segment, or `;wp` where the segment label is the (city) value. Any API param could in principle appear as `;{param},{value}` — the current `_translate_url` handles this shape generically. There is no `;positionLevel,…` in practice (the it.pracuj.pl UI has no position-level filter).

### Q2 — Enumeration of valid values

**itth ID → count: one open request, complete.** `GET /jobOffers/listing/count/grouped?pn=1&rop=50&iwhpl=true&subservice=1&groupBy=itth` (plain curl, no filters needed) → the **full facet table: 244 IDs with hit counts** (sum of counts 12418 > 6078 offers — offers carry multiple techs). The facet table is **global**: byte-identical with and without an `itth=40` filter, and a bogus `itth=99999` filter does not add a `99999` key — so this endpoint always enumerates the live vocabulary and never echoes junk filters. It also lets you prune dead dictionary entries (99 of 343 dictionary techs had zero facet presence; 2 facet entries had count 0).

**itth ID → name: no open massachusetts endpoint — the frontend page embed is the vector.** Probed `/dictionaries/*`, `/dictionary/*`, `/api/dictionaries/*`, `/api/facets`, `/subservices/metadata`, … on massachusetts → all 404. But **one curl_cffi fetch of any it.pracuj.pl listing page** (e.g. `https://it.pracuj.pl/praca/krakow;wp`) returns the SSR HTML whose `__NEXT_DATA__` embeds the dehydrated React Query cache — including the full **named dictionaries**:

```
props.pageProps.dehydratedState.queries[].queryHash:
  ["dictionary","itTechnologies",?]        343 × {"code","name"}  — covers ALL 244 live facet IDs
  ["dictionary","positionLevels","pl"]     11  × {id,name,code}
  ["dictionary","workModes","pl"]          4   {"code":"full-office","name":"praca stacjonarna"}, …
  ["dictionary","periods","pl"]            5   {"code":"1","name":"24h"}, …
  ["dictionary","regions"]                18   voivodeships + zagranica, {"code","name"}
  ["dictionary","itSpecializations"]      22   semantic slugs ("backend", "ai-ml", …)
  ["dictionary","workSchedules","pl"]      3
  ["dictionary","contractTypes","pl"]      8
  ["dictionary","categories","pl"]        15   IT bronzing tree (id/parentId/level)
  ["dictionary","countries"]             170
  ["dictionary","timeUnits","pl"]          2
  ["dictionary","itTechnologiesPosition"]  22 codes — the techs preselected in the UI filter panel
```

Cross-check: `343 dictionary entries ⊇ 244 facet IDs, intersection = 244/244, missing = 0`. **Complete itth enumeration = 2 requests** (facet table via plain curl + one curl_cffi page for names), refreshable on a schedule. Full table (ID → name → count, 2026-12-06) at the end of this section.

**Cities (`wp`) are NOT enumerable via open endpoints** — a key finding:

- `count/grouped?groupBy=wp` → `[]` (no city facet);
- no location/autocomplete endpoint found on massachusetts (`/locations*`, `/workplaces`, `/cities*` guesses → 404);
- `it.pracuj.pl/sitemap.xml` → **404** (no sitemap at all; robots.txt has no Sitemap line either) — so SEO-landing-page enumeration is out for this host;
- the `__NEXT_DATA__` dictionaries contain regions (18) and countries (170) but **no city list** — the city picker presumably lazy-loads from an endpoint behind the Cloudflare/Next layer.

What IS known about the `wp` value space: city **display names** with Polish diacritics (`Kraków`) and **region names** (`małopolskie`), both accepted directly. The reliable user-input path stays the existing slug resolver (`_resolve_city` reads the fully-resolved `wp` out of the page's dehydrated `["jobOffers",{...}]` queryHash — verified again 2026-12-06: pages like `/praca/php;itth,40` dehydrate to `["jobOffers",{"itth":["40"],"pn":1,"rop":50},"It",true,"pl"]`, city pages to `{"rd":30,"wp":["Kraków"],...}`). Beware validating cities by count queries: `wp=Atlantis` → 0 (looks like "no matches") and `wp=Krakow` (ASCII) → 4 (silently wrong subset) — neither is distinguishable from a valid value by the API response alone.

**Work modes / recency: fully enumerable.** `groupBy=wm` → `hybrid 4346, home-office 2056, full-office 1974, mobile 30`; `groupBy=p` → `1: 964, 3: 3359, 7: 5560, 14: 5962, 30: 6075` — matching the embedded `workModes`/`periods` dictionaries exactly. `its` values are self-describing slugs. `et` IDs (1–21) are enumerable via `groupBy=et` but **their labels are not exposed** by any open endpoint probed so far (not in the embedded dictionaries either — only facet counts).

### Q3 — Invalid values, per dimension

| test (baseline 6078) | result | class |
|---|---|---|
| `itth=99999`, `itth=abc` | `offersCount: 0` | (iii) 0-results, indistinguishable from no-matches |
| `itth=40&itth=99999` | 39 (= `itth=40` alone) | union; junk ID silently contributes nothing — (ii)-ish but harmless |
| facet echo under `itth=99999` | full 244-key table, **no 99999 key** | facet does NOT reveal the bogus filter |
| `wp=Atlantis` | `offersCount: 0` | (iii) |
| `wp=` (empty) | 6078 = baseline | (ii) silently ignored |
| `wp=Krakow` (ASCII near-miss) | 4 vs correct 11 | **(ii) DANGEROUS: silent wrong subset**, no error signal |
| `wm=teleport` | `offersCount: 0` | (iii) |
| `p=99` | **HTTP 400, empty body** | (i) explicit error — the only hard-validated dimension |
| `sef=senior`, `es=senior`, `wpl=18`, `es=100000` | HTTP 400, empty body | (i) — recognized params, value-validated |
| `positionLevel`/`pl`/… (seniority, any spelling incl. real codes 17/18/4) | 6078 = baseline | **(ii) DANGEROUS: silently ignored** — user believes seniority is filtered |
| `rd=999` (with `wp`) | 2259 vs 1894 (`rd=30`) | not an error; widens the net — treat rd as a knob, not a filter |
| `rd=999` (no `wp`) | 6078 = baseline | (ii) ignored, harmless |

Practical validation recipe: compare `offersCount` of the query **without** the param vs **with** it — equality means "ignored", 0 means "invalid or genuinely empty" (disambiguate itth/wm against the facet table: an ID not in the 244-key facet table is invalid, not empty).

### Q4 — Can arbitrary user URLs be translated reliably?

Partially — with caveats. Everything the it.pracuj.pl UI encodes lands in the path+query grammar and the current `_translate_url` passes unknown `;param,value` segments and query params through, so `its`, `tc`, `et`, `ws` (all live API filters) already work today. The traps:

1. **Silent no-op dimensions** — if a URL ever carries a filter the API ignores (position level is the proven case; an arbitrary URL from a *different* pracuj vertical might carry more), the scrape silently widens: more or different offers than the user's URL implies, no error anywhere.
2. **City near-misses** — `krakow;wp` must go through the frontend resolver (already implemented); any bypass (e.g. taking the raw label) silently under-matches. The resolver depends on it.pracuj.pl SSR + curl_cffi continuing to work — the fragile leg of design (A).
3. **itth must be an ID** — a user pasting a URL *without* `itth` loses the technology dimension entirely (nothing in the URL says "PHP" except the SEO slug `php;`, which the API ignores); with `itth,40` it's reliable. Hardcoding an ID→tech map is unmaintainable (343-entry dictionary, 244 live, drifts daily — count-0 and count-1 entries churn).
4. Params the translator owns (`pn`, `rop`, `subservice`, `iwhpl`, `languageCode`) are correctly stripped from user URLs today.

### Verdict — design (A) vs (B)

**Design (B) — canonical dimensions, queries generated — is strongly supported for this host**, with one honest gap:

- **technologies: enumerable** — name→code from the embedded `itTechnologies` dictionary (1 curl_cffi page fetch), liveness+counts from the open facet endpoint (1 curl). User writes "PHP", pipeline writes `itth=40`. No hardcoding: both endpoints refreshable, drift detectable (facet keys ⊆ dictionary codes).
- **work modes: enumerable** — fixed 4-code vocabulary, dictionary+facet confirmed. Remote = `wm=home-office` as its own flavor.
- **recency: enumerable** — fixed 5-value vocabulary, 400-enforced.
- **cities: not enumerable, but resolvable** — no open city list exists; validate/resolve through the same `__NEXT_DATA__` mechanism the slug resolver uses, or accept region names (18, enumerable). This is the one dimension where user input needs a resolver, not a vocabulary.
- **seniority: not expressible in the query at all** — must be a post-filter on `groupedOffers[].positionLevels[]` strings (junior 17 / mid 4 / senior 18 / expert 19 codes exist as display data only). Both designs handle it identically: fetch, then filter client-side. Be explicit in the UX that seniority narrows *results*, not *crawling*.

Top traps, either design: (1) silently-ignored params (seniority) masquerading as filters; (2) ASCII city near-matches returning wrong subsets; (3) `itth=99999`-style typos → 0 results without error — validate every ID against the facet table before use; (4) the dictionary page fetch depends on Cloudflare-walled it.pracuj.pl + curl_cffi — cache it, refresh occasionally, don't fetch per-run.

### Appendix — full itth facet table (2026-12-06, count desc)

`id name count` — from `count/grouped?groupBy=itth` ∩ `itTechnologies` dictionary:

```
  36 SQL                            1007
  37 Python                         829
 268 Jira                           614
  87 Git                            437
  38 Java                           411
 269 Confluence                     369
 218 Kubernetes                     326
 214 Microsoft Azure                 308
 211 Docker                         297
 213 AWS                            272
 209 Linux                          236
  33 JavaScript                     230
 265 BPMN                           210
 264 UML                            193
 189 PostgreSQL                     180
  39 C#                             179
 230 SAP                            172
 194 Oracle                         167
 210 Windows Server                 164
 147 Azure DevOps                   156
  42 TypeScript                     148
 110 Spring Boot                    144
  93 Jenkins                        142
 344 Databricks                     141
 215 Google Cloud Platform          138
  51 PowerShell                     132
  75 .NET                           131
 156 Terraform                      128
  41 C++                            128
  94 Kafka                          124
 272 Microsoft Power BI             110
  52 Bash                           109
  77 Angular                        106
  83 Microsoft Excel                102
 121 Active Directory               100
  43 Kotlin                         98
  34 HTML                           96
 119 Enterprise Architect            87
 151 GitLab                          86
  92 Maven                           83
 180 SoapUI                          82
  35 CSS                            78
  89 Hibernate                      74
 123 Pandas                         69
 293 LangChain                      67
  46 PL/SQL                         67
 212 Android                         66
 166 Grafana                         65
 313 GitHub Actions                  65
  76 React.js                        65
 190 Microsoft SQL Server            63
 168 scikit-learn                    62
 314 GitHub                          61
 333 Postman                         61
 331 JUnit                           60
 207 SAP HANA                        59
 291 GitHub Copilot                  59
  54 C                               57
  82 Spring Framework                53
 232 Salesforce                      52
  16 Figma                           49
 266 SAP ABAP                        49
 192 Redis                           46
 332 Playwright                      46
 129 Ansible                         45
 233 Microsoft Dynamics              45
 114 Apache Spark                    44
  97 Selenium                        44
 191 MongoDB                         43
 294 LangGraph                       41
 162 Prometheus                      40
 271 Xray                            40
 188 MySQL                           39
  40 PHP                             39
  73 Node.js                         39
 226 iOS                             34
 285 Claude                          34
  80 .NET Core                       34
 262 VMware                          33
 342 FastAPI                         33
 141 Android SDK                     31
  96 RabbitMQ                        31
 299 OpenAI API                      30
 312 Bitbucket                       29
  47 T-SQL                           28
 175 Zabbix                          26
 276 Snowflake Data Cloud            26
  85 Django                          26
 283 ChatGPT                         25
 286 Claude Code                     25
 184 Tableau                         23
 308 dbt                             23
   4 Adobe Photoshop                 23
 134 Apache Airflow                  21
 197 Azure SQL                       21
 219 SharePoint                      21
  70 Groovy                          21
 128 TensorFlow                      20
 195 Elasticsearch                   20
   1 Adobe Illustrator               19
 124 Flask                           19
 165 Kibana                          19
 178 Splunk                          19
 301 PyTorch                         19
  61 Swift                           19
 236 Mule ESB                        18
 277 Cisco                           18
 337 Fortinet                        18
 152 Gradle                           17
  50 Go                              15
  62 R                               15
  84 Vue.js                          15
 315 Helm                            14
 225 OpenShift                       13
 320 Next.js                         13
 330 Cypress                         12
   2 Adobe InDesign                  11
 201 Firebase                        11
 223 Red Hat                         11
 329 Microsoft Teams                 11
  98 Symfony                         11
 117 Google Analytics                 10
 239 Visual Studio                    10
  88 Entity Framework                10
 127 Laravel                         9
 231 SAS                             9
 138 Puppet                          8
 216 MacOS                           8
 288 Cursor                          8
 290 Gemini                          8
  79 ASP.NET                         8
 115 Hadoop                          7
 120 Archimate                       7
 126 React Native                    7
 136 Flutter                         7
 167 Keras                           7
 196 Azure Cosmos DB                 7
 202 DynamoDB                        7
 217 WordPress                        7
 263 Veeam                           7
 267 Cucumber.js                     7
 311 ArgoCD                          7
 341 Wireshark                       7
  45 Scala                           7
   5 Adobe XD                        7
 238 Visual Studio Code               6
 334 Pytest                          6
 104 ASP.NET MVC                     5
 179 Appium                          5
 200 SQLite                          5
 205 DB2                             5
 221 Ubuntu                          5
 325 Miro                            5
 336 Burp Suite                      5
  56 Dart                            5
  95 npm                             5
 101 WCF                             4
 105 ASP.NET Core MVC                 4
 176 Nagios                          4
 220 CentOS                          4
 273 Looker                          4
 274 SAPUI5                          4
  49 Ruby                            4
  55 Rust                            4
  64 COBOL                           4
 102 WPF                             3
 118 Google Tag Manager               3
 150 SVN                             3
 154 HAProxy                         3
 161 Consul                          3
 163 Gatling                         3
 164 Logstash                         3
 169 Informatica PowerCenter          3
 198 MariaDB                         3
 222 Debian                          3
 224 OpenStack                       3
 241 IntelliJ                        3
 244 Android Studio                   3
 281 AutoGPT                         3
 292 HuggingFace                     3
 295 Llama                           3
 324 Vite                            3
 327 Asana                           3
 339 Metasploit                      3
  44 Objective-C                     3
  57 Elixir                          3
  69 Perl                           3
 139 Chef                            2
 145 TeamCity                        2
 148 Cloudflare                      2
 157 Varnish                         2
 158 webpack                         2
 160 Yarn                            2
 171 Microsoft SSIS                  2
 203 Cassandra                       2
  21 InVision                        2
 242 Vim                             2
 279 Trello                          2
 307 Lucidchart                      2
 318 FreeRTOS                        2
  32 Zeplin                         2
 322 Redux                           2
 323 Tailwind CSS                    2
 335 Vitest                         2
  74 jQuery                          2
  81 Express                        2
 103 Microsoft IIS                   1
  11 Axure                           1
 131 Xamarin                         1
 143 Bower                           1
 146 Octopus Deploy                   1
  15 Dynamo                          1
 172 Oracle Data Integrato           1
 174 IBM WebSphere                    1
 206 Neo4j                           1
 229 IBM Cloud or Watson              1
 234 webMethods                      1
 235 Oracle Service Bus               1
 237 Raspberry Pi                    1
 245 Eclipse                          1
 249 Xcode                           1
 278 Slack                           1
  28 ProtoPie                        1
 287 CrewAI                          1
 298 Ollama                          1
   3 Adobe Lightroom                  1
  30 Sketch                          1
 303 vLLM                             1
 316 Terraform Cloud                 1
 319 STM32                           1
 321 Nuxt.js                         1
 326 Notion                          1
 338 Kali Linux                      1
 340 OWASP ZAP                       1
 343 NestJS                          1
  48 SCSS                            1
   6 Affinity Designer               1
  63 VB.NET                          1
  68 MATLAB                          1
  78 Angular.js                      1
  86 Ruby on Rails                    1
  90 NHibernate                      1
 284 ChromaDB                        0
 302 Qdrant                          0
```
