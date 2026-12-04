"""Import an eTryvoga event export (e.g. preprocessed/etryvoga-sirens-2026-09-06_2026-12-03.csv).

Columns: id, created_at_utc, sent_at_utc, type (siren|cancel), alert_level (red|yellow|''), source,
area_level (raion|city|oblast|city_district), oblast, oblast_en, raion, raion_en, city, city_en,
city_district, city_district_en, area_slug.

Each row is one event for one area, the same shape as an entry of GET /api/v3/map/alerts
(status + statusAt + alertLevel), so it is stored as an `etryvoga_csv_event` raw event and replayed
through the same state machine as the poller (`rebuild` merges both sources in time order).
A siren after a siren is a level change (red<->yellow) inside the same alert.

Telegram-era volunteer rows (origin csv_import) that start at or after the first event in the file
are removed: from that moment the volunteer dataset comes from eTryvoga.
Importing a newer export later is safe: events are deduplicated by their eTryvoga id.
"""

from __future__ import annotations

import csv
import json
import logging
import sqlite3
from pathlib import Path

from ..utils.db import insert_raw_event, transaction
from ..utils.regions import etryvoga_oblast_name
from ..utils.timeutil import norm_ts
from .webhooks_jsonl import _precise

logger = logging.getLogger(__name__)

SOURCE = "etryvoga_csv_event"
REQUIRED = {"id", "created_at_utc", "type", "alert_level", "area_level", "oblast", "raion", "city", "area_slug"}
LEVELS = {"raion": "raion", "city": "city", "oblast": "oblast", "city_district": "city"}


def _register_unknown_region(conn: sqlite3.Connection, row: dict) -> bool:
    slug = row["area_slug"]
    if conn.execute("SELECT 1 FROM regions WHERE source='etryvoga' AND region_id=?", (slug,)).fetchone():
        return False
    oblast = etryvoga_oblast_name(row["oblast"])
    level = LEVELS.get(row["area_level"], "city")
    name = row.get("city_district") or row["city"] or row["raion"] or oblast
    hromada = row["city"] if level == "city" else ""
    from ..utils.names import to_en

    conn.execute(
        """INSERT INTO regions (source, region_id, region_type, parent_id, name_uk, name_en, oblast, raion, hromada, level)
           VALUES ('etryvoga', ?, ?, NULL, ?, ?, ?, ?, ?, ?)""",
        (slug, row["area_level"], name, to_en(name), oblast, row["raion"] if level != "oblast" else "", hromada, level),
    )
    return True


def import_file(conn: sqlite3.Connection, path: Path) -> dict:
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Columns {sorted(missing)} missing in {path.name}: {reader.fieldnames}")
        rows = list(reader)

    stats = {"rows": len(rows), "added": 0, "duplicates": 0, "skipped": 0, "new_regions": [],
             "replaced_telegram_rows": 0}
    rows.sort(key=lambda r: (_precise(r["created_at_utc"]), int(r["id"])))
    first_event = None
    with transaction(conn):
        for row in rows:
            status = row["type"].strip().lower()
            if status not in ("siren", "cancel") or not row["area_slug"]:
                stats["skipped"] += 1
                continue
            if _register_unknown_region(conn, row):
                stats["new_regions"].append(row["area_slug"])
            created = norm_ts(row["created_at_utc"])
            body = json.dumps({
                "id": row["id"], "slug": row["area_slug"], "status": status, "statusAt": row["created_at_utc"],
                "alertLevel": row["alert_level"] or None,
            }, sort_keys=True, ensure_ascii=False)
            if insert_raw_event(conn, SOURCE, body, external_ts=created, received_at=created) is None:
                stats["duplicates"] += 1
            else:
                stats["added"] += 1
            first_event = first_event or created
        if first_event:
            stats["replaced_telegram_rows"] = conn.execute(
                "DELETE FROM alerts WHERE dataset='etryvoga' AND origin='csv_import' AND started_at >= ?",
                (first_event,),
            ).rowcount
    stats["first_event"] = first_event
    stats["last_event"] = norm_ts(rows[-1]["created_at_utc"]) if rows else None
    if stats["new_regions"]:
        logger.info("Registered eTryvoga regions from the CSV: %s", stats["new_regions"])
    return stats
