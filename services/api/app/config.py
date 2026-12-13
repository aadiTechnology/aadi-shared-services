"""Settings from the environment. Secrets (SMTP password, Backblaze key) live only here, in the service's own environment; no product, app or browser sees them."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    database_url: str = "sqlite:///./var/services.db"
    identity_issuer_url: str = ""
    identity_issuer_also_accept: tuple = ()
    # email
    email_backend: str = "file"  # smtp | file | memory
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    email_daily_limit: int = 500  # per company
    # documents
    storage_provider: str = "local"  # local | backblaze
    local_storage_dir: str = "var/files"
    b2_key_id: str = ""
    b2_app_key: str = ""
    b2_bucket: str = ""
    link_secret: str = ""
    link_minutes: int = 15
    max_upload_mb: int = 10
    extra: dict = field(default_factory=dict)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def load(env=None) -> Settings:
    e = env if env is not None else os.environ
    g = lambda k, d="": (e.get(k, d) or d).strip()  # noqa: E731
    s = Settings(
        app_env=g("APP_ENV", "development"), database_url=g("DATABASE_URL", "sqlite:///./var/services.db"),
        identity_issuer_url=g("IDENTITY_ISSUER_URL").rstrip("/"),
        identity_issuer_also_accept=tuple(x.strip() for x in g("IDENTITY_ISSUER_ALSO_ACCEPT").split(",") if x.strip()),
        email_backend=g("EMAIL_BACKEND", "file"), smtp_host=g("SMTP_HOST"), smtp_port=int(g("SMTP_PORT", "587")), smtp_user=g("SMTP_USER"),
        smtp_password=e.get("SMTP_PASSWORD", ""), smtp_from=g("SMTP_FROM"), smtp_use_tls=g("SMTP_USE_TLS", "true").lower() != "false",
        email_daily_limit=int(g("EMAIL_DAILY_LIMIT", "500")),
        storage_provider={"b2": "backblaze"}.get(g("STORAGE_PROVIDER", "local").lower(), g("STORAGE_PROVIDER", "local").lower()),
        local_storage_dir=g("LOCAL_STORAGE_DIR", "var/files"),
        b2_key_id=g("DMS_B2_KEY_ID") or g("B2_KEY_ID"), b2_app_key=g("DMS_B2_APP_KEY") or g("B2_APP_KEY"), b2_bucket=g("DMS_B2_BUCKET_NAME") or g("B2_BUCKET_NAME"),
        link_secret=g("LINK_SECRET"), link_minutes=int(g("LINK_MINUTES", "15")), max_upload_mb=int(g("MAX_UPLOAD_MB", "10")))
    if s.is_production:
        missing = [n for n, v in (("IDENTITY_ISSUER_URL", s.identity_issuer_url), ("LINK_SECRET", s.link_secret)) if not v]
        if s.email_backend == "smtp" and not (s.smtp_host and s.smtp_from):
            missing.append("SMTP_HOST/SMTP_FROM")
        if s.storage_provider == "backblaze" and not (s.b2_key_id and s.b2_app_key and s.b2_bucket):
            missing.append("DMS_B2_KEY_ID/DMS_B2_APP_KEY/DMS_B2_BUCKET_NAME")
        if missing:
            raise RuntimeError("Missing settings in production: " + ", ".join(missing))
    return s
