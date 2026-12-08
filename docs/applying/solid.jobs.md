# solid.jobs — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl, ~17:03–17:12 UTC+1: 1 listing fetch, 81 `jobofferdetails` fetches, 116 `jobofferapplydetails` fetches, 2 offer pages + 2 apply pages SSR, ~70 JS chunk fetches, 17 external-URL follow-ups; plain curl with a Chrome UA, no auth, no account). API mechanics cross-reference: [docs/scraping/solid.jobs.md](../scraping/solid.jobs.md) (vendor-Accept gating, listing/detail schema, no anti-bot on GETs). **No application was submitted and no account was created** — Case A is documented from the SSR'd apply form, the API surface and the client JS bundle (`main-OVCTP4LD.js` + lazy chunks, all fetched live).

There are exactly two apply modes. **Case A** (board-hosted form, `POST /api/apply-for-job`) and **Case B** (redirect to an employer/ATS form, field `externalPortalApplyLink`). The historical email-to-employer flow is **gone from the UI** (see *Consents & legal requirements*).

## How applying is initiated (offer-level apply data)

- **Listing level (`GET /api/offers?division=it`, vendor Accept `jobofferlist`)**: **no apply-related field exists at all**. Live-verified union of keys over today's 1,263 IT items is the same 29-key set as documented in docs/scraping/solid.jobs.md — nothing like `applyUrl`/`applyMethod`/`directApply`. `billingProfileKey` does **not** discriminate (live-verified: the same billing profile appears on both board-apply and external-apply offers, e.g. key `3b8d2e87…` on one EXT + two board offers).
- **Detail level (`GET /api/offers/{id}/{jobOfferUrl}`, vendor Accept `jobofferdetails`)**: two relevant keys —
  - `externalPortalApplyLink` — **optional key; presence ⇒ Case B** (live-verified: present on 50/181 sampled offers, every value an absolute https URL, all carrying `?utm_source=SOLID.Jobs&utm_medium=referral`).
  - `isImportedFromThirdPartyPortal` — always present (bool). Live-verified on the 81-offer detail sample: `true` ⇒ external link (16/16), but external ⇏ imported (1 exception: id 40553 DCG, `isImportedFromThirdPartyPortal: false` with an external link to `dcg.pl` — an employer using their own site, not an import).
  - Bonus: `jsonLd` (JSON string in the same response) carries `"directApply": true|false` — live-verified 81/81: `directApply == false ⇔ externalPortalApplyLink present`. Second, equivalent detector.
- **UI entry points (live-verified SSR HTML)**:
  - Case A offer page: apply is a `<button type="button" class="sj-offer-v2-btn-apply">Aplikuj teraz</button>` — **no href**; the SPA navigates client-side to the apply page.
  - Case B offer page: the apply button is a **direct external `<a href>`** to the ATS URL (verified id 34734: 4 × `href="https://cyclad.recruitify.ai/job/…?utm_source=SOLID.Jobs…"` in the raw HTML) — the board never shows its own form.
  - Apply page canonical: `https://solid.jobs/apply/{id}/{jobOfferUrl}` (bundle route `apply/:offerId/:jobOfferUrl`; 200, SSR'd, ~207 KB, **accessible anonymously**; slug not validated — `jobOfferKey` works as the second segment too). Short/telemetry variants `https://solid.jobs/a/{jobOfferShortUrl}` and `/a/{id}/{slug}` → **301** → the canonical apply page (live-verified).

## Case A — board-hosted CV submission

### Entry point
"Aplikuj teraz" (offer page) → `/apply/{id}/{slug}` → **fully SSR'd Angular form** (no login wall; the apply route has **no auth guard** in the bundle's route config). Form renders with a plain GET — verified with curl, no cookies.

