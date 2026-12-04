import base64
import json
import os
import time
from pathlib import Path

# Never pick up a developer's real .env in tests.
os.environ["ENV_FILE"] = "/nonexistent/.env"

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from server.utils.db import connect, transaction
from server.utils.regions import seed_ukrainealarm, sync_etryvoga

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def conn(tmp_path):
    c = connect(str(tmp_path / "test.sqlite3"))
    with transaction(c):
        seed_ukrainealarm(c)
        sync_etryvoga(c, json.loads((FIXTURES / "etryvoga_regions.json").read_text()))
    yield c
    c.close()


@pytest.fixture(scope="session")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def pubkey_path(tmp_path, rsa_key):
    path = tmp_path / "webhook-public.pem"
    path.write_bytes(
        rsa_key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    return path


@pytest.fixture
def sign(rsa_key):
    def _sign(body: bytes, ts=None) -> dict:
        ts = str(int(time.time()) if ts is None else ts)
        sig = rsa_key.sign(ts.encode() + b"." + body, padding.PKCS1v15(), hashes.SHA256())
        return {
            "X-Webhook-Signature": base64.b64encode(sig).decode(),
            "X-Webhook-Timestamp": ts,
            "X-Webhook-Key-Id": "test-key",
            "X-Webhook-Signature-Alg": "rsa-sha256",
        }

    return _sign


@pytest.fixture
def app(tmp_path, pubkey_path):
    from server.app import create_app

    return create_app({
        "DB_PATH": str(tmp_path / "app.sqlite3"),
        "UKRAINEALARM_WEBHOOK_PUBKEY_PATH": str(pubkey_path),
        "SCHEDULER_ENABLED": False,
        "TESTING": True,
    })


def ua_event(region_id, created_at, active, status="Activate", level="Red", reason="", alarm_type="AIR"):
    return {
        "status": status, "regionId": region_id, "alarmType": alarm_type, "createdAt": created_at,
        "alertLevel": level, "reason": reason,
        "activeAlertLevels": [{"alertLevel": l, "reason": r, "createdAt": c} for l, r, c in active],
    }
