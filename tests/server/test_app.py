import json
from server.utils.db import connect

from .conftest import ua_event


def test_webhook_endpoint_verifies_and_ingests(app, sign):
    client = app.test_client()
    body = json.dumps(ua_event(35, "2026-12-04T14:25:30.361294Z", [("Red", "", "2026-12-04T14:25:30.36Z")])).encode()

    assert client.post("/alerts/webhook/ukrainealarm", data=body).status_code == 401
    bad = sign(body)
    bad["X-Webhook-Signature"] = sign(b"other")["X-Webhook-Signature"]
    assert client.post("/alerts/webhook/ukrainealarm", data=body, headers=bad).status_code == 401

    resp = client.post("/alerts/webhook/ukrainealarm", data=body, headers=sign(body))
    assert resp.status_code == 200 and resp.json == {"status": "opened"}
    resp = client.post("/alerts/webhook/ukrainealarm", data=body, headers=sign(body))
    assert resp.json == {"status": "duplicate"}

    conn = connect(app.config["DB_PATH"])
    raw = conn.execute("SELECT sig_ok, headers_json FROM raw_events").fetchone()
    assert raw["sig_ok"] == 1 and json.loads(raw["headers_json"])["key_id"] == "test-key"


def test_health(app):
    resp = app.test_client().get("/alerts/health")
    assert resp.status_code == 200, resp.json
    assert resp.json["ok"] is True
    conn = connect(app.config["DB_PATH"])
    conn.execute("UPDATE meta SET value='2026-01-01 00:00:00+00:00' WHERE key='app_started_at'")
    resp = app.test_client().get("/alerts/health")
    assert resp.status_code == 503 and any("webhook" in p for p in resp.json["problems"])


def test_scheduler_runs_in_one_app_only(tmp_path, pubkey_path, monkeypatch):
    from server.app import create_app
    from server.parsers.etryvoga.client import EtryvogaClient

    monkeypatch.setattr(EtryvogaClient, "map_alerts", lambda self: {"districts": []})
    cfg = {"DB_PATH": str(tmp_path / "s.sqlite3"), "SCHEDULER_ENABLED": True,
           "ETRYVOGA_BASE_URL": "http://etryvoga.invalid"}
    first = create_app(cfg)
    second = create_app(cfg)
    try:
        assert first.extensions.get("alerts_scheduler") is not None
        assert [j.id for j in first.extensions["alerts_scheduler"].get_jobs()] == ["poll_etryvoga"]
        assert second.extensions.get("alerts_scheduler") is None
    finally:
        first.extensions["alerts_scheduler"].shutdown(wait=False)
