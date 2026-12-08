# justjoin.it — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl + JS bundle inspection).

Cross-reference: `docs/scraping/justjoin.it.md` (JSON API, pagination, anti-bot for scraping — applies here too). No account was created and no application was submitted; the Case A submit endpoint was probed only with a nonexistent offer ID and a non-bindable content type.

## How applying is initiated (offer-level apply data)

The offers API listing (`GET https://justjoin.it/api/candidate-api/offers?...`, see scraping doc) carries **three apply-related fields on every element of `data[]`** (live-verified, 594 offers across 8 categories, 7-day windows):

| Field | Observed values | Meaning (live-verified) |
|---|---|---|
| `applyMethod` | `"form"` \| `"external"` | **Case A vs B discriminator.** `form` = board-hosted application; `external` = redirect out |
| `applyUrl` | `null` iff `applyMethod=="form"`; https URL iff `"external"` | raw external apply target (employer-entered, **unvalidated free text**) |
| `applyFirstVariant` | `null` \| `"control"` \| `"labelled"` | A/B-test bucket for the apply button label (stored in sessionStorage; also sent in `ExternalApply` analytics). **Not** an apply-mode signal — it appears on both form and external offers. Ignore it |

**Correlation is exact in the sample: `applyMethod=="form"` ⟺ `applyUrl==null`** (594/594). The frontend also has an internal enum `applyUrl=1, applyForm=2, oneClickApply=3` (bundle-verified) — three UI paths: external link, hosted form, logged-in 1-click.

**Pitfall — detail response differs:** the offer-detail API (`GET .../offers/{slug}`) has **no `applyMethod`/`applyFirstVariant`** (contrary to what the listing fields would suggest); it carries `applyUrl` (null for Case A — live-verified on 6 form + 1 external detail) and adds `appliedAt` (always `null` for anonymous requests; presumably your own application date when authenticated — inferred). It also exposes `id` (the `jobAdvertisementId` needed by the Case A submit endpoint — live-verified). **Classification is possible at listing level only**, which is fine: no detail fetch is needed to classify.

**Prevalence (7-day windows, 8 categories, 594 offers):** Case A (`form`) **126 (21.2%)**, Case B (`external`) **468 (78.8%)**. External is the dominant mode on this board.

## Case A — board-hosted CV submission

All endpoint facts below are from the live JS bundles of the offer page (Next.js/Turbopack chunks) plus live probes; verification status is marked per claim.

### Entry point

The offer page (`https://justjoin.it/job-offer/{slug}`, SSR) renders an apply island (`ApplyIsland` / `OfferDetailsFloatingApplyIsland` components — bundle-verified). For `form` offers it opens a client-side modal (`ApplyForm`) with fields: **name, email, message (cover letter, optional switch), CV attachment, consent checkboxes** (i18n keys `applyForm.name/email/message/attachment*/...` — bundle-verified). **No phone field exists** (neither in i18n nor in the submit payload — bundle-verified).

### Submit endpoint (Case A core)

**Live-verified route + bundle-verified payload shape:**

```
POST https://justjoin.it/api/candidate-api/justjoinit/applications/{offerDetailId}
headers:
  x-skip-tenant: true        ← REQUIRED, see pitfall below
  Content-Type: multipart/form-data
  Authorization: Bearer <token>   ← only when logged in
body (multipart fields, from bundle module 63298):
  Email                      candidate email
  Name                       candidate name
  Message                    cover letter
  Source                     applySource (internal enum: form apply = "applyForm"/2 — inferred)
  Attachment                 CV file, OR:
  CvId + CvType              stored wallet CV reference (logged-in 1-click apply)
  JobAdvertisementLocationId locationId of the variant
  JobAdvertisementSlug       offer slug
  FutureConsentAccepted      "true"/"false" (per-offer future-recruitment consent)
  CustomConsentAccepted      "true"/"false" (per-company custom consent)
  MarketingConsentAccepted   "true"/"false" (marketing, global)
  RecaptchaToken             Google reCAPTCHA v2 token (fallback path)
  TurnstileToken             Cloudflare Turnstile token (primary path)
  Language                   UI language
```

