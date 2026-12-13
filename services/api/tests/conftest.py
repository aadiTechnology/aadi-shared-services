import json
import sys
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config as cfg  # noqa: E402
from app.main import create_app  # noqa: E402
from app.storage import LocalStorage  # noqa: E402

ISSUER = "https://id.test"


class Idp:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def jwks(self):
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        jwk.update(kid="k1", use="sig", alg="RS256")
        return {"keys": [jwk]}

    def token(self, aud, scope, tenant="t-a", client="employees-svc"):
        now = int(time.time())
        return jwt.encode({"iss": ISSUER, "iat": now, "exp": now + 300, "sub": client, "client_id": client, "aud": aud, "scope": scope, "tenant_id": tenant},
                          self.key, algorithm="RS256", headers={"kid": "k1", "typ": "at+jwt"})


@pytest.fixture()
def env(tmp_path):
    idp = Idp()
    s = cfg.Settings(database_url=f"sqlite:///{tmp_path/'t.db'}", identity_issuer_url=ISSUER, email_backend="memory", email_daily_limit=5, max_upload_mb=1,
                     local_storage_dir=str(tmp_path / "files"), link_secret="x" * 20)
    app = create_app(s, fetch=lambda url: idp.jwks(), storage=LocalStorage(str(tmp_path / "files")))
    return type("Env", (), {"idp": idp, "app": app, "client": TestClient(app), "mail": app.state.mail, "store": app.state.store, "tmp": tmp_path})


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}
