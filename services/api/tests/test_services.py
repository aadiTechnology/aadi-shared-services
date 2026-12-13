from conftest import auth


def test_health(env):
    assert env.client.get("/health").json() == {"status": "ok"}
    assert env.client.get("/ready").status_code == 200


def test_email_needs_a_valid_service_token(env):
    body = {"to": ["a@x.com"], "subject": "Hi", "text": "Hello"}
    assert env.client.post("/v1/emails", json=body).status_code == 401
    wrong_aud = env.idp.token("document", "email:send")
    assert env.client.post("/v1/emails", json=body, headers=auth(wrong_aud)).status_code == 401
    wrong_scope = env.idp.token("email", "document:read")
    assert env.client.post("/v1/emails", json=body, headers=auth(wrong_scope)).status_code == 403


def test_email_sent_and_idempotent(env):
    h = {**auth(env.idp.token("email", "email:send")), "Idempotency-Key": "k1"}
    body = {"to": ["a@x.com", "b@x.com"], "subject": "Leave approved", "text": "Your leave is approved."}
    r = env.client.post("/v1/emails", json=body, headers=h)
    assert r.status_code == 201 and r.json()["recipients"] == 2
    again = env.client.post("/v1/emails", json=body, headers=h)
    assert again.json()["replayed"] is True and again.json()["id"] == r.json()["id"]
    assert len(env.mail.outbox) == 1


def test_email_rejects_bad_input_and_header_injection(env):
    h = auth(env.idp.token("email", "email:send"))
    assert env.client.post("/v1/emails", json={"to": ["not-an-email"], "subject": "s", "text": "t"}, headers=h).status_code == 422
    assert env.client.post("/v1/emails", json={"to": ["a@x.com"], "subject": "s\nBcc: x@y.com", "text": "t"}, headers=h).status_code == 422
    assert env.client.post("/v1/emails", json={"to": [], "subject": "s", "text": "t"}, headers=h).json()["error"]["code"] == "validation_error"


def test_email_daily_limit_per_company(env):
    a = auth(env.idp.token("email", "email:send", tenant="t-a"))
    b = auth(env.idp.token("email", "email:send", tenant="t-b"))
    five = {"to": [f"p{i}@x.com" for i in range(5)], "subject": "s", "text": "t"}
    assert env.client.post("/v1/emails", json=five, headers=a).status_code == 201
    one = {"to": ["z@x.com"], "subject": "s", "text": "t"}
    r = env.client.post("/v1/emails", json=one, headers=a)
    assert r.status_code == 429 and "daily email limit" in r.json()["error"]["message"]
    assert env.client.post("/v1/emails", json=one, headers=b).status_code == 201  # another company is unaffected


def test_email_failure_is_reported_not_hidden(env):
    from app.mailer import MailError

    def boom(*a, **k):
        raise MailError("The mail server did not accept the message.")
    env.mail.send = boom
    r = env.client.post("/v1/emails", json={"to": ["a@x.com"], "subject": "s", "text": "t"}, headers=auth(env.idp.token("email", "email:send")))
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_failed"


def up(env, tenant="t-a", data=b"%PDF-1.4 hello", ref="payroll:2026-11:EMP-1"):
    h = auth(env.idp.token("document", "document:write document:read", tenant=tenant))
    r = env.client.post("/v1/documents", files={"file": ("slip.pdf", data, "application/pdf")}, data={"reference": ref}, headers=h)
    return r, h


def test_document_round_trip_and_storage_path(env):
    r, h = up(env)
    assert r.status_code == 201
    doc = r.json()
    assert (env.tmp / "files" / "t-a" / "document" / doc["id"]).exists()
    assert env.client.get(f"/v1/documents/{doc['id']}/content", headers=h).content == b"%PDF-1.4 hello"
    assert env.client.get("/v1/documents", params={"reference": "payroll:2026-11:EMP-1"}, headers=h).json()["items"][0]["id"] == doc["id"]


def test_document_tenant_isolation(env):
    r, _ = up(env, tenant="t-a")
    doc_id = r.json()["id"]
    other = auth(env.idp.token("document", "document:write document:read", tenant="t-b"))
    assert env.client.get(f"/v1/documents/{doc_id}", headers=other).status_code == 404
    assert env.client.get(f"/v1/documents/{doc_id}/content", headers=other).status_code == 404
    assert env.client.delete(f"/v1/documents/{doc_id}", headers=other).status_code == 404
    assert env.client.get("/v1/documents", headers=other).json()["items"] == []
    assert env.client.post(f"/v1/documents/{doc_id}/link", headers=other).status_code == 404


def test_document_scopes_and_limits(env):
    ro = auth(env.idp.token("document", "document:read"))
    assert env.client.post("/v1/documents", files={"file": ("a.txt", b"x", "text/plain")}, headers=ro).status_code == 403
    r, _ = up(env, data=b"x" * (1024 * 1024 + 1))
    assert r.status_code == 413
    r, _ = up(env, data=b"")
    assert r.status_code == 422


def test_signed_link_works_expires_and_cannot_be_forged(env, monkeypatch):
    r, h = up(env)
    doc = r.json()
    path = env.client.post(f"/v1/documents/{doc['id']}/link", headers=h).json()["path"]
    assert env.client.get(path).content == b"%PDF-1.4 hello"  # no token needed: the signature is the proof
    assert env.client.get(path[:-3] + "abc").status_code == 404
    tampered = path.replace("/t-a/", "/t-b/")
    assert env.client.get(tampered).status_code == 404
    import time as t
    real = t.time
    monkeypatch.setattr("app.main.time.time", lambda: real() + 3600)
    assert env.client.get(path).status_code == 404


def test_delete_removes_file_and_hides_it(env):
    r, h = up(env)
    doc = r.json()
    assert env.client.delete(f"/v1/documents/{doc['id']}", headers=h).status_code == 204
    assert env.client.get(f"/v1/documents/{doc['id']}", headers=h).status_code == 404
    assert not (env.tmp / "files" / "t-a" / "document" / doc["id"]).exists()


def test_unsafe_name_is_cleaned(env):
    h = auth(env.idp.token("document", "document:write"))
    r = env.client.post("/v1/documents", files={"file": ("x", b"d", "text/plain")}, data={"name": "../../etc/pass\"wd"}, headers=h)
    assert r.status_code == 201 and "/" not in r.json()["name"] and '"' not in r.json()["name"]
