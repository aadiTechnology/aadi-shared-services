# Rollout: Email + Document services for Employee Management

State on 2026-12-13: services deployed on Coolify (app `cjkmcfoqyyjqhgmvcefic0lx`, running healthy, SMTP + Backblaze configured and verified live). Hostname set to
`services.aaditechnology.com`; **the owner adds the DNS record** (A to the Coolify server) so the certificate is issued.

Remaining, in order:
1. **Merge** Identity branch `register-shared-services` (adds `REGISTER_SERVICES_JSON`), deploy Identity.
2. In Identity's Coolify environment set `REGISTER_SERVICES_JSON` (services email + document, client `employees-svc` for product `employees`, audiences
   `identity email document`, scopes `identity:enrol identity:remove identity:entitlements email:send document:write document:read`, `subscribe: ["aadi-test"]`, a new client secret). Redeploy Identity.
3. In Employee Management's Coolify environment set `IDENTITY_SERVICE_CLIENT_ID=employees-svc`, `IDENTITY_SERVICE_CLIENT_SECRET=<same secret>`,
   `EMAIL_SERVICE_URL=https://services.aaditechnology.com`, `DOCUMENT_SERVICE_URL=https://services.aaditechnology.com`; redeploy.
4. Check: approve a leave request in Aadi-Test (an email arrives), finalise a payroll month (payslip PDF stored; see `docs.stored` usage rows).
Other companies need a subscription to `email` and `document` in Identity before their tokens are issued.
