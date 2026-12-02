# NuviaMy administrative AI assistant

Implemented 2026-12-02; **not deployed or enabled**. This is a bounded administrative pilot, not clinical chat or an autonomous operator.

## Product and usage

`/practice-assistant/` offers five tools: schedule up to eight weekly sessions, prepare an inactive nonclinical form template, prepare a self-pay draft invoice for a past session, create a task assigned to the caller, and add date-specific available hours. Users choose a task and enter structured local fields. Arbitrary free-text instructions are intentionally not sent to the model. Creating clients, clinical notes, treatment plans, signed documents, sending email, payments, deleting records and insurance invoice generation are outside this pilot.

The caller reviews every proposal and explicitly confirms a CSRF-protected POST. Proposals expire after 15 minutes. A proposal is bound to the practice and user; confirmation rechecks authorization, selected records and conflicts. The entire batch is transactional and repeating confirmation does not duplicate records. New sessions have reminders/Google sync disabled. No outgoing email, signature, published invoice or payment is triggered.

The included allowance is 100 generation attempts per practice per calendar month UTC. The optional package is **1,000 total attempts**, not 1,000 extra, for **$9 USD per practice/month plus taxes**. Counters are shared by all eligible team members. Failed provider attempts count; review/confirmation/replay of the same request ID do not. Purchasing mid-month does not reset usage; unused requests do not roll over. No automatic overage purchase exists. The initial service-wide budget reserves $0.001 per attempted fixed-model call up to $20/month, conservatively including unknown timeout outcomes. This application bound is not an AWS invoice guarantee; verify current token pricing and configure AWS billing alerts before activation.

## Local client questions

`/practice-assistant/client-questions/` provides next/in-progress session, five recent sessions, contact details, pending form titles/status and ten latest draft/unpaid invoices. It uses local permission-scoped queries, not Bedrock, and consumes no generation requests. Draft invoices are explicitly distinguished from money owed; existing client-balance calculations apply to published invoices. No clinical notes, form answers or documents are read. The assistant pages omit the global clinical inbox counter query. Local query access is audited without contact details or question text. No patient IDs are placed in query-string parameters.

## Data boundary

The Bedrock adapter accepts only an allowlisted task enum and, for form drafts, one of three topic enums. No user text, IDs, patient names, exact dates, amounts, retrieved records or execution results are passed to it. Nova Micro is invoked once with one narrowly defined tool, at most 1,000 output tokens, no automatic retries, and a 20-second read timeout. The response is untrusted: validate the requested tool and shape; never execute generated code or URLs. Plain form questions are escaped on display and saved inactive for human review, without clinical or legal correctness claims.

Use the existing host IAM role with `ops/aws/practice-ai.json`: `bedrock:InvokeModel` only for `amazon.nova-micro-v1:0` in `us-east-1`. No static AI credentials, global/cross-region profile, knowledge base, vector database, model training, shell, SQL or unrestricted HTTP tool is used. Agent orchestration and tools are NuviaMy code; model weights remain AWS's.

Local proposal selections are encrypted using the existing stable `FIELD_ENCRYPTION_KEY`, fail closed without the key, and cleared on execution. `expire_ai_plans` clears expired selections; the existing appointment reminder command runs it when AI is enabled. Verify that reminder timer is active before pilot activation; `ops/expire-ai-plans.sh` can also be scheduled every five minutes. Expiry blocks use immediately regardless of cleanup timing. Status, tool, actor and aggregate counters remain as workflow/security records; this is separate from append-only audit events. SDK exception bodies are neither logged nor displayed; existing Sentry sanitization is retained.

## Billing

Purchases default off. This add-on uses a **separate Stripe monthly subscription with quantity one**, sharing the main subscription's customer. This supports annual base plans without introducing mixed-interval changes or altering seat billing. Validate the configured Price is active, USD 900 cents, monthly interval one, licensed; prepare Stripe Tax and a suitable product tax code. Checkout displays the final taxes/total. The explicit local price confirmation is audited with the offer and billing-terms version. Return URLs never grant access; only verified Stripe events for the exact locally-created Checkout session bind a subscription. Validate customer, metadata, price, quantity and current subscription before entitlement. AI events are consumed before the main subscription synchronizer. Refresh current Stripe state when processing events to tolerate delayed deliveries.

Cancellation remains available when the AI flag is disabled or the workspace has expired. Cancel renewal at the paid period end. Main subscription cancellation schedules the add-on to stop by the main subscription end; actual base termination cancels it. Support must assess any unused paid portion if the periods differ. The app does not silently refund payments. Entitlement requires active/trialing status and a future paid-period end; past-due/canceled/expired packages do not increase allowance.

## Release and activation

1. Run the new app tests, existing billing/security/account suites, infrastructure lint and migration checks. Deploy through the existing GitHub main → test → AWS workflow; apply `practice_ai.0001_initial` and reapply runtime grants there.
2. Review/execute `ops/aws/practice-ai.json` for the existing host role. Confirm exact-model availability, quotas and applicable Bedrock terms, retention/logging controls, region and credit eligibility/expiry. No live model call or IAM change was performed during implementation.
3. Set protected host environment `PRACTICE_AI_ENABLED=true`, `PRACTICE_AI_GENERAL_AVAILABLE=false`, and `PRACTICE_AI_PRACTICE_IDS=<approved fictional-data practice>`. Keep `PRACTICE_AI_BILLING_ENABLED=false`. The default list is empty; no hardcoded production account is granted access. Verify `expire_ai_plans` scheduling and AWS budget alerts.
4. Exercise each tool with synthetic records; verify no patient fields appear in inference payloads/logs and measure failure rate, latency and cost. Start a general rollout only after these checks.
5. For purchases, create/review the $9/month Stripe product/Price, tax setup and live webhook delivery. Store `STRIPE_AI_MONTHLY_PRICE_ID` in protected configuration and then enable `PRACTICE_AI_BILLING_ENABLED`. The existing signed webhook endpoint handles package events. No Stripe product, price or subscription was created during implementation.

Public privacy/terms versions describe this optional feature; prior signed agreements are not replaced or recorded as newly accepted. No HIPAA certification or zero-retention claim is made by this feature.
