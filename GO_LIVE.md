# Go-live checklist

Status of the platform at the end of M9 and what has to happen before real clubs use it.
✅ done in the repository · ☐ to do at go-live (needs an owner decision, an account or the real environment).

## Product
- ✅ Clubs, teams, roster, invitations, roles, consents; sign-in with password, magic link, Google, Apple, TOTP
- ✅ Upload (resumable), processing, HLS player, comments, clips, playlists, drawings
- ✅ Tagging, match report, shots, goalkeepers, insights, season, opponents, plays, assignments, notifications
- ✅ Video analysis baseline (calibration, detection, tracking, teams, physical load, formations): **estimates**,
  labelled in the UI; trained models are the next quality step (ADR 012, Q-ML-2)
- ✅ Moving cameras (operator pans and zooms, broadcast): camera motion, hall panorama, per-frame court
  homography (ADR 020); verified on synthetic panning footage and on 3 real clips (motion and panorama)
- ✅ Mark the court by hand on the hall image (panorama or median frame) when automatic calibration fails or
  looks wrong; the analysis re-runs with the points (ADR 020)
- ☐ Automatic calibration on real multi-sport halls is not reliable yet (docs/perf/real-videos.md): top-view
  search, goal detection or a learned court model
- ☐ Web player overlays (spotlight) for moving cameras need per-frame homographies; hidden until then (ADR 020)
- ☐ Validate the analysis on the club's real videos (Q-DATA-1) and adjust filming guidance

## Infrastructure (ADR 002, Q-INFRA-1)
- ✅ Object storage decided: Cloudflare R2 with EU jurisdiction (ADR 002); test-data bucket via `scripts/testdata.py`
- ✅ App hosting and managed Postgres with PITR decided: Azure Container Apps and Postgres Flexible Server, Switzerland North (ADR 002, ADR 025); owner checklists: `docs/LIVEGANG.md`, `docs/plans/produktion-checkliste.md`
- ✅ Terraform module `infra/terraform/azure` (written, not yet applied)
- ☐ First apply, migration job, custom domain with managed certificate (`infra/terraform/azure/README.md`)
- ✅ Serve HLS segments from R2 directly, not through the API and web proxy (ADR 002 point 7, `media_direct`); at go-live: R2 CORS rule on the video bucket (`infra/terraform/azure/README.md`, step 7) and a playback check
- ☐ GPU provider with DPA: on staging the ball net runs on Modal (Modal Labs, US; region EU pinned, inputs routed through Dublin; `docs/plans/modal-gpu.md`, `docs/runbooks/modal-gpu.md`). Before club videos go through it: Modal DPA with SCC signed, Modal listed as subprocessor in the privacy text
- ☐ TLS on the load balancer, HSTS preload decision, CDN for HLS segments
- ☐ Off-site backup bucket with object lock; schedule `backup.sh`; first production restore test recorded

## Configuration (production)
- ☐ `HB_ENV=production`, strong `HB_SECRET_KEY`, `HB_ENCRYPTION_KEY`, `HB_INTERNAL_TOKEN` (the API refuses dev secrets)
- ☐ `HB_COOKIE_SECURE=true`, `HB_CORS_ORIGINS`, `HB_WEB_BASE_URL`, `HB_S3_PUBLIC_URL`
- ☐ `HB_BILLING_ENFORCE=true`, Stripe keys, webhook secret and price ids (Q-BILL-1); live test purchase in test mode
- ☐ `HB_PWNED_CHECK=true`
- ☐ E-mail provider with SPF, DKIM, DMARC (ADR 009)
- ☐ `HB_OPERATOR_EMAILS` (named people, 2FA enforced), `HB_SENTRY_DSN`, `HB_OTEL_ENDPOINT`
- ☐ Optional `HB_ANTHROPIC_API_KEY` for prose summaries (DPA with the provider, no names are sent)

## Security and privacy
- ✅ ASVS L2 review (`docs/security/ASVS-L2.md`), tenant isolation and policy matrix tests, image scans
- ✅ Personal data export, account and club deletion, youth defaults, shared links without names
- ☐ External penetration test on staging
- ✅ TOTP recovery codes
- ✅ Key rotation for `HB_ENCRYPTION_KEY` (key list, `python -m handball_api.rotate_keys`)
- ☐ Privacy policy, terms, DPA template for clubs (controller) and sub-processor list; records of processing
- ☐ Data protection impact assessment for video of minors

## Operations
- ✅ Runbooks (`docs/runbooks`), restore test script, load test (`docs/perf/load-m9.md`), alert list (`infra/monitoring/alerts.md`)
- ☐ Configure probes and alerts in the chosen monitoring, on-call rota, status page
- ☐ Support mailbox and response times

## Launch
- ☐ Pilot with 2 to 3 clubs for 4 weeks (feedback loop on tagging speed, analysis quality, mobile use)
- ☐ Go/no-go review: open incidents, error rate, p95, backup and restore evidence

## Addendum 01, section 10 (status after A4)
- ☐ All P0 items meet their acceptance criteria (open: ball-dependent events and golden-set numbers, Q-ADD-8)
- ✅ Vision-Check in every milestone report; no principle violated without a reason
- ☐ End-to-end test with 3 real amateur matches from different halls (needs footage, Q-ADD-8)
- ☐ Usability test with 3 coaches without prior knowledge (needs people; script in `docs/progress/A4.md`)
- ☐ Purchase flow for monthly card and annual QR bill run through on staging (both covered by tests; Stripe test mode and a real e-banking scan pending)
- ✅ Help centre with 16 articles in German, French and English (`apps/site/content/help`)
- ☐ Status page, alerts and backups with restore test active (adapters and alert rules done, providers pending)
- ☐ Pentest scope done (`docs/security/pentest-scope.md`), external test commissioned
- ☐ Legal templates handed over for review (drafts listed in OPEN_QUESTIONS Q-ADD-5)
- ☐ Analysis time and cost per match within budget (P10), measured on real matches
- ☐ Marketing site: set `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_APP_URL`, `NEXT_PUBLIC_COMPANY_*`, deploy `apps/site/out` (see `apps/site/README.md`)

