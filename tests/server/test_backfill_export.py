import csv
import json
from datetime import date
from pathlib import Path

from server.backfill import date_history, etryvoga_csv, import_csv, infer_levels
from server.backfill.rebuild import rebuild
from server.exporters.csv_export import OFFICIAL_FIELDS, _union, export_all, official_rows
from server.parsers.builder import apply_ukrainealarm_event, insert_alert
from server.utils.db import insert_raw_event, transaction

from .conftest import ua_event

REPO = Path(__file__).resolve().parents[2]


def sample_csv(src: Path, dst: Path, n=200):
    """First and last n rows of a real dataset file."""
    lines = src.read_bytes().decode().splitlines(keepends=True)
    dst.write_bytes("".join(lines[: n + 1] + lines[-n:]).encode())
    return lines[0], lines[1 : n + 1] + lines[-n:]


def test_export_reproduces_existing_rows_byte_for_byte(conn, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    expected = {}
    for name in ("official_data_uk.csv", "official_data_en.csv", "volunteer_data_uk.csv", "volunteer_data_en.csv"):
        expected[name] = sample_csv(REPO / "datasets" / name, src / name)
    import_csv.import_official(conn, src / "official_data_uk.csv")
    import_csv.import_volunteer(conn, src / "volunteer_data_uk.csv")
    export_all(conn, out)

    for name, (header, old_rows) in expected.items():
        text = (out / name).read_bytes().decode()
        new_lines = text.splitlines(keepends=True)
        assert new_lines[0].endswith("\r\n")
        # files from before alert levels existed get the new empty columns at the end
        extra = "," * (new_lines[0].count(",") - header.count(","))
        new_rows = {line for line in new_lines[1:]}
        for line in old_rows:
            assert line.replace("\r\n", extra + "\r\n") in new_rows, (name, line)
        assert len(new_lines) - 1 == len(set(old_rows))
    assert (out / "official_data_uk.csv").read_text().splitlines()[0] == ",".join(OFFICIAL_FIELDS)


def test_union_merges_overlaps_and_skips_open_groups():
    rows = [
        ("2026-12-01 10:00:00+00:00", "2026-12-01 10:30:00+00:00", "yellow"),
        ("2026-12-01 10:20:00+00:00", "2026-12-01 11:00:00+00:00", "red"),
        ("2026-12-01 12:00:00+00:00", "2026-12-01 12:10:00+00:00", None),
        ("2026-12-01 13:00:00+00:00", None, "red"),
        ("2026-12-01 13:30:00+00:00", "2026-12-01 13:40:00+00:00", "yellow"),
    ]
    assert list(_union(rows)) == [
        ("2026-12-01 10:00:00+00:00", "2026-12-01 11:00:00+00:00", "red"),
        ("2026-12-01 12:00:00+00:00", "2026-12-01 12:10:00+00:00", None),
    ]


def _official_csv(path: Path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["oblast", "raion", "hromada", "level", "started_at", "finished_at", "source"])
        w.writerows(rows)


def test_gap_from_date_history_with_boundaries_and_inferred_levels(conn, tmp_path):
    # Old CSV ends with an alert in Жмеринський район (id 35) at 2026-09-07 05:12:16
    _official_csv(tmp_path / "o.csv", [
        ["Вінницька область", "Жмеринський район", "", "raion", "2026-09-07 05:12:16+00:00", "2026-09-07 05:38:04+00:00", "official"],
    ])
    import_csv.import_official(conn, tmp_path / "o.csv")

    day_items = [
        # same alert as the CSV's last row (40 s later) -> dropped as duplicate
        {"regionId": "35", "startDate": "2026-09-07T05:12:56Z", "endDate": "2026-09-07T05:38:04Z", "alertType": "AIR"},
        # gap alert -> kept, level inferred from eTryvoga
        {"regionId": "35", "startDate": "2026-09-20T08:00:00Z", "endDate": "2026-09-20T08:45:00Z", "alertType": "AIR"},
        # after the first webhook -> left to webhooks
        {"regionId": "35", "startDate": "2026-11-01T21:00:00Z", "endDate": "2026-11-01T21:30:00Z", "alertType": "AIR"},
    ]
    date_history.store_day(conn, date(2026, 9, 7), json.dumps(day_items))
    with transaction(conn):
        insert_raw_event(conn, "ukrainealarm_webhook",
                         json.dumps(ua_event(31, "2026-11-01T20:48:19Z", [("Red", "", "2026-11-01T20:48:19Z")])),
                         external_ts="2026-11-01 20:48:19+00:00")
        insert_alert(conn, dataset="etryvoga", region_id="ZHMERYNSKYI-DSTR", oblast="Вінницька область",
                     raion="Жмеринський район", level="raion", started_at="2026-09-20 08:01:30+00:00",
                     finished_at="2026-09-20 08:40:00+00:00", alert_level="red", alert_level_source="etryvoga",
                     origin="csv_import")

    stats = rebuild(conn)
    assert stats["date_history_alerts"] == 1
    assert stats["inferred_levels"] == {"candidates": 1, "filled": 1}
    gap = conn.execute("SELECT * FROM alerts WHERE origin='date_history'").fetchone()
    assert (gap["started_at"], gap["alert_level"], gap["alert_level_source"]) == (
        "2026-09-20 08:00:00+00:00", "red", "etryvoga")


def test_validate_inference_on_webhook_period(conn):
    apply_ukrainealarm_event(conn, ua_event(35, "2026-11-10T08:00:00Z", [("Yellow", "", "2026-11-10T08:00:00Z")]))
    apply_ukrainealarm_event(conn, ua_event(35, "2026-11-10T08:30:00Z", [], status="DEACTIVATE"))
    with transaction(conn):
        insert_alert(conn, dataset="etryvoga", oblast="Вінницька область", raion="Жмеринський район", level="raion",
                     started_at="2026-11-10 08:02:00+00:00", finished_at="2026-11-10 08:31:00+00:00",
                     alert_level="yellow", origin="etryvoga_poll")
    stats = infer_levels.validate(conn, "2026-11-01 00:00:00+00:00", "2026-12-01 00:00:00+00:00")
    assert (stats["official"], stats["matched"], stats["agree"], stats["agreement_pct"]) == (1, 1, 1, 100.0)


def test_etryvoga_event_export_import(conn, tmp_path):
    with transaction(conn):
        for start in ("2026-09-05 20:00:00+00:00", "2026-09-06 10:00:00+00:00"):
            conn.execute("INSERT INTO alerts (dataset, oblast, level, started_at, finished_at, origin) "
                         "VALUES ('etryvoga', 'Харківська область', 'oblast', ?, ?, 'csv_import')", (start, start))
    header = ("id,created_at_utc,sent_at_utc,type,alert_level,source,area_level,oblast,oblast_en,raion,raion_en,"
              "city,city_en,city_district,city_district_en,area_slug")

    def row(i, at, kind, level, slug, area="raion", raion="Харківський район", city="", cd=""):
        return f"{i},{at},{at},{kind},{level},ajax,{area},Харківська обл.,Kharkiv Oblast,{raion},x,{city},x,{cd},x,{slug}"

    path = tmp_path / "etr.csv"
    path.write_text("\n".join([
        header,
        # out of order on purpose
        row(3, "2026-09-05T21:20:00.000Z", "siren", "red", "KHARKIVSKYI-DSTR"),
        row(1, "2026-09-05T21:09:11.673Z", "siren", "yellow", "KHARKIVSKYI-DSTR"),
        row(4, "2026-09-05T21:40:30.900Z", "cancel", "", "KHARKIVSKYI-DSTR"),
        row(2, "2026-09-05T21:10:00.000Z", "siren", "yellow", "CHUHUIVSKYI-DSTR", raion="Чугуївський район"),
        row(5, "2026-09-05T21:50:00.000Z", "cancel", "", "CHUHUIVSKYI-DSTR", raion="Чугуївський район"),
        row(6, "2026-09-05T22:00:00.000Z", "cancel", "", "NEW-CDS", area="city_district", raion="Харківський район",
            city="Харків", cd="Новий"),
    ]) + "\n")
    stats = etryvoga_csv.import_file(conn, path)
    assert (stats["added"], stats["replaced_telegram_rows"], stats["new_regions"]) == (6, 1, ["NEW-CDS"])
    assert etryvoga_csv.import_file(conn, path)["duplicates"] == 6

    rebuild(conn)
    got = [tuple(r) for r in conn.execute(
        "SELECT raion, started_at, finished_at, alert_level, origin FROM alerts "
        "WHERE origin='etryvoga_import' ORDER BY started_at")]
    assert got == [
        ("Харківський район", "2026-09-05 21:09:11+00:00", "2026-09-05 21:40:30+00:00", "red", "etryvoga_import"),
        ("Чугуївський район", "2026-09-05 21:10:00+00:00", "2026-09-05 21:50:00+00:00", "yellow", "etryvoga_import"),
    ]
    from server.exporters.csv_export import volunteer_rows

    assert [(r["region"], r["started_at"], r["finished_at"], r["alert_level"]) for r in volunteer_rows(conn)] == [
        ("Харківська область", "2026-09-05 20:00:00+00:00", "2026-09-05 20:00:00+00:00", ""),
        ("Харківська область", "2026-09-05 21:09:11+00:00", "2026-09-05 21:50:00+00:00", "red"),
    ]


def test_official_export_skips_test_region_and_crimea(conn):
    with transaction(conn):
        for oblast in ("Тестовий регіон", "Автономна Республіка Крим", "Київська область"):
            insert_alert(conn, dataset="ukrainealarm", oblast=oblast, level="oblast", origin="webhook",
                         started_at="2026-12-04 10:00:00+00:00", finished_at="2026-12-04 11:00:00+00:00")
    assert [row["oblast"] for row in official_rows(conn)] == ["Київська область"]
