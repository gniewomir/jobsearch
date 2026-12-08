# bulldogjob.pl — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl + a headless-verified browser session; ~230 GraphQL requests, 3 SSR page fetches, ~15 JS chunks fetched and de-minified, 14 external apply URLs followed, plus a one-off browser inspection of `/application` and `/auth/register`). API/listing mechanics cross-reference: [docs/scraping/bulldogjob.pl.md](../scraping/bulldogjob.pl.md) — same Next.js SSR + public GraphQL surface, same Cloudflare quirks. **No application was submitted, no account was created, no apply mutation was fired against a real offer.** The two apply mutations were probed only to the schema/validation layer, plus one safe execution against a *nonexistent* job id to test for an auth wall (see Case A).

Board snapshot at probe time: **671 live offers** (GraphQL `filters:{}` → 671, all pages pulled). Two apply modes exist:

- **Case A — board-hosted apply**: `internalApplication: true` — apply happens on a bulldogjob.pl page via GraphQL mutations (`applyCv` with inline CV upload, or `applyWithProfile`).
- **Case B — external redirect**: `internalApplication: false` + `applyUrl` pointing at an ATS/employer system; the board's own role is click-out + tracking.

Frequency (whole board, live-verified cross-tab): **Case A = 106/671 (15.8%), Case B = 565/671 (84.2%)**. The split is perfectly clean: `internalApplication: true ⇔ applyUrl: null` on all 671 offers (106/106 and 565/565) — no mixed cases observed.

## How applying is initiated (offer-level apply data)

Apply-related fields on the `Job` type (selectable on the **GraphQL `searchJobs` listing at zero extra cost** — add them to the node selection; not present in the SSR listing summary objects, which only carry `redirectTo`):

| field | observed values (671 offers, 2026-12-08) | meaning |
|---|---|---|
| `internalApplication` | `true` on 106, `false` on 565 | **THE Case A/B discriminator**: true ⇒ board-hosted form |
| `applyUrl` | `null` on the 106 internal; absolute https URL on 565 external | external destination (Case B), available **at listing level via GraphQL only** |
| `applyViaProfile` | true on all 565 external + 6 internal; false on the 100 Luxoft internal | profile-apply (1-click with stored profile) allowed |
| `applyViaLink` | `true` on 671/671 | constant — **uninformative** (ignore it) |
| `redirectTo` | `null` on 671/671 | legacy/unused (SSR listing still carries it; treat non-null as an anomaly flag if ever seen) |
| `applied` | `null` for anonymous session | per-user "already applied" marker (used by UI to swap the button; dup-apply detection lives server-side) |

**Pitfall — surfaces disagree on which fields they expose.** The SSR offer page's `__NEXT_DATA__` job object has `internalApplication`, `applyViaProfile`, `applied`, `consents`, `redirectTo` but **never `applyUrl`** (live-verified on one internal + one external offer: no `applyUrl` key even when one exists). The external URL is obtainable only from GraphQL (`searchJobs` nodes or `job(id:)` query) or the `applyExternal` mutation. The SSR *listing* summary objects have none of these (only `redirectTo`). Consequence: **classification needs either the GraphQL listing (free, batch) or a detail fetch; SSR-listing-only pipelines cannot classify.**

## Case A — board-hosted CV submission

### Entry point (UI flow, live-verified in browser + client JS)

Offer page `Apply` is a JS `<button>` (no href). Client logic (de-minified `pages/companies/jobs/[slug]` chunk, live-fetched):

```
applied                 → button becomes "already applied" (no action)
internalApplication || !session → router.push("/companies/jobs/<id>/application")
external && session     → applyExternal mutation → window.location = returned applyUrl (new tab)
```

