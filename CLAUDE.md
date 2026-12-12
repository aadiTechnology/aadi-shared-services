# Rules for Claude agents (aadi-shared-services)

1. Before implementing any shared capability (documents, email, LLM, notifications, storage, calendar), search `registry/services.json`. Reuse a live service; do not build a second one inside a product.
2. A service follows `docs/SERVICE_STANDARD.md`: Identity service tokens only (no shared keys), the company taken from the token, per-company quotas, usage records, JSON logs, error envelope.
3. Provider credentials (SMTP, API keys, push keys, storage keys) are stored and used by the service, set by the platform super admin through its secure screen, encrypted at rest, never returned by an API, and never in a browser, mobile app, npm package or tenant configuration.
4. Add or change a service by editing the registry in the same change. Run `python -m pytest -q` and `python tools/check_registry.py`.
5. A product's feature definition lists the services it needs from this registry, with the scopes.