### Apply-form configuration API (per offer)
```
GET https://solid.jobs/api/offers/{id}/apply-details/{jobOfferUrl}
Accept: application/vnd.solidjobs.jobofferapplydetails+json, application/json, text/plain, */*
```
- Live-verified 200 on 116 offers (also embedded in the apply page's `ng-state` TransferState, so one HTML fetch yields it too). Wrong media type (`applydetails`, `apply`, `jobofferapply`) → the familiar 404 "Endpoint not found" — **the vendor-Accept gating applies to this endpoint as well** (live-verified).
- Response = offer snapshot + **apply config**: `isCvRequired` (bool), `fieldsConfiguration` (per-offer extra field requirements, e.g. `{"phoneNumber":["required"]}` on Scalo id 34178; `{}` otherwise), `hasQuestionnaire` (false on all 181 sampled), `recruitmentSteps`, `informationClause`, `futureRecruitmentConsent`, `customConsent`, `administrator`, `recruitmentEmail`, `externalPrivacyUrl`, `numberOfDataProcessingDays` (90 observed), `numberOfFutureRecruitmentDataProcessingDays` (365 observed).

### Submit endpoint (Case A core)
From the live-fetched bundle (`applyForJobApi()` + `postFormWithRecaptcha` in `chunk-CUV9l9x4.js` / `main-OVCTP4LD.js`):

```
POST https://solid.jobs/api/apply-for-job
Content-Type: multipart/form-data   (Angular FormData — no explicit Content-Type header set by the client)
Accept: application/vnd.solidjobs.jobapplicationapply+json, …   (inferred — media-type name confirmed in client, POST not performed)
X-ReCaptcha-Token: <reCAPTCHA v3 token, action "jobapplicationapply", site key 6LcjW8MnAAAAACELrFF3soTRpStp0sN3oupfG8Xe>
X-XSRF-TOKEN: <value of the XSRF-TOKEN cookie>
```

**Multipart payload** (field names from the `toFormData()` serializer in `chunk-9tvALBNk.js` — live-fetched, exact):

| part | always? | notes |
|---|---|---|
| `jobOfferKey` | yes | UUID from apply-details response |
| `name` | if set | max 128 (SSR input attr) |
| `email` | if set | max 72 |
| `phone` | if set | max 17; required iff `fieldsConfiguration.phoneNumber` says so |
| `expectedSalary` | if set | max 32; required in UI (SSR `required` attr on id 40557) |
| `expectedEmploymentType` | if set | e.g. `B2B` / `Umowa o pracę` |
| `expectedSalaryCurrency` | yes (default `PLN`) | |
| `expectedSalaryPeriod` | yes (default `Month`) | |
| `expectedSalaryType` | yes (default `Net`) | |
| `startingFrom` | if set | availability; UI options: `od zaraz`, `od początku miesiąca`, `1/2/3 miesiące wypowiedzenia` |
| `linkedIn` | if set | max 512; **substitutes for a CV** (see below) |
| `portfolio` | if set | max 512 |
| `note` | if set | free-text message (cover-letter slot) |
| `cvFile` | if file chosen | **the actual file part** (filename preserved) — PDF only, ≤ 5 MB |
| `futureRecruitmentConsentAccepted` | yes | literal `"true"` / `"false"` |

The two mandatory checkbox consents (below) are validated client-side only; only the future-recruitment flag is a distinct payload part (the two required acceptances appear to be implied by submission — inferred: no corresponding parts in `toFormData()`).

**Verification limit (hard rule respected):** GET and OPTIONS on `/api/apply-for-job` both return 404 "Endpoint not found" (live-verified) — consistent with vendor-Accept gating; the POST itself was **not** exercised, so response shape/success semantics are unverified.

### Auth requirements
- **No candidate account needed to apply** — live-verified: the apply page + form render anonymously; the apply route has no `canActivate` guard; the bundle's success flow offers *optional* account creation afterwards (`POST /api/sign-up/from-job-application`, success-page component `sj-offer-apply-success-candidate-signup`). Live-verified on the SSR page.
- **Session/CSRF:** any HTML GET sets two cookies (live-verified on offer + apply pages): `XSRF-TOKEN` (readable, value is an ASP.NET Core antiforgery token `CfDJ8…`) and `.AspNetCore.Antiforgery.*` (httponly). The SPA is configured to echo `XSRF-TOKEN` back as `X-XSRF-TOKEN` (bundle: `kt$6({cookieName:'XSRF-TOKEN',headerName:'X-XSRF-TOKEN'})`). Whether the API enforces it on POST is **inferred** (standard ASP.NET Core), not verified.
- Candidate accounts live behind `auth.solid.jobs` (Cloudflare-fronted identity service; CSP `frame-ancestors 'self' https://auth.solid.jobs`); login route `/login/candidate`, `POST /api/sign-in`. Not probed further (no account creation per hard rule).

### CV upload mechanics
- **Single-request upload:** the PDF rides as the `cvFile` file part **inside the same multipart POST** as the application — there is **no separate upload endpoint** in the anonymous flow (bundle-verified).
- **Format/size:** `accept="application/pdf"` on the SSR input; file-input component: `acceptedFiles = application/pdf`, `maxAcceptedFileSize = 5242880` (5 MB); label "Dołącz CV (PDF, max. 5 MB)" (bundle, live-fetched).
- **CV requirement logic** (bundle `noCvValidator`/`cvRequiredValidator`): CV is waived if `linkedIn` OR `cvFile` OR `candidateCvFileKey` is present; `isCvRequired: true` forces the CV (LinkedIn alone then insufficient? — validator says `cvFile` or `candidateCvFileKey` only). Live-verified rate: **10/67 board offers (15%)** in the systematic sweep have `isCvRequired: true`.
- **Stored-profile flow (logged-in):** `GET /api/candidates/profile/application-defaults/{jobOfferKey}` returns profile defaults **and stored CVs** (`cvFiles`); the form is auto-prefilled (`patchPristineControlsWithCandidateDefaults`) and can submit a **stored-CV reference** (`candidateCvFileKey`) instead of a fresh upload — this is the "1-click apply": still one POST per offer, but no re-typing/re-uploading. `pastApplicationDate` in the defaults hints at duplicate-application detection. Profile-side extras: `GET /api/candidates/profile/applied-offer-ids` (client marks applied offers), CV PII extraction `POST /api/keyword-recognizer/cv/get-pii-from-pdf`.
- **After submit:** router → `/apply-succeeded/{offerId}/{jobOfferUrl}` (guarded route), telemetry `Action=Applied`; response carries a job application key used by optional follow-ups (self-assessment / questionnaire routes `finish-self-assesment/{jobApplicationKey}/{secretKey}`, `POST /api/questionnaires/applications`). `hasQuestionnaire` was **false on all 181 sampled offers** — the questionnaire add-on exists in code but was never observed live.

### Verified vs inferred summary
- **Live-verified:** entry point & URL grammar; anonymous form fields & maxlengths; PDF-only/5 MB CV input; apply-details endpoint + media type + payload; multipart part names & defaults; reCAPTCHA v3 site key, action name, header name, `isRecaptchaError` error branch; CSRF cookie pair + client echo config; 404-on-wrong-Accept for the POST endpoint; frequency + destinations (below).
- **Inferred (no POST performed):** server enforcement of `X-ReCaptcha-Token` and `X-XSRF-TOKEN` on `POST /api/apply-for-job`; server-side required-field validation; response shape; whether `Accept: application/vnd.solidjobs.jobapplicationapply+json` is required on the POST.

## Case B — external redirects

### Detection
Field `externalPortalApplyLink` in the detail response (or equivalently `jsonLd.directApply == false`, or `isImportedFromThirdPartyPortal == true` with the one noted exception). All observed values are absolute URLs with `utm_source=SOLID.Jobs&utm_medium=referral` appended.

### UX flow (live-verified SSR on id 34734)
- Offer page: apply button = direct external link (see above) — no board form.
- If the user lands on `/apply/{id}/{slug}` anyway, the page is a **redirect interstitial**: "Przekierowujemy do formularza aplikacyjnego pracodawcy… Kliknij tutaj, jeśli przekierowanie nie nastąpi automatycznie". Client sequence (bundle `redirectToExternalPortal`): fire-and-forget `POST /api/statistics/external-application-form-visited` `{jobOfferKey, jobOfferId, externalPortalApplyUrl, jobOfferUrl}` → 2 s → `window.location.replace(externalUrl)`. A later "did you apply?" dialog posts `POST /api/statistics/external-apply-confirmation` `{jobOfferKey, jobOfferUrl, hasApplied}`.
- **The external URL is in our data before any browser step** — for scraping/apply purposes Case B needs no live interaction with solid.jobs at all.

### Destination classification (50 external links observed across 181 sampled offers, 48 distinct URLs)

| Vendor / type | count | observed hosts (examples) | live-check |
|---|---|---|---|
| Recruitify | 12 | `cyclad.recruitify.ai` (9), `itelence.recruitify.ai` (2), `tenarai.recruitify.ai` | 200 |
| Traffit | 12 | `antalpl.`, `jit.`, `soflab.`, `cloudfide.`, `axence.`, `pekaoconext.`, `primaris.`, `smartlunchsmart.` `.traffit.com` | 200 |
| e-Recruiter (PL) | 9 | `system.erecruiter.pl/…RecruitmentForm.aspx?WebID={uuid}`, `form.erecruiter.pl/form/{uuid}` | 200; `system.` subdomain **302→** `form.erecruiter.pl/form/{same WebID}` (verified 2/2) |
| Recruitee | 2 | `codetwo.recruitee.com`, `flyingbisons.recruitee.com` | 200; CodeTwo link normalizes `/o/{slug}/c/new` → canonical `/o/{slug}` |
| Workday | 1 | `remitly.wd5.myworkdayjobs.com` | not followed |
| Avature | 1 | `workmyway.avature.net` (HSBC) | 200 |
| Oracle Recruiting Cloud | 1 | `hdhy.fa.em3.oraclecloud.com` (Aperam) | 200 |
| Sage HR | 1 | `talent.sage.hr` | **403 to curl** — own bot protection |
| HRappka (PL) | 1 | `aplikuj.hrappka.pl` | not followed |
| Company own sites | 10 | `sollers.com` (2), `itds.pl` (2), `dcg.pl` (2), `hub.connectis.pl`, `www.reply.com`, `apply-alohacamp.onrender.com`, `b2bnetwork.pl` | 200 where followed |

No Greenhouse / Lever / Workable / SmartRecruiters observed on this board — the external mix is **Polish-ATS-heavy** (Traffit, e-Recruiter, Recruitify, HRappka ≈ 68%) + big-cloud outliers.

**Pitfall — malformed external URL:** offer id 37752 carries `https://justjoin.it@b2bnetwork.pl?utm_source=…` — an employer-side bug stuffing `justjoin.it@` as URL userinfo. The real host is `b2bnetwork.pl`. Parse `externalPortalApplyLink` with a real URL parser (never `startswith`/string-split), and don't let the `@` fool host extraction.

### Case A vs B frequency (181 offers sampled)
- **Overall: 50/181 = 27.6% Case B, 72.4% Case A** (IT division).
- Stratification matters: top-of-list offers (renewal-heavy native bulk posters: ITFS, Scalo, TeamQuest, apreel, 1dea, DCG) are only **2/40 = 5%** external; the two systematic subsamples give **15/41 = 36.6%** and **33/100 = 33%**. The listing is last-activity sorted (docs/scraping/solid.jobs.md), so head-position sampling undercounts Case B — use a position-stratified or full-detail sample when estimating.

## Case A vs B detection at listing level
**Not possible.** The listing item carries no apply field whatsoever (live-verified key union, 1,263 items) and `billingProfileKey` does not discriminate. Classification therefore costs **the same detail fetch the pipeline already makes for descriptions** (`GET /api/offers/{id}/{jobOfferUrl}`): check `externalPortalApplyLink` presence (primary), `isImportedFromThirdPartyPortal` (secondary), or `jsonLd.directApply == false` (equivalent). If only the offer page HTML is fetched, Case B is visible as the direct external `href` on the apply button and Case A as `class="sj-offer-v2-btn-apply"` `<button type="button">` (SSR-verified on both).

## Consents & legal requirements
From the SSR'd apply form (id 40557) and the apply-details payload — three checkboxes:
1. **[required]** Acceptance of solid.jobs terms + privacy policy (Solid Company sp. z o.o., Poznań, ul. Niedziałkowskiego 10/18) — processing of application data by the board + recruitment notifications.
2. **[required]** Employer-specific `informationClause` (per-offer text: "Zgadzam się na przetwarzanie przez {employer} … w celu przeprowadzenia rekrutacji…", with `administrator` string incl. NIP); duration = `numberOfDataProcessingDays` (90 days observed). Employer consent text is machine-readable from apply-details — automatable.
3. **[optional]** `futureRecruitmentConsent` ("…także dla celów przyszłych rekrutacji…"), duration = `numberOfFutureRecruitmentDataProcessingDays` (365 days observed) → payload flag `futureRecruitmentConsentAccepted`.
- `customConsent` field exists (empty on all samples) — employers can add a custom clause.
- `externalPrivacyUrl` / `hasExternalPrivacyUrl` — some employers link their own privacy policy instead of the standard clause.
- **Email flow is dead:** `recruitmentEmail` remains a per-offer data field (real recruiter addresses on board offers, e.g. `office@teamquest.pl`; the dummy `external@solid.jobs` on imported ones), but the only `mailto:` links in offer/apply pages are footer support addresses (`ogloszenia@`, `pomoc@`, `rodo@solid.jobs`) — no apply-by-email mechanism in UI or API.

## Anti-bot / effort notes
- **reCAPTCHA v3** on the submit (site key `6LcjW8MnAAAAACELrFF3soTRpStp0sN3oupfG8Xe`, action `jobapplicationapply`, header `X-ReCaptcha-Token`, lazy-loaded via `chunk-5ds7-uoe.js`); server signals rejection with `isRecaptchaError` (bundle). There is also a general `POST /api/captcha-verify` used by signup/question flows.
- **ASP.NET Core antiforgery** cookie pair set on every HTML GET (see *Auth requirements*); enforcement on the apply POST inferred.
- All **GET** surfaces are plain-curl friendly (no Cloudflare on `solid.jobs`; ~200 requests in this probe, no blocks, no rate-limit headers) — consistent with docs/scraping/solid.jobs.md. The 404-on-wrong-Accept gotcha now has two more members: `jobofferapplydetails` (verified) and presumably the POST's `jobapplicationapply` (inferred).
- External destinations have **their own** bot protections (Sage HR 403'd curl); a Case B automator inherits per-vendor anti-bot, not solid.jobs's.
- `startingFrom`/`expectedEmploymentType` etc. are free strings from fixed UI lists — validation is server-side and unverified.

## Automation verdict
- **Case A detection & data prep: fully automatable today.** Everything the form needs (consent texts, per-offer CV/phone requirements, jobOfferKey) is in one `apply-details` GET with the vendor Accept header. Effort: trivial.
- **Case A submission: blocked at the HTTP layer** — a synthetic `POST /api/apply-for-job` would need a valid **reCAPTCHA v3 token** (real browser execution against the site key; automated solving is fragile and against Google ToS) plus, likely, the antiforgery header pair. With a real browser session (Playwright over the SSR'd `/apply/{id}/{slug}` page) submission is scriptable — but that is browser automation, not API automation. Verdict: **not feasible headless; medium effort (~days) with a browser harness; consent/RODO responsibility stays with the operator**. No account is needed, and a stored-profile login only removes re-typing — the captcha cost is per-submit regardless.
- **Case B: detection fully automatable** (one field in the detail response we already fetch); **submission is out of scope for a unified flow** — destinations are ≥9 heterogeneous ATSs (mostly Polish: Traffit/e-Recruiter/Recruitify), each needing its own automation. Best integration today: extract + store `externalPortalApplyLink` (parse with a real URL parser — see the `b2bnetwork.pl` userinfo pitfall) and treat Case B as "hand off to human".
- **Recommended pipeline change:** in the detail fetch we already perform, classify on `externalPortalApplyLink != null` (fallback `jsonLd.directApply == false`) and persist the link; store `isCvRequired`/`fieldsConfiguration`/consent texts if apply support is planned. No extra HTTP cost over the current scrape.

## Example curl commands

```bash
# 1) Board-wide context (no apply field at listing level — classification needs detail):
curl -H 'Accept: application/vnd.solidjobs.jobofferlist+json, application/json, text/plain, */*' \
     "https://solid.jobs/api/offers?division=it" > offers-it.json

# 2) Classify one offer (detail fetch the pipeline already does):
curl -H 'Accept: application/vnd.solidjobs.jobofferdetails+json, application/json, text/plain, */*' \
     "https://solid.jobs/api/offers/40557/itfs-devops-engineer" \
| jq '{external: (.jobOfferDetails.externalPortalApplyLink != null),
       imported: .jobOfferDetails.isImportedFromThirdPartyPortal,
       directApply: (.jobOfferDetails.jsonLd | fromjson | .directApply)}'

# 3) Apply-form config for a Case A offer (consents, CV requirement, field overrides):
curl -H 'Accept: application/vnd.solidjobs.jobofferapplydetails+json, application/json, text/plain, */*' \
     "https://solid.jobs/api/offers/40557/apply-details/itfs-devops-engineer" \
| jq '{jobOfferKey, isCvRequired, fieldsConfiguration, hasQuestionnaire, informationClause, futureRecruitmentConsent, administrator, recruitmentEmail, numberOfDataProcessingDays}'

# 4) CSRF material (cookie set by any HTML GET; XSRF-TOKEN value → X-XSRF-TOKEN header):
curl -sS -D - -o /dev/null "https://solid.jobs/apply/40557/itfs-devops-engineer" | grep -i 'set-cookie'

# 5) Endpoint-gating sanity check (safe; does NOT submit anything — GET/OPTIONS 404 without vendor Accept):
curl -X OPTIONS -D - -o /dev/null "https://solid.jobs/api/apply-for-job"

# 6) Case B: extract the external destination (then hand off — do not automate the ATS):
curl -H 'Accept: application/vnd.solidjobs.jobofferdetails+json, application/json, text/plain, */*' \
     "https://solid.jobs/api/offers/34734/cyclad-sap-pm-eam-consultant-with-german" \
| jq -r '.jobOfferDetails.externalPortalApplyLink'
```

**Do not** POST `/api/apply-for-job` with real data outside a deliberate, human-initiated apply (reCAPTCHA + RODO consent semantics); nothing on this board rate-limits, but there is no way to dry-run a submission — the endpoint 404s without the correct vendor Accept, and with it a valid payload is a real application.