- `/companies/jobs/<id>/application` — a dedicated, **fully SSR'd** apply page (~86 KB, plain curl 200; same job payload as the offer page). **Anonymous visitors get a login wall**: Sign in / "I don't have an account" tabs only — live-verified in a real browser on both an internal (Luxoft DXC) and an external (UFORCE) offer. No "apply without account" path exists in the current UI (the i18n key `continue_without_login` "Kontynuuj bez konta" ships in the locale bundle but is referenced by **no** live chunk — legacy).
- Account creation (the wall's other tab, live-verified in browser): full name, email, password, confirm password, 2 consent checkboxes (terms+privacy required, marketing optional); social OAuth offered via Google / LinkedIn / Facebook / GitHub (`/auth/by-*` routes). Routes `/auth/*` are **Cloudflare-challenged to plain curl** (403, `cf-mitigated: challenge`) — browser needed for any account flow.
- After login (inferred from de-minified JS — not traversed, no account created): the `/application` page renders **two form components**, chosen by the offer/user:
  - **"Aplikuj z CV" (apply by CV)** — always the fallback; the only option when `applyViaProfile: false` (all 100 Luxoft offers).
  - **"Aplikuj profilem" (apply with profile)** — when `applyViaProfile: true`; prefills from the stored candidate profile (`me`: name, email, phone, linkedin, `cvFileName`, tech1/tech2, role, seniority, salary expectations) — this is the 1-click apply.

### API endpoints (schema live-verified via GraphQL error oracles; no real apply fired)

All three are mutations on the same public endpoint as the scraper uses:

```
POST https://bulldogjob.pl/graphql
Content-Type: application/json           (or multipart/form-data when a file is attached — see CV upload)
```

**1) `applyCv(input: ApplyCvInput!): ApplyCvPayload`** — the guest-with-CV apply:

```graphql
mutation applyCv($input: ApplyCvInput!) {
  applyCv(input: $input) { clientMutationId errors poposal { id } }
}
```

- `ApplyCvInput` (required keys live-verified, optional keys verified accepted): `jobId: ID!`, `candidateAttributes: ProposalCandidateAttributes!`, plus optional `consents: [ConsentInfo!]` (`ConsentInfo = {consentId: ID!, value: Boolean!}`) and `referer: String` (client sends a `PT()` utm/referer helper value).
- `ProposalCandidateAttributes`: **`name: String!`, `email: String!`** (required), `phone: String`, `message: String` (cover-letter slot), `linkedin: String`, **`cv: Upload`** (optional — client sets it only when a file was picked; profile users see a stored `cvFileName` instead).
- `ApplyCvPayload`: `clientMutationId`, `errors: JSON`, `poposal { id }` — **the field is genuinely typo'd `poposal`** in the schema (live-verified; "Did you mean `poposal`" when you ask for `proposal`). Success is judged client-side as `Object.keys(errors).length === 0`.

**2) `applyWithProfile(input: ApplyWithProfileInput!): ApplyWithProfilePayload`** — the 1-click profile apply (requires session + profile):

- `ApplyWithProfileInput`: `jobId: ID!`, `proposalAttributes: ProposalAttributes!`, `consents`, `referer`.
- `ProposalAttributes` (live-verified): required `name: String!`, `email: String!`, `phone: String!`, `role: [RoleEnum!]!`, `seniority: SeniorityEnum!` (enum literals are **lowercase** — `junior`/`medium`/`senior`/`lead`/`intern`; `JUNIOR` is rejected); optional `linkedin`, `employmentType: [EmploymentTypeEnum!]` (a **list**), `expectedSalary`, `minSalary`, `location: [String!]`, `otherTech: [String!]`, `relocation: Boolean`, `remote: Boolean`, `tech1: String`, `tech1Experience: String`, `tech2: String`, `tech2Experience: String`.
- Payload mirrors applyCv but with the correctly-spelled `proposal { id }`.

**3) `applyExternal(input: ApplyExternalInput!): ApplyExternalPayload`** — Case B click-out: input `{jobId: ID!, referer: String}`, returns `{applyUrl}`. Executed by the client for logged-in users on external offers (then `location.href`); the UI then routes to the thank-you page `/companies/jobs/thank-you/e/<id>/…`. With a bogus job id it returns a clean GraphQL `NOT_FOUND` (live-verified). **Not fired against real offers in this probe** (it logs a click-through server-side; see Automation verdict).

