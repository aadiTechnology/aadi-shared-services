# Aadi Service Standard v1

Status: DRAFT for review · 2026-11-11 · Applies to every shared service and, where noted, every product.
Purpose: make a new service cheap to build, safe by default, and consistent, so products can reuse it without surprises.
Words: **MUST** = required, **SHOULD** = expected unless there is a written reason, **MAY** = optional.
Source ideas: [RFC 9068](https://www.rfc-editor.org/rfc/rfc9068.html) (JWT access tokens), [RFC 8693](https://www.rfc-editor.org/rfc/rfc8693.html) (token exchange), OAuth 2.0 client credentials, OpenAPI, RFC 9457 (problem details; not re-fetched this session, verify wording before publishing).
Rule that governs everything: **Aadi Identity is the only login and entitlement authority** (owner decision).

## 1. What a service is
A service is an independently deployed program with its own API and its own database, usable by many products and, if it has a UI, sold on its own. It MUST NOT read another service's or product's database. It MUST work when other services are down for non-essential features (fail clearly, never corrupt data).

## 2. Identity and tokens
1. A service MUST NOT store passwords or run its own login. People sign in only through Aadi Identity (OIDC, authorization code with PKCE).
2. The service MUST validate every access token: signature (keys from Identity's JWKS, cached with rotation support), `iss` equals Identity, `aud` equals this service, `exp` not passed, `typ` as per RFC 9068. Tokens with algorithm "none" MUST be rejected.
3. Claims every token carries: `sub` (user or client), `tenant_id`, `client_id` (the calling product), `scope`, and for user-driven calls `acting_user`. [ASM: exact claim names to be fixed in Identity during Phase 1.]
4. **Tenant context comes only from the verified token.** A `tenant_id` in a URL, body or header is never trusted on its own; if present, it MUST equal the token's.
5. Entitlement: before doing work the service MUST confirm the tenant has this service (from a token claim or Identity's entitlement API, cached for at most 5 minutes). If not: `403`.
6. Product → service calls use a **service token** from Identity (client credentials, per product, per environment, rotatable). Shared static secrets copied between apps are not allowed in new work and are to be retired from existing integrations in Phase 1.
7. Use token exchange (RFC 8693) only when the service must decide per end user. Until then the calling product vouches for its user and the service records `acting_user` for audit.
8. Scopes are named `<service>:<action>`, for example `video:create`, `video:read`, `docs:write`.

## 3. Tenant isolation
1. Every table that holds tenant data MUST have `tenant_id NOT NULL`, indexed.
2. Every query MUST be filtered by the request's tenant. Enforce it in one place (a repository layer or middleware), not in each handler.
3. Services on PostgreSQL SHOULD also enable row-level security keyed on a per-request setting, as a second lock.
4. Files MUST be stored under `tenant_id/<service>/…`. Download links MUST be signed and expire (default 15 minutes).
5. Each service MUST ship automated tests that, as tenant A, try to read, update and delete tenant B's records and prove it fails. These tests MUST pass in CI before any deploy.
6. Never return another tenant's data in an error message, a count, or a search result.

## 4. API rules
1. REST + JSON, described in an OpenAPI file stored in the repository and published at `/v1/openapi.json`.
2. Paths start with the version: `/v1/...` for **new** services (amended: an already-published stable path such as the Video Engine's `/api/v1/video-jobs` is kept; live APIs are never renamed). Within v1 only **add** things (new optional fields, new endpoints). Removing or changing meaning needs `/v2`, and v1 stays for at least 6 months after announcing its end date [ASM: duration].
3. Names: plural nouns (`/v1/jobs`), lower-case, `snake_case` fields, ISO 8601 UTC timestamps, money as integer minor units (paise) with a currency code.
4. Lists use cursor pagination: `limit` (default 50, max 200) and `cursor`.
5. Errors use one format (amended: the Video Engine's existing envelope is the Aadi standard): `{"error": {"code","message","details"}, "correlation_id"}`. No stack traces. Use correct status codes: 400 validation, 401 no/invalid token, 403 not allowed, 404 not found *or not visible to this tenant*, 409 conflict, 422 business rule, 429 rate limited.
6. **Idempotency:** every create that costs money or sends something (jobs, emails, payments) MUST accept an `Idempotency-Key` header; the same key within 24 hours returns the first result, not a second action.
7. **Long work uses the job pattern:** `POST /v1/jobs` returns `202` with `job_id` and `status_url`; `GET /v1/jobs/{id}` returns `queued | running | succeeded | failed | cancelled` with progress and a result link; optional `callback_url` receives a signed webhook on completion.
8. Webhooks MUST be signed (HMAC with a per-subscriber secret and a timestamp), retried with back-off, and safe to receive twice.
9. Rate limits and quotas are per tenant, and the response says which limit was hit and when it resets.
10. A contract test (calls the real API against the OpenAPI file) MUST run in CI.

## 5. Data
1. A service owns its data and exposes it only through its API. Other apps store the service's IDs, never copies of its tables.
2. Migrations are versioned scripts (Alembic for Python services) and run automatically and safely on deploy; they MUST be backward compatible for one release so a rollback works.
3. Personal data is limited to what the service needs; deleting or anonymising a person's data on request MUST be possible and audited (DPDP readiness).
4. Backups: daily, restore tested at least every quarter; the result is written down.

## 6. Observability
**Logs:** JSON, one line per event, always with `ts, level, service, env, request_id, tenant_id, user_id, route, status, duration_ms`. Never log passwords, tokens, API keys or full personal data.
**Correlation id (amended):** accept `X-Correlation-Id` (as the Video Engine already does), create one if missing, return it in the response and pass it on to every downstream call. Logs call it `correlation_id`.
**Health:** `GET /health` (process is up, no auth) and `GET /ready` (database and critical dependencies reachable).
**Metrics and alerts (minimum):** error rate, p95 latency, queue depth for jobs, and uptime checks with alerts to a person.
**Error tracking:** every service reports unhandled errors to one error tracker.
**Audit:** an append-only table `audit_log(id, ts, tenant_id, actor_type, actor_id, acting_for, action, object_type, object_id, request_id, summary)`. Written for: sign-in-related admin changes, permission changes, exports, deletes, approvals, configuration changes, and anything with money or customer messages. No edit or delete in the API.

## 7. Usage metering (so services can be sold)
Every billable action emits one **usage event**, written in the same database transaction as the action (outbox) and delivered later to the billing collector:
`{event_id, ts, tenant_id, service, meter, quantity, unit, client_id, request_id}`
Examples: `video.minutes_rendered`, `email.sent`, `storage.gb_month`, `docs.stored`. Events are idempotent by `event_id`. Pass-through costs charged by third parties to the tenant's own account (for example WhatsApp messaging by Meta) are recorded separately and labelled as pass-through.

## 8. Configuration and secrets
1. Twelve-factor style: all settings are environment variables with names `AADI_<SERVICE>_<NAME>`; a documented `.env.example` lists every one (no real values).
2. Secrets live only in the deployment platform (Coolify) or a secrets manager, never in git, images or logs.
3. Per-environment values: `development`, `staging`, `production`. Production data is never used in staging.
4. Required settings: `AADI_IDENTITY_ISSUER`, `AADI_IDENTITY_JWKS_URL`, `AADI_SERVICE_AUDIENCE`, `AADI_DATABASE_URL`, `AADI_LOG_LEVEL`.

## 9. Standalone mode
A service that can be sold on its own MUST have: a web UI registered in Identity as a product, a tenant onboarding path, a quota and usage view for the Owner, API keys for customers' own integrations (shown once, stored hashed, revocable), and public API documentation. The API is identical in platform and standalone mode.

## 10. Shared kit and service template
1. One small internal library, `aadi-platform-kit`, holds only: token validation, tenant context, problem-details errors, request-id and logging setup, audit writer, usage-event outbox, idempotency helper, signed-URL helper.
2. It is **pinned by version with checksums** (same method as aadi-org-kit) so products need no private-repository access at build time.
3. It MUST NOT contain business logic. If it grows beyond about 2,000 lines, review it.
4. A **service template repository** gives a new service: FastAPI app skeleton, the kit wired in, Dockerfile, Coolify compose file, CI pipeline, OpenAPI check, isolation tests, `/health` and `/ready`, `.env.example`, README with this standard's checklist.

## 11. Definition of done for a new shared service
- [ ] Registered in Identity as a service (and as a product if it has a UI); entitlement test passes
- [ ] Token validation, tenant context and cross-tenant isolation tests pass in CI
- [ ] OpenAPI file published; contract test passes; `/v1` only
- [ ] Job pattern and idempotency in place for long or costly actions
- [ ] Logs, request id, health, error tracking, uptime alert configured
- [ ] Audit table and usage events working
- [ ] Backup and restore tested once
- [ ] `.env.example`, README, and a runbook (how to deploy, roll back, rotate credentials)
- [ ] At least one real consumer product integrated in staging

## 12. First application: Video Creator (decision 2)
Work needed to meet this standard (to be confirmed against the code, which I have not reviewed):
1. Expose the existing job-style API under `/v1/jobs` with OpenAPI, status values above, `Idempotency-Key`, and signed callbacks.
2. Accept only Identity service tokens with `aud=video-creator` and scope `video:create`/`video:read`; derive tenant from the token.
3. Store `tenant_id` on jobs, templates and outputs; write files under `tenant_id/video/`; add the cross-tenant tests.
4. Emit `video.minutes_rendered` usage events; add per-tenant quota and rate limit.
5. Move Academic Content Creator from its current credential to a client-credentials service token (one product at a time, no big-bang).
6. Register Video Creator in Identity as a service so tenants can be entitled to it.

## 13. Business Platform and built-in services (decision 3)
Business Platform builds **simple built-in notifications and document storage first**, but behind two small internal interfaces (`NotificationSender`, `DocumentStore`) whose method signatures match the future shared-service API (`send(tenant, template, recipient, data, idempotency_key)`, `put/get/list(tenant, owner_ref, …)`). Extraction later means swapping the implementation for an API client. Extract only when a second product needs the same capability.

## 14. Open points
| ID | Point |
|---|---|
| S-1 | Final claim names and the entitlement API shape, to be decided in Identity (Phase 1) |
| S-2 | API deprecation period (proposed 6 months) |
| S-3 | Central log and metrics tool (start: Coolify logs + error tracker + uptime monitor) |
| S-4 | Retention periods for audit (proposed 1 year) and job history (proposed 90 days) |
| S-5 | Verify RFC 9457 wording and cite it exactly |
