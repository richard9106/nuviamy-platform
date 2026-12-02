# Guided start and personal setup support

Implemented 2026-11-28. Deployment follows the standard main/CI/AWS release workflow.

## Public offer

The homepage highlights the existing $39 per active internal user/month plan, guided setup, contact CSV import, and complimentary 20-minute personal setup calls for founding therapists. Existing annual pricing, taxes, processing charges and the reviewed 50-place/up-to-six-month invitation program remain separate. No new billing exemption, unlimited migration service, response-time SLA or appointment availability is promised.

`/help/contact/?intent=welcome` prefills the existing protected support form with topic **Practice setup**, time zone, availability and setup questions. It does not send a message on GET or create a calendar booking. NuviaMy support reviews requests in the existing support inbox and arranges a time. Use fictional examples during calls; do not request patient records, payment details or credentials through support.

## Guided first session

`/getting-started/` provides a permission-aware journey with two phases:

1. Prepare: confirm practice details/time zone/availability → select or create a client and assign their clinician → assign forms through the existing review-and-send flow → schedule a session.
2. Follow up: after the selected session ends (or is marked completed), save its note → create a draft invoice.

Progress follows the **same client and appointment**, using tenant-scoped and clinician-scoped records. Each user has a persisted journey per practice, can select an existing client/session, pause/resume the dashboard card, and skip/restore optional forms or billing. Changing clients resets the selected session and optional skips. Lost access never substitutes another chart. Disabled or unavailable steps do not grant new permissions. Assistants retain their existing route boundary.

The main Continue link opens supported editors in the shared side panel; saved records return to the guide. Forms retain their existing explicit review/send confirmation. The guide itself never sends invitations, signs notes, publishes invoices or charges clients. Guided invoices are forced to draft. Assigned forms and active portal access are shown separately; pending client responses remain visible. Agreements and subscription controls still apply. The guide is not a compliance certification.

Practice setup adds a validated IANA time zone (default UTC) and requires active weekly hours or a future available override before confirmation. Request middleware uses the practice time zone for authenticated workspace rendering and form input, preserving stored appointment instants. Review availability after a zone change. Background workers/provider configuration are not automatically changed by this preference.

`/getting-started/demo/` is a static fictional example: opening it creates no client, appointment or message. Selected journey references are private workflow preferences. Aggregate daily counters contain only day, a fixed event name and count; the platform overview shows action counts, **not unique users or conversion rates**. The privacy notice describes both uses. Normal authenticated audit records remain separate.

Schema migrations: `practices.0015_practice_time_zone` and `dashboard.0006_journeymetric_firstsessionjourney`. Release through the standard CI/AWS migration workflow only.

## Contact CSV

Client directory → **Import contacts**, `/clients/import/`.

- Requires client-create permission and existing authentication, tenant, CSRF and subscription controls.
- UTF-8 (optional BOM), comma separated, unique headers. Required: `first_name,last_name`; optional: `email,phone`. Unknown columns are rejected; clinical records are outside this importer.
- Up to 500 rows, 512 KB. Invalid files produce no writes. Fields are validated against the Client model.
- Preview shows create/skip results before confirmation. Case-insensitive matching full name OR nonempty email is conservatively treated as a duplicate, within the practice or file. Matching names can represent different people: review before importing; add those records manually if appropriate.
- The preview payload is encrypted with the existing field-encryption key, bound to user and practice, and expires after 15 minutes. Files and preview payloads are not persisted server-side.
- Confirmation locks the practice and rechecks duplicates. Replaying an already completed import skips the matching records. Existing contacts are never changed.
- Creates active self-pay contacts with no assigned therapist, portal account or imported consent. Email reminder permission starts **off**. No invitations, reminders or other client messages are sent.
- Creates standard per-record audit events without contact details in audit metadata. Existing access audit applies. Responses are no-store.

## Website images

`static/marketing/therapy-session-welcome.webp` and `therapists-collaborating.webp` were generated with the built-in image generation tool for this project on 2026-11-28, then optimized to 1200×800 WebP (about 95/107 KB). They depict fictional people and are captioned as AI illustrations, not testimonials or customers. Original image exports remain in the local image-generation library; no real patient data was used. Images are local static assets, with lazy loading and explicit dimensions.

## Validation

Relevant suites: `apps.clients.test_imports`, `apps.dashboard.test_getting_started`, `apps.dashboard.test_first_session`, existing appointment/clinical/billing/account suites. Desktop/mobile snapshots use an isolated in-memory database with fictional fixtures. Validate the existing production migration/check jobs before release.

## Compact dashboard entry — 2026-12-02

The greeting banner now contains the first-session status/progress and its single primary action. The redundant Getting started shortcut and separate setup card are removed. A compact Quick tour button sits beside the action; it is hidden while the tour is open and after completion/dismissal in the current visit. Existing optional cookie consent still governs remembering completion across visits. No browser storage is introduced without preference consent.
