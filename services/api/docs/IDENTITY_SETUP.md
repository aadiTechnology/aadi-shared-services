# Identity setup for the Email and Document services

1. Register two products of kind `service`: keys `email` and `document` (Identity checks the token audience against these).
2. Create a service client per calling product, e.g. `employees-svc` for product `employees`, audiences `["email","document"]`, scopes `email:send document:write document:read` (secret shown once).
3. Subscribe each company that should use them to the `email` and `document` services (Identity refuses a token otherwise: "The company has no active subscription for this service").
4. In the calling product set `EMAIL_SERVICE_URL`, `DOCUMENT_SERVICE_URL`, `IDENTITY_SERVICE_CLIENT_ID`, `IDENTITY_SERVICE_CLIENT_SECRET`.
