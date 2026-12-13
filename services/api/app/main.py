"""Aadi shared services: Email and Document in one deployable. Each has its own Identity audience (``email``, ``document``) and scopes; the company comes only from
the verified service token (Service Standard sections 2 and 3)."""
import hashlib
import hmac
import logging
import re
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from aadi_platform import standard
from aadi_platform.tokens import TokenError, TokenVerifier
from app import config as cfg
from app.db import AuditLog, Document, EmailMessage, UsageEvent, make_session_factory, new_id
from app.mailer import MailError, Mailer
from app.storage import StorageError, make_storage

log = logging.getLogger("services")
EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
NAME_RE = re.compile(r"[^A-Za-z0-9._ -]")


class Caller:
    def __init__(self, claims: dict):
        self.tenant, self.client, self.scopes = claims["tenant_id"], claims["client_id"], set((claims.get("scope") or "").split())


def create_app(settings: cfg.Settings | None = None, fetch=None, storage=None, mailer=None) -> FastAPI:
    s = settings or cfg.load()
    standard.setup_json_logging("aadi-shared-services")
    Session, engine = make_session_factory(s.database_url)
    store = storage or make_storage(s)
    mail = mailer or Mailer(s)
    kw = {"fetch": fetch} if fetch else {}
    verifiers = {a: TokenVerifier(s.identity_issuer_url or "https://identity.invalid", a, also_accept=s.identity_issuer_also_accept, **kw) for a in ("email", "document")}
    app = FastAPI(title="Aadi shared services", version="1.0.0", openapi_url="/v1/openapi.json", docs_url=None, redoc_url=None)
    app.state.mail, app.state.store, app.state.Session = mail, store, Session

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        cid = standard.correlation_id_from(request.headers)
        standard.set_correlation_id(cid)
        request.state.cid = cid
        resp = await call_next(request)
        resp.headers[standard.HEADER] = cid
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    def fail(status: int, code: str, message: str, details=None, headers=None):
        return JSONResponse(status_code=status, content=standard.error_body(code, message, details), headers=headers)

    @app.exception_handler(HTTPException)
    async def http_err(request, exc):
        return fail(exc.status_code, {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict", 413: "too_large", 422: "unprocessable", 429: "rate_limited", 502: "upstream_failed"}.get(exc.status_code, "error"), str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def val_err(request, exc):
        return fail(400, "validation_error", "The request is not valid.", [{"field": ".".join(str(x) for x in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()])

    def db():
        with Session() as d:
            yield d

    def caller_for(audience: str, scope: str):
        def dep(authorization: str = Header(default="")) -> Caller:
            if not authorization.lower().startswith("bearer "):
                raise HTTPException(401, "A service token is required.")
            try:
                claims = verifiers[audience].verify(authorization[7:].strip(), require_service=True)
            except TokenError as exc:
                raise HTTPException(401, str(exc)) from exc
            c = Caller(claims)
            if scope not in c.scopes:
                raise HTTPException(403, f"The token does not carry the scope {scope}.")
            return c
        return dep

    def meter(d, c: Caller, service: str, meter_name: str, qty: int, unit: str, request: Request):
        d.add(UsageEvent(tenant_id=c.tenant, service=service, meter=meter_name, quantity=qty, unit=unit, client_id=c.client, request_id=request.state.cid))

    def audit(d, c: Caller, action: str, otype: str, oid: str, summary: str, request: Request):
        d.add(AuditLog(tenant_id=c.tenant, actor_id=c.client, action=action, object_type=otype, object_id=oid, request_id=request.state.cid, summary=summary[:300]))

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            with Session() as d:
                d.execute(select(1))
        except Exception:  # noqa: BLE001
            return fail(503, "not_ready", "The database is not reachable.")
        return {"status": "ready", "email": s.email_backend, "storage": s.storage_provider}

    # ---------------------------------------------------------------- email
    class EmailIn(BaseModel):
        to: list[str] = Field(min_length=1, max_length=50)
        subject: str = Field(min_length=1, max_length=200)
        text: str = Field(min_length=1, max_length=20000)
        html: str = Field(default="", max_length=100000)
        reply_to: str = Field(default="", max_length=200)

    @app.post("/v1/emails", status_code=201)
    def send_email(body: EmailIn, request: Request, c: Caller = Depends(caller_for("email", "email:send")), d=Depends(db),
                   idempotency_key: str = Header(default="", alias="Idempotency-Key")):
        bad = [a for a in [*body.to, *([body.reply_to] if body.reply_to else [])] if not EMAIL_RE.match(a)]
        if bad or "\n" in body.subject or "\r" in body.subject:
            raise HTTPException(422, "A recipient address or the subject is not valid.")
        key = idempotency_key.strip()[:120] or None
        if key:
            prev = d.scalar(select(EmailMessage).where(EmailMessage.tenant_id == c.tenant, EmailMessage.idem_key == key))
            if prev:
                return {"id": prev.id, "status": prev.status, "recipients": prev.recipients, "replayed": True}
        since = datetime.now(timezone.utc) - timedelta(days=1)
        sent_today = d.scalar(select(func.coalesce(func.sum(EmailMessage.recipients), 0)).where(EmailMessage.tenant_id == c.tenant, EmailMessage.created_at >= since, EmailMessage.status == "sent"))
        if sent_today + len(body.to) > s.email_daily_limit:
            raise HTTPException(429, f"The company's daily email limit ({s.email_daily_limit}) is reached. It resets on a rolling 24 hours.")
        row = EmailMessage(tenant_id=c.tenant, client_id=c.client, idem_key=key, recipients=len(body.to), to_addr=", ".join(body.to)[:1000], subject=body.subject)
        try:
            mail.send(body.to, body.subject, body.text, body.html, body.reply_to)
        except MailError as exc:
            row.status, row.error = "failed", str(exc)[:300]
        d.add(row)
        if row.status == "sent":
            meter(d, c, "email", "email.sent", len(body.to), "message", request)
        try:
            d.commit()
        except IntegrityError:  # the same Idempotency-Key arrived twice at once
            d.rollback()
            prev = d.scalar(select(EmailMessage).where(EmailMessage.tenant_id == c.tenant, EmailMessage.idem_key == key))
            return {"id": prev.id, "status": prev.status, "recipients": prev.recipients, "replayed": True}
        if row.status == "failed":
            raise HTTPException(502, row.error)
        return {"id": row.id, "status": row.status, "recipients": row.recipients}

    # ------------------------------------------------------------ documents
    def doc_out(x: Document) -> dict:
        return {"id": x.id, "name": x.name, "content_type": x.content_type, "size": x.size, "sha256": x.sha256, "reference": x.reference, "created_at": x.created_at.isoformat()}

    def own_doc(d, c: Caller, doc_id: str) -> Document:
        x = d.scalar(select(Document).where(Document.id == doc_id, Document.tenant_id == c.tenant, Document.deleted_at.is_(None)))
        if not x:
            raise HTTPException(404, "Document not found.")
        return x

    @app.post("/v1/documents", status_code=201)
    async def upload(request: Request, file: UploadFile = File(...), name: str = Form(default=""), reference: str = Form(default=""),
                     c: Caller = Depends(caller_for("document", "document:write")), d=Depends(db)):
        data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > s.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"The file is larger than {s.max_upload_mb} MB.")
        if not data:
            raise HTTPException(422, "The file is empty.")
        clean = NAME_RE.sub("_", (name or file.filename or "document").strip())[:150] or "document"
        x = Document(id=new_id(), tenant_id=c.tenant, client_id=c.client, name=clean, content_type=(file.content_type or "application/octet-stream")[:100], size=len(data),
                     sha256=hashlib.sha256(data).hexdigest(), storage_key="", reference=reference.strip()[:200])
        x.storage_key = f"{c.tenant}/document/{x.id}"
        try:
            store.put(x.storage_key, data, x.content_type)
        except StorageError as exc:
            raise HTTPException(502, "The file store did not accept the file. Try again later.") from exc
        d.add(x)
        meter(d, c, "document", "docs.stored", 1, "document", request)
        meter(d, c, "document", "docs.bytes_stored", len(data), "byte", request)
        audit(d, c, "document.create", "document", x.id, clean, request)
        d.commit()
        return doc_out(x)

    @app.get("/v1/documents")
    def list_docs(reference: str = "", limit: int = 50, c: Caller = Depends(caller_for("document", "document:read")), d=Depends(db)):
        q = select(Document).where(Document.tenant_id == c.tenant, Document.deleted_at.is_(None))
        if reference:
            q = q.where(Document.reference == reference)
        rows = d.scalars(q.order_by(Document.created_at.desc()).limit(max(1, min(limit, 200)))).all()
        return {"items": [doc_out(x) for x in rows]}

    @app.get("/v1/documents/{doc_id}")
    def meta(doc_id: str, c: Caller = Depends(caller_for("document", "document:read")), d=Depends(db)):
        return doc_out(own_doc(d, c, doc_id))

    def _content(x: Document) -> Response:
        try:
            data = store.get(x.storage_key)
        except StorageError as exc:
            raise HTTPException(502, "The file store could not return the file. Try again later.") from exc
        return Response(data, media_type=x.content_type, headers={"Content-Disposition": f'attachment; filename="{x.name}"'})

    @app.get("/v1/documents/{doc_id}/content")
    def content(doc_id: str, c: Caller = Depends(caller_for("document", "document:read")), d=Depends(db)):
        return _content(own_doc(d, c, doc_id))

    def _sig(doc_id: str, tenant: str, exp: int) -> str:
        return hmac.new((s.link_secret or "dev-link-secret").encode(), f"{doc_id}.{tenant}.{exp}".encode(), hashlib.sha256).hexdigest()

    @app.post("/v1/documents/{doc_id}/link")
    def link(doc_id: str, request: Request, c: Caller = Depends(caller_for("document", "document:read")), d=Depends(db)):
        x = own_doc(d, c, doc_id)
        exp = int(time.time()) + s.link_minutes * 60
        return {"path": f"/v1/links/{x.id}/{x.tenant_id}/{exp}/{_sig(x.id, x.tenant_id, exp)}", "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat()}

    @app.get("/v1/links/{doc_id}/{tenant}/{exp}/{sig}")
    def open_link(doc_id: str, tenant: str, exp: int, sig: str, d=Depends(db)):
        if exp < time.time() or not hmac.compare_digest(sig, _sig(doc_id, tenant, exp)):
            raise HTTPException(404, "Document not found.")
        x = d.scalar(select(Document).where(Document.id == doc_id, Document.tenant_id == tenant, Document.deleted_at.is_(None)))
        if not x:
            raise HTTPException(404, "Document not found.")
        return _content(x)

    @app.delete("/v1/documents/{doc_id}", status_code=204)
    def delete(doc_id: str, request: Request, c: Caller = Depends(caller_for("document", "document:write")), d=Depends(db)):
        x = own_doc(d, c, doc_id)
        try:
            store.delete(x.storage_key)
        except StorageError as exc:
            raise HTTPException(502, "The file store could not delete the file. Try again later.") from exc
        x.deleted_at = datetime.now(timezone.utc)
        audit(d, c, "document.delete", "document", x.id, x.name, request)
        d.commit()
        return Response(status_code=204)

    return app


def app_factory():  # uvicorn --factory app.main:app_factory
    return create_app()
