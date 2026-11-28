# Guided start and personal setup support

Implemented 2026-11-28. Deployment follows the standard main/CI/AWS release workflow.

## Public offer

The homepage highlights the existing $39 per active internal user/month plan, guided setup, contact CSV import, and complimentary 20-minute personal setup calls for founding therapists. Existing annual pricing, taxes, processing charges and the reviewed 50-place/up-to-six-month invitation program remain separate. No new billing exemption, unlimited migration service, response-time SLA or appointment availability is promised.

`/help/contact/?intent=welcome` prefills the existing protected support form with topic **Practice setup**, time zone, availability and setup questions. It does not send a message on GET or create a calendar booking. NuviaMy support reviews requests in the existing support inbox and arranges a time. Use fictional examples during calls; do not request patient records, payment details or credentials through support.

## Guided first session

`/getting-started/` is available from the dashboard. It shows only actions the user's role allows: availability, first client, intake assignment, appointment, first session note. Completion derives from existing tenant-scoped records rather than manual checkboxes. Appointment/note queries also use clinician scope. Completed actions link to the corresponding lists. Practice agreements remain a prerequisite for real records; the checklist is not a compliance certification.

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

Relevant suites: `apps.clients.test_imports`, `apps.dashboard.test_getting_started`, existing client/dashboard/support suites. Validate responsive layouts and the existing production migration/check jobs before release. No schema migration is introduced.
