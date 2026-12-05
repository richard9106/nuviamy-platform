# Blog resources and article-level counters

Prepared 5 December 2026. Release through the normal GitHub CI/CD workflow. The existing three article URLs are
preserved and expanded, with two new operational guides:

- `therapy-appointment-cancellation-email-templates`
- `administrative-assistant-calendar-access-for-therapists`

All five articles offer an original public PDF without registration or email,
a relevant product screenshot, a product-workflow link and a 30-day trial CTA.
The product link opens the matching marketing guide; the trial opens signup.
Neither creates a client, imports a clinical template, sends an email or charges
anything. A genuine account is still required to use the authenticated features.
All five downloads have been rendered and checked as one-page printable PDFs.

## Editorial scope

Content focuses on operating the practice, not providing diagnosis or treatment.
The progress-note resource is an organization outline rather than a validated
clinical assessment or a SOAP/DAP/BIRP format. It includes a clearly fictional,
abbreviated example and explains the standard exclusion for separately maintained
psychotherapy notes. No clinician review or endorsement is invented. Publication
is attributed to NuviaMy; Richard Marles is identified accurately as founder and
developer/editorial contact. The content does not approve the pending ES/UK scope.

Article metadata has one canonical URL, one H1, an Article schema and a real
editorial modification date. Downloads and redirect endpoints use `noindex` and
are excluded from the sitemap. Original source URLs are maintained to avoid
splitting the existing search signals across duplicate articles.

## Resource maintenance

The content lives in `apps/dashboard/blog_resources.py`; the committed PDFs are
under `static/marketing/resources/`. Regenerate only after a deliberate editorial
update, then render and review every page:

```bash
# Local authoring dependency only; not a production requirement.
uv pip install --python /path/to/authoring/python reportlab pypdf
/path/to/authoring/python -m ops.build_blog_resources
pdftoppm -png static/marketing/resources/therapy-intake-checklist.pdf /tmp/intake
```

Update the HTML guide, PDF content and editorial date together. Do not change the
date merely to imply freshness. Product images use existing fictional demonstration
assets. The assistant workspace crop derives from the earlier isolated demo, not
production patient data.

## Measurement and attribution

`BlogMetric` stores only day, a registry-validated article slug, an allowlisted broad
source, a fixed event and an aggregate count. Events: `view`, `download`,
`product_click`, `trial_click`, `signup`. Existing WebsiteMetric totals remain
separate and unchanged. Platform management shows article/event counts for the
last 30 days; only the platform operator can read that management view.

- Successful anonymous GETs to canonical article routes count views.
- Public PDF endpoints count download requests, not completed human reads.
- `/blog/<slug>/explore/` and `/start/` count the corresponding action and redirect
  only to destinations chosen from the article registry. No user-supplied target
  URL or `next` value controls the redirect.
- `blog_article` travels as a public article identifier through approved marketing
  links. Signup carries the same identifier as `marketing_article`. Only a
  successfully completed registration increments the article signup counter.
- Sources and article identifiers are validated on the server. No patient IDs,
  email addresses, full URLs, visitor IDs, IPs or device details are stored in the
  new counters. No analytics cookies, localStorage or visitor fingerprint is added.
- Signed-in users, recognizable crawlers, disabled metrics and unsuccessful
  registrations are excluded. Logging failures do not break signup or downloads.

These are request/action counts, not unique visitors or a verified conversion
rate. Parameters can be changed or lost; repeated clicks, unrecognized bots and
link scanners can influence counts. This is approximate link attribution, not
cross-device or person-level tracking. Direct static PDF requests bypass the
counted download endpoint. Preserve these limits in reporting and decisions.

PUBLIC_WEBSITE_METRICS_ENABLED remains the shared on/off switch. Public articles
explain the counting next to the resource editorial details. Existing privacy
notice provisions about daily aggregate counters and no analytics storage remain
applicable; no accepted contract snapshot is rewritten by this change.

## Validation

Focused tests cover five resources, canonical/schema/sitemap behavior, fixed
redirects, downloads, exclusion of private routes, disabled metrics, allowlisted
attribution, and successful/unsuccessful signup events. Browser checks verify the
PDF download, feature destination, trial registration and 390px mobile layout.
PDF generation tooling is not loaded by the application or needed at runtime.

Validation completed locally: **1,126 Django tests passed**, including the new
article/registration tests. Signup and public-link JavaScript checks, Ruff checks
for the new resource modules, catalog validation and migration-drift checks pass.
All five PDFs were rendered for visual inspection; browser checks confirmed the
actual PDF attachment, feature destination, registration URL and no horizontal
overflow at 390px. The collected-static asset smoke check includes the five PDFs,
resource CSS and assistant screenshot. Production image/releases use the
normal GitHub CI/CD workflow; no manual production migration or deployment occurred.
