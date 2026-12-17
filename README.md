# aadi-shared-services

Services shared by every Aadi product: email, documents, mobile push notifications, LLM (and the Video Engine, which lives in its own repository). The platform super admin stores the
provider credentials once, in a screen of the service; products call the service with an Identity service token and never see a secret.

| Service | State | Sprint |
|---|---|---|
| Video Engine | live (repository `ScriptToVideo`) | done |
| Email | live (`services.aaditechnology.com`) | done |
| Document | live (`services.aaditechnology.com`) | done |
| Mobile notification | planned (Employee Management sends through Expo itself until a second product needs it) | later |
| LLM | planned | not scheduled |

`registry/services.json` is the list agents search while defining a feature. The rules every service follows are in `docs/SERVICE_STANDARD.md` (Aadi Service Standard v1).

```
python -m pytest -q
python tools/check_registry.py
```
