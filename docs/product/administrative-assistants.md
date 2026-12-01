# Administrative assistants

## Seats and billing

Active owners, full-access practice admins and therapists continue to count as paid seats.
One active `assistant` per practice is included. Additional active assistants use the
existing $39/month or $421/year seat price. Portal users and inactive staff remain free.
There is a minimum of one paid seat. The free assistant is a quantity allowance, not
attached to a particular person. Exclusions, deactivation, reactivation and checkout
all use `PracticeSubscription.billable_user_count_for_practice`.

Team invitations and reactivation use the existing Stripe quantity synchronization;
a Stripe failure is reported to the owner rather than silently treated as success.
Private early-access invitations can add one included assistant, but adding further
billable staff still requires leaving the single-seat free offer.

## Roles and permissions

Existing `admin` accounts retain full clinical access and stay billable. They are
not converted automatically. Owners/admins invite a new **Administrative assistant**
from Team management. Default access: contact creation/editing, scheduling/rescheduling/
cancellation, portal account invitations and form completion statuses. Billing is off
by default; the owner/admin can enable a limited invoice overview and recording of
payments already received. This does not initiate a card charge or refund.

Assistants sign in through the normal password/email/MFA flow. Dashboard redirects to
`/accounts/assistant/`. A fail-closed middleware restricts this role to explicitly
listed administrative and personal security routes, including when an account still
has a therapist profile or forged permission JSON. Existing mixed clinical pages are
not reused. A separate permission ceiling cannot grant clinical access, signatures,
exports, documents, intake answers, patient messages, video rooms, team management,
subscription management or integration settings. Assistant permissions never satisfy
`has_practice_permission` on existing clinical/full workspace views.

Administrative projections use allowlisted `values()` fields. Form statuses do not
include form names, questions, answers or signatures. Invoice overview excludes
clinical codes and invoice notes. Appointment/contact forms exclude notes and video
room links and reject foreign-practice relations. All writes are CSRF protected,
tenant scoped, audited and subject to subscription access middleware. Session saves
retain existing email-notification signals and external calendar sync behavior.

Contact, session and payment editors open in the shared side panel, with full-page fallback.

The initial workspace shows up to 100 records per area and name search for contacts.
It does not expose a clinical chart, general chat, bulk export or recurring-session
editor. Use the clinical account for these functions. This is an administrative role,
not an AI assistant.

Published terms are versioned `2026-12-01-standard-v5` and billing conditions
`2026-12-01-commercial-v3`; previously stored acceptance evidence is unchanged.

## Release

Apply migration `accounts.0013` via the normal release workflow only. It adds a role
choice without rewriting existing users or subscriptions. No production Stripe
subscription needs changing before the first assistant is invited. Existing paid
quantities are reconciled on the normal team change/checkout paths; no bulk Stripe
mutation is part of this release. Test with one owner and a newly invited assistant,
then enable billing permission only if required. To withdraw access, deactivate the
assistant in Team management. Keep normal authentication requirements enabled.
