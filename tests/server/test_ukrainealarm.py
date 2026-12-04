import json
import time

import pytest

from server.backfill import webhooks_jsonl
from server.backfill.rebuild import rebuild
from server.parsers.builder import apply_ukrainealarm_event
from server.parsers.ukrainealarm.signature import SignatureError, load_public_key, verify

from .conftest import ua_event

# Region 14 in the docs examples; any known id works. 35 = Вінницька область / Жмеринський район.
REGION = 35


def alerts(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY started_at")]


def segments(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT alert_level, reason, started_at, finished_at FROM level_segments ORDER BY started_at, alert_level")]


# ------------------------------------------------------------------ signature


def test_signature_ok_and_rejections(pubkey_path, sign):
    key = load_public_key(pubkey_path.read_bytes())
    body = b'{"status":"Activate"}'
    verify(key, sign(body), body)

    with pytest.raises(SignatureError, match="mismatch"):
        verify(key, sign(body), body + b" ")
    with pytest.raises(SignatureError, match="too old"):
        verify(key, sign(body, ts=int(time.time()) - 301), body)
    with pytest.raises(SignatureError, match="missing"):
        verify(key, {}, body)
    headers = sign(body)
    headers["X-Webhook-Signature-Alg"] = "hmac-sha1"
    with pytest.raises(SignatureError, match="algorithm"):
        verify(key, headers, body)


# ------------------------------------------------------------------ interval logic (docs examples)


def test_docs_examples_multiple_levels_partial_and_last_deactivate(conn):
    y = ("Yellow", "UAV activity", "2026-09-07T11:42:00Z")
    r1 = ("Red", "Missile threat", "2026-09-07T11:55:00Z")
    r2 = ("Red", "Ballistic missile threat", "2026-09-07T12:05:00Z")

    assert apply_ukrainealarm_event(conn, ua_event(REGION, "2026-09-07T11:42:00Z", [y], level="Yellow")) == "opened"
    assert apply_ukrainealarm_event(conn, ua_event(REGION, "2026-09-07T11:55:00Z", [y, r1])) == "updated"
    # Example 1: another Red while Yellow + Red are active
    assert apply_ukrainealarm_event(conn, ua_event(REGION, "2026-09-07T12:05:00Z", [y, r1, r2])) == "updated"
    # Example 2: one reason deactivated, alert continues
    assert apply_ukrainealarm_event(
        conn, ua_event(REGION, "2026-09-07T12:18:00Z", [y, r2], status="DEACTIVATE", reason="Missile threat")
    ) == "updated"
    assert alerts(conn)[0]["finished_at"] is None
    # Example 3: last level deactivated
    assert apply_ukrainealarm_event(
        conn, ua_event(REGION, "2026-09-07T12:32:00Z", [], status="DEACTIVATE", level="Yellow")
    ) == "closed"

    [alert] = alerts(conn)
    assert alert["oblast"] == "Вінницька область" and alert["raion"] == "Жмеринський район"
    assert alert["level"] == "raion"
    assert alert["started_at"] == "2026-09-07 11:42:00+00:00"
    assert alert["finished_at"] == "2026-09-07 12:32:00+00:00"
    assert (alert["alert_level"], alert["alert_level_source"]) == ("red", "official")
    assert segments(conn) == [
        ("yellow", "UAV activity", "2026-09-07 11:42:00+00:00", "2026-09-07 12:32:00+00:00"),
        ("red", "Missile threat", "2026-09-07 11:55:00+00:00", "2026-09-07 12:18:00+00:00"),
        ("red", "Ballistic missile threat", "2026-09-07 12:05:00+00:00", "2026-09-07 12:32:00+00:00"),
    ]


def test_first_event_recovers_start_from_snapshot(conn):
    # Alert already running before our first webhook: start comes from activeAlertLevels[].createdAt
    event = ua_event(REGION, "2026-11-01T00:10:00Z", [("Red", "", "2026-10-31T23:50:00Z"), ("Red", "x", "2026-11-01T00:10:00Z")])
    apply_ukrainealarm_event(conn, event)
    assert alerts(conn)[0]["started_at"] == "2026-10-31 23:50:00+00:00"


def test_yellow_only_alert_and_unknown_deactivate_and_stale(conn):
    assert apply_ukrainealarm_event(conn, ua_event(REGION, "2026-11-02T10:00:00Z", [], status="DEACTIVATE")) == "ignored"
    apply_ukrainealarm_event(conn, ua_event(REGION, "2026-11-02T10:05:00Z", [("Yellow", "", "2026-11-02T10:05:00Z")]))
    assert apply_ukrainealarm_event(conn, ua_event(REGION, "2026-11-02T10:01:00Z", [])) == "stale"
    apply_ukrainealarm_event(conn, ua_event(REGION, "2026-11-02T10:20:00Z", [], status="DEACTIVATE"))
    [alert] = alerts(conn)
    assert alert["alert_level"] == "yellow"
    assert alert["finished_at"] == "2026-11-02 10:20:00+00:00"


def test_unknown_region_is_kept_but_has_no_place(conn):
    apply_ukrainealarm_event(conn, ua_event(999999, "2026-11-02T10:05:00Z", [("Red", "", "2026-11-02T10:05:00Z")]))
    [alert] = alerts(conn)
    assert alert["oblast"] == "" and alert["hromada"] == "#999999"


# ------------------------------------------------------------------ JSONL import


SAMPLE_LINES = [
    # From the user's log; out of order on purpose (line 2 is later than line 3).
    {"ts": 1793566101.379, "webhook_ts": "1793566101", "key_id": "ua-webhook-main", "ip": "18.185.79.239",
     "body": json.dumps(ua_event(35, "2026-11-01T20:48:19.0983988Z", [("Red", "", "2026-11-01T20:48:19.0989879Z")]))},
    {"key_id": "ua-webhook-main", "ip": "18.185.79.239", "ts": 1796394331.06, "webhook_ts": "1796394331",
     "body": json.dumps(ua_event(153, "2026-12-04T14:25:30.361294Z", [("Yellow", "", "2026-12-04T14:25:30.3613413Z")], level="Yellow"))},
    {"key_id": "ua-webhook-main", "ip": "18.193.224.150", "ts": 1796394164.078, "webhook_ts": "1796394162",
     "body": json.dumps(ua_event(153, "2026-12-04T14:22:41.8097595Z", [], status="DEACTIVATE", level="Yellow"))},
]


def write_jsonl(path, lines):
    path.write_text("\n".join(json.dumps(l) for l in lines) + "\nnot json\n")


def test_jsonl_import_sorts_dedupes_and_replays(conn, tmp_path):
    path = tmp_path / "webhooks.jsonl"
    write_jsonl(path, SAMPLE_LINES + [SAMPLE_LINES[0]])
    stats = webhooks_jsonl.import_file(conn, path)
    assert stats == {"lines": 5, "bad": 1, "added": 3, "duplicates": 1}

    # Re-import is a no-op
    assert webhooks_jsonl.import_file(conn, path)["added"] == 0

    result = rebuild(conn)
    # DEACTIVATE for 153 at 14:22 comes before its Activate at 14:25, so it is ignored, then 14:25 opens.
    assert result["webhooks"] == {"opened": 2, "ignored": 1}
    rows = alerts(conn)
    assert [(r["region_id"], r["started_at"], r["alert_level"]) for r in rows] == [
        ("35", "2026-11-01 20:48:19+00:00", "red"),
        ("153", "2026-12-04 14:25:30+00:00", "yellow"),
    ]
    raw = conn.execute("SELECT headers_json FROM raw_events ORDER BY external_ts LIMIT 1").fetchone()
    assert json.loads(raw["headers_json"])["key_id"] == "ua-webhook-main"


def test_rebuild_matches_live_ingestion(conn, tmp_path):
    events = [
        ua_event(REGION, "2026-11-05T10:00:00Z", [("Yellow", "", "2026-11-05T10:00:00Z")], level="Yellow"),
        ua_event(REGION, "2026-11-05T10:10:00Z", [("Yellow", "", "2026-11-05T10:00:00Z"), ("Red", "", "2026-11-05T10:10:00Z")]),
        ua_event(REGION, "2026-11-05T10:30:00Z", [], status="DEACTIVATE"),
    ]
    from server.parsers.ukrainealarm.events import ingest_webhook

    for event in events:
        ingest_webhook(conn, json.dumps(event))
    live = [(r["started_at"], r["finished_at"], r["alert_level"]) for r in alerts(conn)]
    rebuild(conn)
    assert [(r["started_at"], r["finished_at"], r["alert_level"]) for r in alerts(conn)] == live


def test_client_retries_after_429(monkeypatch):
    from server.parsers.ukrainealarm.client import UkraineAlarmClient

    class Resp:
        def __init__(self, code, text="[]", headers=None):
            self.status_code, self.text, self.headers = code, text, headers or {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

        def json(self):
            return json.loads(self.text)

    calls, slept = [], []
    responses = [Resp(429, headers={"Retry-After": "15"}), Resp(200, '[{"regionId": "4"}]')]
    client = UkraineAlarmClient("token", sleep=slept.append)
    monkeypatch.setattr(client.session, "request", lambda *a, **k: calls.append(k) or responses.pop(0))
    from datetime import date

    body, items = client.date_history(date(2026, 9, 20))
    assert items == [{"regionId": "4"}] and slept == [15]
    assert calls[0]["params"] == {"date": "20260920"}