- The `{jobBoard}` path segment is `justjoinit` for justjoin.it (the board enum is `rocketjobs|justjoinit`; the offers API error instance `/candidate-api/justjoinit/offers` confirms the segment — live-verified). `{offerDetailId}` is the detail response's `id` (GUID), NOT the slug.
- **Anonymous apply is blocked at identity verification:** a POST (with `x-skip-tenant: true`, nonexistent offer GUID, disposable `example.invalid` email) returns **HTTP 400** `{"title":"recruitmentProcess.identityVerificationFailed","detail":"Identity verification failed.","instance":"/api/v1/applications"}` (live-verified). The check fires before offer-ID validation. This is the server-side enforcement of the anti-bot gate (below); a valid Turnstile/reCAPTCHA token is presumably what passes it (inferred — untested, since obtaining one requires a real browser widget and passing it would mean submitting).
- **Route-existence probes (live-verified):** `GET` on the same URL → **405** (route exists, method not allowed); without the `x-skip-tenant` header every candidate-profile route returns **404** — the Next proxy at `/api/candidate-api` only forwards candidate/auth routes when `x-skip-tenant: true` is present (the frontend client sets exactly this header for all `skipTenant` calls — bundle-verified). Pitfall: **any curl probe of these endpoints without the header misleadingly 404s.**

### Auth requirements

- **No account is needed to submit** (the form collects name/email directly, and offers optional silent account creation — see consents) — bundle-verified UI, but **the anonymous path still requires the CAPTCHA/identity gate** (live-verified 400 above).
- **Candidate account login** (bundle-verified, routes live-confirmed to exist): `POST /api/candidate-api/authentication/login` `{email, password}` → tokens; `PUT .../authentication/refresh-token`; `POST .../authentication/revoke-tokens`. Bearer token is attached by the client to all candidate-gateway calls. `GET .../candidates/me/cv-documents` with `x-skip-tenant: true` → **401 without token** (live-verified).
- Registration itself was not investigated (hard rule: no account creation). Login pages exist under `justjoin.it/profile`; SSO base `sso.rocketjobs.pl` appears in config (bundle-verified).

### CV upload mechanics

Two distinct paths (both bundle-verified; presigned flow live-confirmed to be auth-gated):

1. **Anonymous form:** CV goes **directly into the application POST as the `Attachment` multipart part**. Constraints (bundle-verified): **PDF only** (`["pdf"]`; MIME map also knows jpg/png/doc/docx but the apply form restricts to PDF), **max 5 MB** (`attachmentFileSize {size: 5}`).
2. **Logged-in "CV wallet":** `GET .../candidates/me/cv-documents/upload-url?filename={name}` (with Bearer + `x-skip-tenant`) returns a presigned URL → **PUT** the binary there → `POST .../candidates/me/cv-documents/{cvDocumentId}` `{filename}` registers it → `PUT .../candidates/me/cv-documents/main` sets the default. CVs can be parsed into a structured stored profile: `POST .../candidates/me/deep-profile/draft/from-cv/{cvDocumentId}` (also `from-linkedin` with a LinkedIn URL). **This stored profile is what enables 1-click apply:** the submit payload then carries `CvId`+`CvType` instead of an attachment (bundle-verified; `1_click_apply` unleash flag exists).

### Identity verification (Rocket ID)

Logged-in candidates are pushed through **Rocket ID** identity verification: `GET/POST .../candidates/me/identity-verification/sessions` (`{surface}`), `GET .../candidates/me/identity-verification` → `{isVerified}`. Experiment `APPLY_FORM_IDENTITY_VERIFICATION` gates the apply form for logged-in users on verified status (bundle-verified). Site marketing copy: "verify your identity with Rocket ID… Recruiters will see that there is a human behind your application, not a bot." Rocket ID is also a **Chrome extension that auto-fills external ATS forms** (`rocketIdApply` + `Apply with Rocket ID` strings — bundle-verified), i.e. justjoin's own answer to Case B friction.

### Verified vs inferred summary

- **Live-verified:** route + verb + tenant header + 400 identity gate on POST; 405/401/404 status oracles; `applyUrl` at detail level; consents/`id` fields on detail; external prevalence.
- **Bundle-verified (not executed):** exact multipart field set; PDF/5 MB limits; presigned CV upload chain; login/refresh endpoints; identity-verification endpoints; silent account creation.
- **Inferred:** valid Turnstile token passes the identity gate for anonymous submissions; logged-in + verified users skip the CAPTCHA; `Source` field values.

## Case B — external redirects

### Detection

`applyMethod=="external"` + non-null `applyUrl`, both **at listing level** — classification costs 0 extra requests. The UI opens `applyUrl` directly (`window.open`, no justjoin redirect wrapper — bundle-verified); it only tracks the click (PostHog `ExternalApply` event with `applyUrl`, `applySource`, `applyFirstVariant`; server-side history confirmation endpoints exist: `POST /{board}/applications/redirects/{redirectId}/confirm`, `PATCH .../candidates/application-history/{id}/confirm` — bundle-verified).

