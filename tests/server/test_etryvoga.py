import copy
import json

from server.backfill.rebuild import rebuild
from server.parsers.etryvoga.poller import ingest_snapshot

from .conftest import FIXTURES


def snapshot(*items):
    return {"updatedAt": "2026-12-04T15:00:00.000Z", "districts": list(items)}


def item(slug, status, at, level=None):
    return {"slug": slug, "title": slug, "titleEn": slug, "status": status, "statusAt": at, "alertLevel": level}


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM alerts WHERE dataset='etryvoga' ORDER BY started_at, raion")]


def test_real_snapshot_maps_every_region(conn):
    data = json.loads((FIXTURES / "etryvoga_map.json").read_text())
    counts = ingest_snapshot(conn, data, observed_at="2026-12-04 15:00:00+00:00")
    sirens = sum(1 for d in data["districts"] if d["status"] == "siren")
    assert counts["opened"] == sirens
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE oblast=''").fetchone()[0] == 0
    # Same snapshot again: nothing new is stored or applied
    assert ingest_snapshot(conn, copy.deepcopy(data), observed_at="2026-12-04 15:00:30+00:00") == {}


def test_open_level_change_and_close_use_status_at(conn):
    d = "KHARKIVSKYI-DSTR"
    ingest_snapshot(conn, snapshot(item(d, "cancel", "2026-12-04T10:00:00.000Z")), "2026-12-04 12:00:00+00:00")
    assert rows(conn) == []

    ingest_snapshot(conn, snapshot(item(d, "siren", "2026-12-04T12:00:10.123Z", "yellow")), "2026-12-04 12:00:30+00:00")
    ingest_snapshot(conn, snapshot(item(d, "siren", "2026-12-04T12:05:00.000Z", "red")), "2026-12-04 12:05:30+00:00")
    ingest_snapshot(conn, snapshot(item(d, "cancel", "2026-12-04T12:40:01.000Z")), "2026-12-04 12:40:30+00:00")

    [alert] = rows(conn)
    assert (alert["oblast"], alert["raion"], alert["level"]) == ("Харківська область", "Харківський район", "raion")
    assert alert["started_at"] == "2026-12-04 12:00:10+00:00"
    assert alert["finished_at"] == "2026-12-04 12:40:01+00:00"  # from statusAt, not poll time
    assert alert["alert_level"] == "red"
    assert alert["naive"] == 0
    segs = conn.execute("SELECT alert_level, started_at, finished_at FROM level_segments ORDER BY id").fetchall()
    assert [tuple(s) for s in segs] == [
        ("yellow", "2026-12-04 12:00:10+00:00", "2026-12-04 12:05:00+00:00"),
        ("red", "2026-12-04 12:05:00+00:00", "2026-12-04 12:40:01+00:00"),
    ]

    live = rows(conn)
    rebuild(conn)
    assert rows(conn) == [{**r, "id": rows(conn)[0]["id"]} for r in live]


def test_kyiv_city_slug(conn):
    ingest_snapshot(conn, snapshot(item("KIYEW", "siren", "2026-12-04T12:00:00Z", "red")), "2026-12-04 12:00:30+00:00")
    [alert] = rows(conn)
    assert (alert["oblast"], alert["level"]) == ("Київ", "oblast")


def test_episode_start_from_notifications():
    from server.parsers.etryvoga.poller import episode_start

    # SUMSKYI-DSTR example: red at 11:42, yellow switch at 13:18 (= map statusAt)
    events = [
        {"type": "SIREN", "createdAt": "2026-12-04T13:18:53.824Z", "alertLevel": "yellow"},
        {"type": "EXPLOSION", "createdAt": "2026-12-04T13:13:21.027Z"},
        {"type": "SIREN", "createdAt": "2026-12-04T11:42:58.851Z", "alertLevel": "red"},
        {"type": "CANCEL", "createdAt": "2026-12-04T11:14:38.556Z"},
        {"type": "SIREN", "createdAt": "2026-12-04T10:00:00.000Z", "alertLevel": "red"},
    ]
    assert episode_start(events, "2026-12-04 13:18:53+00:00") == "2026-12-04 11:42:58+00:00"
    assert episode_start(events[:1], "2026-12-04 13:18:53+00:00") is None


def test_poll_after_gap_uses_episode_start_and_loads_regions(tmp_path):
    from server.parsers.etryvoga.poller import poll_once
    from server.utils.db import connect

    class FakeClient:
        def regions(self):
            return json.loads((FIXTURES / "etryvoga_regions.json").read_text())

        def map_alerts(self):
            return snapshot(item("SUMSKYI-DSTR", "siren", "2026-12-04T13:18:53.824Z", "yellow"))

        def notifications(self, slug):
            return [
                {"type": "SIREN", "createdAt": "2026-12-04T13:18:53.824Z", "alertLevel": "yellow"},
                {"type": "SIREN", "createdAt": "2026-12-04T11:42:58.851Z", "alertLevel": "red"},
                {"type": "CANCEL", "createdAt": "2026-12-04T11:14:38.556Z"},
            ]

    c = connect(str(tmp_path / "fresh.sqlite3"))
    counts = poll_once(c, FakeClient())
    assert counts == {"opened": 1, "start_from_notifications": 1}
    [alert] = rows(c)
    assert (alert["oblast"], alert["started_at"]) == ("Сумська область", "2026-12-04 11:42:58+00:00")
    # Next poll (no gap, no lookup) sees the map's own statusAt once: same alert, start kept
    assert poll_once(c, FakeClient()) == {"unchanged": 1}
    assert poll_once(c, FakeClient()) == {}
    assert rows(c)[0]["started_at"] == "2026-12-04 11:42:58+00:00"
