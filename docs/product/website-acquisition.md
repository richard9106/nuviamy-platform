# Public website acquisition counters

The platform overview (`/staff/`, restricted to platform operators) shows the last 30 days of aggregate public website activity by source and event. Counters start at deployment; there is no historical backfill.

- Events: successful anonymous public page GETs, completed practice signups, and successfully submitted founding therapist applications.
- Sources: `aws_showcase`, `linkedin`, `tiktok`, `instagram`, `youtube`, `search`, and `direct_other`.
- Counts are requests/events, not unique visitors, sessions, people, conversion rates or verified leads. Known crawler user agents are excluded; automated traffic and repeat views can still inflate totals.
- Only daily date/source/event/count are persisted. No IP, visitor ID, raw referrer, full URL, user agent, cookie or browser storage is recorded by this feature. Authenticated page views and clinical/app routes are excluded.
- Referrer hosts are reduced to a fixed channel allowlist. UTM source values are allowlisted. The public-site script carries the broad channel on same-origin public links and a hidden form field, without persisting it in browser storage. Attribution can be missing, spoofed or lost when a browser suppresses referrers/JavaScript.
- Counters fail open on database errors without logging request details. `PUBLIC_WEBSITE_METRICS_ENABLED=false` disables writes; enabled by default only in production.

## AWS Showcase

Public profile: https://startups.aws.com/showcase/startup-details/23fa6f03-1169-4a6a-8bce-d2e6a1046a71

Recommended website link in that profile:
`https://nuviamy.com/?utm_source=aws_showcase`

This explicit channel works when the referring service suppresses its referrer. The site's canonical URL remains `https://nuviamy.com/`. LinkedIn's announcement is at https://www.linkedin.com/feed/update/urn:li:activity:7533520915033288704/.