**Pitfall: `applyUrl` is unvalidated employer free text.** In a 594-offer sample: 4 URLs are emails pasted as `https://<email>@domain` (e.g. `https://jolly.machchhar@aloissolutions.com` — the userinfo part silently routes to the domain), 3 are Gmail-Share links (`www.google.com/url?q=...`), and there are one-off form tools (Airtable, Typeform, Tally, Asana forms), shorteners (`bit.ly`, `smrtr.io`), and even a government careers page. **Never assume `applyUrl` is an ATS form.**

### Destination classification (468 external offers in the sample; 432 distinct URLs — multilocation variants duplicate the same URL, up to 7×)

| Destination class | Offers | Example (observed) | Live-checked redirect behavior |
|---|---|---|---|
| Company careers page (own site) | 157 (33.5%) | `careers.epam.com`, `careers.allegro.eu`, `sii.pl`, `itds.pl`, `aw.gov.pl` | direct 200 |
| **Traffit** (PL ATS) | 102 | `antalpl.traffit.com/public/form/a/{hash}` | direct 200 |
| **e-Recruiter** (PL ATS) | 70 | `system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?WebID={guid}` | 302 → `form.erecruiter.pl/form/{guid}` (live-verified) |
| **Recruitify** (PL ATS) | 60 | `linkgroup.recruitify.ai/job/{uuid}?sourceId=37` | direct 200 |
| Misc form tools / shorteners | 14 | `form.typeform.com`, `tally.so`, `airtable.com`, `bit.ly`, `jsv3.recruitics.com` | varies |
| **Workday** | 13 | `statestreet.wd1.myworkdayjobs.com/...` | direct 200 |
| **TomHRM** (PL ATS) | 12 | `tomhrm.app/ats/.../jobs/pl/2408` | direct 200 |
| **Elevato** (PL ATS) | 8 | `itfs.elevato.net/pl/...` | direct 200 |
| **PeopleForce** | 6 | `webellian.peopleforce.io` | redirects to `/users/sign_in` |
| **Greenhouse** | 4 | `grnh.se/{id}` shortener | shortener (bogus id → 404) |
| **SmartRecruiters** | 4 | `smrtr.io/{id}` | 302 → `jobs.smartrecruiters.com/{company}/{id}` (live-verified) |
| Broken (email-in-URL / Google-redirect links) | 7 | see pitfall above | garbage |
| **Teamtailor** | 3 | `b3consultingpoland.teamtailor.com` | direct 200 |
| **HR-Manager** | 2 | `candidate.hr-manager.net/ApplicationInit.aspx?...` | direct 200 |
| **Ashby** | 2 | `jobs.ashbyhq.com/...` | direct 200 |
| **Recruitee** | 2 | `thecodest.recruitee.com` | direct 200 |
| **Lever** | 1 | `jobs.eu.lever.co/...` | direct 200 |
| **Workable** | 1 | `apply.workable.com/...` | direct 200 |

Polish-market ATS vendors (Traffit + e-Recruiter + Recruitify + TomHRM + Elevato) account for **~54%** of external offers — automating Case B means writing per-vendor ATS submitters, dominated by domestic systems, not by Greenhouse/Lever/Workable.

## Case A vs B detection at listing level

**Yes — trivially.** `data[].applyMethod` alone classifies every offer (`form` vs `external`, exact in 594/594 offers); `applyUrl != null` is an equivalent check. No detail fetch needed for classification. The detail fetch is needed **only for Case A** (to get `id` for the submit URL, plus `informationClause`/`futureConsent`/`customConsent` consent texts — detail-only fields, live-verified).

## Consents & legal requirements

- `informationClause` — RODO/GDPR clause, per-offer, on the **detail response only**; displayed in the apply modal (`applyForm.informationClause`). Submission does not send it (it's the employer's legal basis, not a checkbox).
- `futureConsent` — per-offer "future recruitment" consent text (detail only, often `null`); checkbox maps to `FutureConsentAccepted`.
- `customConsent` — per-company custom clause (detail only, often `null`/URL); maps to `CustomConsentAccepted`.
- `MarketingConsentAccepted` — marketing consent, part of the apply modal.
- `create_account_accepted` — separate checkbox; when ticked the client calls `POST /candidates/silent` `{email, marketing, applicationId, applyUrlRedirectCoreId}` after submitting (409 = already exists, tolerated) — silent account creation with email confirmation (`PATCH /applications/confirm-email`, `PATCH .../candidates/application-history/{id}/confirm` — bundle-verified). A future pipeline must decide its own consent posture; the API itself accepts the boolean flags as strings.