**Auth wall, precisely located:** UI-level, not schema-level. Both apply mutations are reachable and execute **without any session or CSRF token** — live-verified by sending `applyCv` with a syntactically valid payload and a nonexistent `jobId` (`"zzz-nonexistent-1"`): the server ran the mutation and failed at job lookup, answering with a Rails-style **HTTP 404 HTML page** ("Bulldogjob - not found"), not an auth error. `applyExternal` similarly returned `NOT_FOUND`, not `unauthorized`. What is **unverified**: whether a real-job `applyCv` *succeeds* without a session (would require an actual submission — forbidden by the probe rules) and whether `applyWithProfile` requires the session (it semantically must, since it reads the profile). Treat "backend may accept anonymous applyCv" as an open question; the product clearly intends a login wall.

### CV upload mechanics

- **Single-request upload inside the GraphQL mutation** — `cv` is a graphql-ruby **`Upload` scalar** (live-verified: `cv: {}` → `"{} is not a valid upload"`). The client is Apollo with the standard upload link (bundle-verified: FormData with `operations` + `map` + file parts), so a CV-carrying apply is:

```
POST /graphql  (Content-Type: multipart/form-data)
operations = {"query": "mutation applyCv($input: ApplyCvInput!) { … }",
              "variables": {"input": {"jobId": "<id>", "candidateAttributes": {"name": …, "email": …, "phone": …, "cv": null}, "consents": […]}}}
map        = {"0": ["variables.input.candidateAttributes.cv"]}
0          = <CV file part>
```

- **No separate upload endpoint** exists in the anonymous flow (no `uploadCv`/`uploadFile` mutations — live-verified against the Mutation type). There is **no documented format/size limit at the schema level**; the client-side file input's constraints live in the form component (format/size limits not extracted — inferred to exist; do not assume unlimited).
- No CV parsing into a stored profile in this flow — the file rides along per-application. The *stored profile* CV (`cvFileName` on `me`) is a separate, account-scoped concept (upload path unprobed — behind login).

### Verified vs inferred summary

- **Live-verified:** mutation names, input/payload shapes and types (incl. the `poposal` typo, `Upload` scalar, `ConsentInfo`, lowercase enums); the `/application` route + its anonymous login wall; apply-button routing logic; multipart upload link in the client bundle; `applyCv`/`applyExternal` executing without auth up to job lookup (404/NOT_FOUND probes); consents data; board-wide Case A/B split; external destinations (below); Turnstile on registration + `/api/validate` 403-on-bad-token.
- **Inferred:** post-login form composition (from de-minified JS, not traversed); whether backend enforces session on a real `applyCv`; server-side CV format/size validation; whether `applyExternal`'s returned URL differs from the stored `applyUrl` (they carry identical utm tagging in data, so likely identical or trivially augmented).

## Case B — external redirects

### Detection

`internalApplication == false` (and equivalently `applyUrl != null`) — **available at listing level on the GraphQL `searchJobs` nodes the pipeline already fetches**. Zero extra requests. The SSR detail page confirms the case (`internalApplication`) but never carries the URL; the GraphQL `job(id:)` query carries both.

### UX flow (bundle-verified, partially live-verified)

Logged-in user clicks Apply on an external offer → `applyExternal` mutation → new tab to the returned `applyUrl` → thank-you page `/thank-you/e/…` with "we hope you managed to apply". Anonymous users hit the same login wall on `/application` first; the wall's far side shows an interstitial (`external_application_interstitial`: "Aplikowanie odbywa się na stronie pracodawcy…" — applying happens on the employer's site, click to continue) before the same click-out. **The external URL is in our data before any browser step** — Case B needs no live interaction with bulldogjob.pl beyond data we already scrape.

### Destination classification (565 external offers, host histogram + 14 URLs followed live)

