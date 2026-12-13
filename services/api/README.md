# Aadi shared services API (Email + Document)

One deployable, two services, each with its own Identity audience and scopes. The company is read only from the verified Identity service token.

| Service | Audience | Scope | Endpoints |
|---|---|---|---|
| Email | `email` | `email:send` | `POST /v1/emails` (`Idempotency-Key`, per-company daily limit, header-injection checks) |
| Document | `document` | `document:write`, `document:read` | `POST /v1/documents`, `GET /v1/documents[?reference=]`, `GET /v1/documents/{id}`, `/content`, `POST /v1/documents/{id}/link` (15-minute signed link), `DELETE` |

Files are stored under `<tenant_id>/document/<id>` in Backblaze B2 (`STORAGE_PROVIDER=backblaze`) or on disk (`local`, dev and tests). SMTP (`EMAIL_BACKEND=smtp`), `file` (dev outbox) or `memory` (tests).
Every send and store writes a metering row (`email.sent`, `docs.stored`, `docs.bytes_stored`) and documents write an audit row. Health: `/health`, `/ready`. OpenAPI: `/v1/openapi.json`.

Run tests: `pip install -r requirements-dev.txt && python -m pytest -q` (SQLite, no Docker). Identity prerequisites (products `email`/`document` of kind service,
a service client for each calling product, company subscriptions) are listed in `docs/IDENTITY_SETUP.md`.
Known shortcut: tables are created at start (`create_all`), not by Alembic yet.