## Anti-bot / effort notes

- **Cloudflare Turnstile on the apply form** (primary): sitekey `0x4AAAAAAE7vbttjqU2uiulM`, surface `apply-form`, from public runtime config embedded in every offer page (live-verified). Server rejects submissions without a token at the identity-verification gate (live-verified 400). A Google **reCAPTCHA v2 fallback** exists (sitekey `6LeTZ-ErAAAAAA_fFNEN3N575ErA7CPrGYyZX50o`) shown when Turnstile errors; an Unleash web-experiment can also inject a pre-solved token server-side (`v.payload?.token` — bundle-verified).
- **Rocket ID identity verification** for logged-in candidates (above) — the board is explicitly hostile to bot applications ("Recruiters will see that there is a human behind your application, not a bot").
- Everything else (listings, details) remains plain-curl friendly, no blocks observed during probing (consistent with the scraping doc) — the wall is specifically on the submit endpoint.
- `session-id`/`ghost-id` cookies are set by the API but not required for reads; unknown whether the submit endpoint ties the Turnstile token to the session/cookie — treat as likely (inferred).

## Automation verdict

**Case B (78.8% of offers):** detection and URL extraction are **fully automatable today** with plain curl (listing-only). Actually applying means per-vendor ATS automation (Traffit/e-Recruiter/Recruitify dominate) — a large, separate effort, out of justjoin.it's scope.

**Case A (21.2%):** the mechanism is fully mapped (endpoint, tenant header, exact multipart payload, PDF/5 MB, consent flags) but **blocked for pure HTTP automation**: every submission needs a fresh Cloudflare Turnstile token (or logged-in verified identity). Two feasible routes, both requiring one-time manual setup outside the current no-account constraint:
1. **Browser-driven (Playwright):** real browser renders the apply modal, Turnstile solves itself (Managed mode typically auto-passes — inferred, untested), then either let the UI submit or replay the multipart POST from page context. Effort: **moderate** — the flow is well understood, ~1–2 days of work for a supervised semi-automatic apply; full autonomy risks account bans.
2. **Account + wallet CV (1-click apply):** one-time manual registration + Rocket ID verification + CV upload; afterwards each application is a single authenticated multipart POST with `CvId`/`CvType` (CAPTCHA likely waived for verified users — inferred). Effort: low per-application, but account creation and identity verification are manual one-time steps, and automated use of a personal account violates the board's anti-bot intent.
3. **Pure curl without an account: blocked** (Turnstile token cannot be produced headlessly).

## Example curl commands

```bash
# 1) Classify offers at listing level (applyMethod/applyUrl are on every element)
curl -s "https://justjoin.it/api/candidate-api/offers?categories=javascript&publishedSinceDays=7&itemsCount=100" \
  -H "User-Agent: Mozilla/5.0" \
  | jq -r '.data[] | [.slug, .applyMethod, (.applyUrl // "-")] | @tsv'

# 2) Case A prerequisite: get offer id (needed for submit URL) + consent texts from the detail API
curl -s "https://justjoin.it/api/candidate-api/offers/{slug}" -H "User-Agent: Mozilla/5.0" \
  | jq '{id, futureConsent, customConsent}'

# 3) Case A submit route probe (SAFE, does not submit anything real):
#    nonexistent offer id → 400 identity-verification gate; without the header → misleading 404
curl -s -X POST \
  "https://justjoin.it/api/candidate-api/justjoinit/applications/00000000-dead-beef-dead-000000000000" \
  -H "User-Agent: Mozilla/5.0" -H "x-skip-tenant: true" \
  -F "Email=recon@example.invalid" -F "Name=probe"
# → {"title":"recruitmentProcess.identityVerificationFailed","detail":"Identity verification failed.",...}

# 4) Auth-gate oracle: candidate routes need Bearer (+ the header) — 401, not 404
curl -s -o /dev/null -w "%{http_code}\n" \
  "https://justjoin.it/api/candidate-api/candidates/me/cv-documents" \
  -H "User-Agent: Mozilla/5.0" -H "x-skip-tenant: true"
# → 401

# 5) Case B: follow an external applyUrl and classify (example: e-Recruiter redirect chain)
curl -sIL --max-time 15 \
  "https://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?WebID={guid}" \
  -H "User-Agent: Mozilla/5.0" -o /dev/null -w "final: %{url_effective} code: %{http_code}\n"
# → final: https://form.erecruiter.pl/form/{guid} code: 200
```