| Vendor / type | offers (host count) | observed hosts (examples) | live-check |
|---|---|---|---|
| Greenhouse | 111 | `job-boards.greenhouse.io` (93), `job-boards.eu.greenhouse.io` (15), `boards.greenhouse.io` (3); plus **Greenhouse embedded on company domains**: `jobs.elastic.co` (11, `gh_jid`), `www.asana.com` (8, `gh_jid`), `moduscreate.com` (`gh_jid`) | 200; `asana.com` 301→ apex, still `gh_jid` |
| Ashby | 72 | `jobs.ashbyhq.com` | 200, direct `/application` |
| Lever | 62 | `jobs.lever.co` (56), `jobs.eu.lever.co` (6) — deep-linked straight to `/apply` | 200 |
| Company careers sites | ~90 | `www.accenture.com` (51 — Workday-backed, verified marker), `www.reply.com` (36), `jobs.elastic.co`, `www.asana.com`, `moduscreate.com`, `transperfect.com` | 200; one `reply.com` sample **404** (stale offer — see pitfalls) |
| Workable | 43 | `apply.workable.com/j/<ID>/apply` | 200; one redirect adds the company slug (`/betby/j/<ID>/apply/`) |
| TeamQuest (PL agency) | 43 | `teamquest.pl/<city>/<id>-praca-<slug>?startApply=1` — the agency's **own** apply system | 200 |
| Workday | ~50 | `cisco.wd5.`, `aviva.wd1.`, `pg.wd5.`, `roche.wd3.`, `pwc.wd3.`, `visa.wd5.`, `accenture.wd103.` … `.myworkdayjobs.com` | 200 |
| Traffit (PL ATS) | 15 | `samsungrd.traffit.com` | 200 |
| Recruitee | 14 | `*.recruitee.com` (11bitstudios, espeo, flyingbisons, codetwo, advancedprotectionsystems…); `transperfect.com/o/…/c/new` **302→** `transperfect.recruitee.com` (Recruitee behind a company domain) | 200 |
| e-Recruiter (PL) | 3 | `system.erecruiter.pl/…RecruitmentForm.aspx?WebID={uuid}` | 200; **302→** `form.erecruiter.pl/form/{same uuid}` |
| Tally (generic form tool) | 1 | `tally.so/r/<id>` — a **Google-Form-grade fallback**, not an ATS | 200 |

- **UTM tagging is the norm**: `utm_medium=cpc&utm_source=bulldogjob&utm_campaign=bulldogjob&utm_content=bulldogjob_external_apply` on Ashby/Lever/Workable/Workday/Recruitee-style URLs; `gh_src=bulldogjob_com` on Greenhouse; `utm_source=bulldogjob_pl&utm_medium=feedjson` on teamquest.pl. Some carry none (accenture.com, reply.com, erecruiter) — employers pasted their own links. Useful for provenance but don't rely on it for vendor classification; classify by host/path markers (`gh_jid`, `/c/new`, `wd*.myworkdayjobs.com`, `FormTemplates/RecruitmentForm.aspx`).
- **Pitfall — stale external URLs**: sampled `reply.com` apply link 404s (offer from 2026-10 still live on the board). External links rot independently of bulldogjob listing state; handle follow-up failures gracefully.
- **Pitfall — same-vendor, different domains**: Greenhouse appears on 4+ host shapes (job-boards.greenhouse.io, boards.greenhouse.io, .eu variant, embedded `gh_jid` on company domains); Recruitee can hide behind employer domains (transperfect.com → transperfect.recruitee.com). Host-based classification needs the embedded-vendor exceptions tabled above.
- No SmartRecruiters observed; Polish-ATS share is modest (Traffit 15, e-Recruiter 3) — this board's external mix is **international-ATS-heavy** (Greenhouse+Lever+Ashby+Workable ≈ 290/565 ≈ 51%), unlike e.g. solid.jobs's Polish-ATS skew.

## Case A vs B detection at listing level

**Yes — via GraphQL, for free.** The recommended listing source from docs/scraping/bulldogjob.pl.md is the `searchJobs` query; adding `internalApplication applyUrl applyViaProfile` to the node selection classifies all 50 offers per request with **zero additional fetches**:

```graphql
nodes { id position locale internalApplication applyUrl applyViaProfile }
```

- Primary classifier: `internalApplication` (bool). Secondary/equivalent: `applyUrl == null`.
- Do **not** attempt classification from SSR listing pages (no apply fields) and don't expect `applyUrl` from SSR offer pages (absent there too). SSR-detail fallback can detect the case via `internalApplication` but cannot recover the external URL — GraphQL is the only passive source for it.
- `applyViaLink` is constant `true` — ignore. `redirectTo` is constant `null` — ignore unless it ever fires.

## Consents & legal requirements

- **Per-offer job consents** (`job.consents`: `[{id, required, text}]`) drive the apply form's checkboxes, and the accepted set is sent in the mutation (`consents: [{consentId, value}]` — bundle-verified build of the payload from `job.consents`).
  - Luxoft DXC (100/106 of Case A): one consent, `id "11"`, `required: true`, text granting Luxoft Holding Inc. + affiliates processing for recruitment (live-verified on 8/8 sampled Luxoft offers, identical id/text).
  - The 6 non-Luxoft Case A offers (KnychTech ×2, InteliP ×2, FUTURESIGHT, O&S Computer Soft): `consents: []` (live-verified) → the form renders **static GDPR boilerplate** instead: `company.managed ? "administatorem jest Bulldogjob, dane zostaną przekazane {{company}}"` : "administratorem jest {{company}}", plus the fixed art. 22¹ KP clause (`apply_more`). All sampled Case A companies have `managed: false` (company is the data controller).
- Registration carries its own two consents (terms+privacy required, marketing optional) — account creation is itself a RODO event.
- **No email-apply flow exists today** — no `mailto:` apply path in UI or schema (no `email`/`applyEmail` field on `Job`, live-verified). The historical "email applies" of bulldogjob are gone; the only board-hosted channel is `applyCv`.

## Anti-bot / effort notes

- **Cloudflare Turnstile on registration** (site key `0x4AAAAAAFU49CR0F26yuMJn`, live-verified in the live-fetched register chunk): submit is gated by `POST /api/validate` `{"cf-turnstile-response": <token>}` → `{success: true/false}`. Live-verified: bogus/empty token → **HTTP 403 "forbidden"**. This protects *account creation*, which is the UI's gate to applying.
- **The apply mutations themselves carry no captcha in the client** (the apply-form chunk calls no Turnstile validator — verified by tracing the `Gg` export's importers). Server-side enforcement on `applyCv` is **unknown/unverified**.
- Cloudflare edge behavior (consistent with docs/scraping/bulldogjob.pl.md): bare `/`, `/companies/jobs`, `sitemap.xml` **and all `/auth/*` pages** 403-challenge plain curl; search pages, offer pages, `/application` pages and `/graphql` (queries *and* mutations, ~230 requests this probe) all work with a plain browser UA. No rate-limit headers, no blocks observed.
- No CSRF token anywhere in the GraphQL flow (mutations validated and executed with just `Content-Type` — live-verified); auth is session-cookie-based (next-auth-style `signIn` in the client), so a logged-in browser session's cookie jar is all an automator would need.
- Dup-apply guard: `Job.applied` flips per-user (UI button swap); server-side re-apply behavior untested.

## Automation verdict

- **Case B: detection + destination extraction fully automatable today at zero cost** — add `internalApplication applyUrl` to the existing `searchJobs` node selection; store `applyUrl` and classify by host (table above). Submission is out of scope for a unified flow — ≥10 heterogeneous ATSs behind the links, each with its own form/bot defenses; treat Case B as "hand off to human with the deep link". (`applyExternal` can mint a tracked URL but logs a click-through server-side — unnecessary, since the stored `applyUrl` is already complete.)
- **Case A: mechanism fully mapped, submission gated by an account.** The exact automatable mechanism is a **single multipart GraphQL POST** (`applyCv` with `name`, `email`, `phone`, `message`, `linkedin`, `cv: Upload`, `consents`, `jobId`, `referer`) — no CSRF, no captcha on the mutation client-side, and the anonymous execution probe suggests **no session check before job lookup**. Two blockers, in order:
  1. **Unverified anonymous execution on a real job** — one deliberate, human-supervised live apply with a throwaway CV would settle whether a session is required (probe stopped at the hard rule). If it works anonymously, Case A is a ~day of engineering (multipart builder + consent echo).
  2. If a session is required: registration (Turnstile — needs a real browser or a solver, ToS-fragile) or manual OAuth once, then reuse the session cookie — ~days of effort with a Playwright harness around registration only; the apply itself stays a plain curl-able multipart POST.
- Consent/RODO responsibility stays with the operator: the mutation accepts arbitrary `consents` values — a compliant automation must echo the offer's real required consents (`job.consents`) truthfully.
- **Recommended pipeline change (cheap, do it regardless):** persist `internalApplication` + `applyUrl` + `applyViaProfile` from the existing `searchJobs` listing query; Case A currently = **one employer (Luxoft DXC, 100/106)** — a targeted Luxoft-only automator would cover ~94% of today's Case A, with a single consent (id 11) and a stable form shape.

## Example curl commands

```bash
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# 1) Classify offers at LISTING level (free — same query the scraper already runs):
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" -H "Content-Type: application/json" \
  -d '{"query":"query($l: LocaleEnum!) { searchJobs(country:\"PL\", filters:{city:[\"Remote\"]}, language:$l, order:{direction:DESC, field:PUBLISHED}, page:1, perPage:5) { nodes { id internalApplication applyUrl applyViaProfile } } }","variables":{"l":"pl"}}'
# internalApplication:true  ⇒ Case A (board form on /companies/jobs/<id>/application)
# internalApplication:false ⇒ Case B (applyUrl = external destination, utm-tagged)

# 2) Case A offer: fetch consents + form config from the GraphQL detail query:
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" -H "Content-Type: application/json" \
  -d '{"query":"query($l: LocaleEnum!) { job(id: \"272996-ai-engineer-wroclaw-luxoft-dxc\", language: $l) { id internalApplication applyViaProfile company { name managed } consents { id required text } } }","variables":{"l":"pl"}}'
# consents:[{id:"11",required:true,…}] → checkboxes that must be echoed as consents:[{consentId:"11",value:true}]

# 3) Apply-page sanity (SSR, anonymous, no login wall on the HTML itself):
curl -sS -A "$UA" "https://bulldogjob.pl/companies/jobs/272996-ai-engineer-wroclaw-luxoft-dxc/application" -o apply.html

# 4) Schema probe (safe — validation error only, executes nothing):
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" -H "Content-Type: application/json" \
  -d '{"query":"mutation { applyCv(input: {jobId: \"x\", candidateAttributes: {}}) { zz } }"}'
# → 'name' and 'email' on ProposalCandidateAttributes are required; 'zz' not on ApplyCvPayload

# 5) Turnstile endpoint behavior (safe, validation only — NOT a token):
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/api/validate" \
  -H "Content-Type: application/json" -d '{"cf-turnstile-response":"bogus"}' -w "%{http_code}\n"
# → "forbidden", 403 (guards registration, not the apply mutations)

# 6) Case B: extract the external destination (then hand off — do not automate the ATS):
curl -sS -A "$UA" -X POST "https://bulldogjob.pl/graphql" -H "Content-Type: application/json" \
  -d '{"query":"query($l: LocaleEnum!) { job(id: \"273275-platform-support-engineer-l2-uforce\", language: $l) { internalApplication applyUrl } }","variables":{"l":"pl"}}' \
| python3 -c 'import json,sys; j=json.load(sys.stdin)["data"]["job"]; print(j["applyUrl"])'
```

**Do not** fire `applyCv`/`applyWithProfile` with real candidate data against a real offer outside a deliberate, human-initiated apply (RODO consent semantics + the 404 probe is the only safe execution); **do not** fire `applyExternal` against real offers either — it records a click-through on the employer's analytics, and the stored `applyUrl` already contains everything it would return.
