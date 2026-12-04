"""Load the existing datasets/*_uk.csv files (history built by the Telegram parser).

Files written after alert levels were added also have alert_level / alert_level_source; they are kept.
Meant for a fresh database: rows are stored as origin=csv_import and are not rebuilt from raw events.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from ..utils.db import transaction
from ..utils.timeutil import norm_ts

DATASETS_DIR = Path(__file__).resolve().parents[2] / "datasets"


def import_official(conn: sqlite3.Connection, path: Path = DATASETS_DIR / "official_data_uk.csv") -> int:
    added = 0
    with open(path, newline="") as f, transaction(conn):
        for row in csv.DictReader(f):
            cur = conn.execute(
                """INSERT OR IGNORE INTO alerts
                   (dataset, oblast, raion, hromada, level, alarm_type, started_at, finished_at,
                    alert_level, alert_level_source, origin)
                   VALUES ('ukrainealarm', ?, ?, ?, ?, 'AIR', ?, ?, ?, ?, 'csv_import')""",
                (row["oblast"], row["raion"], row["hromada"], row["level"], norm_ts(row["started_at"]),
                 norm_ts(row["finished_at"]), row.get("alert_level") or None, row.get("alert_level_source") or None),
            )
            added += cur.rowcount
    return added


def import_volunteer(conn: sqlite3.Connection, path: Path = DATASETS_DIR / "volunteer_data_uk.csv") -> int:
    added = 0
    with open(path, newline="") as f, transaction(conn):
        for row in csv.DictReader(f):
            cur = conn.execute(
                """INSERT OR IGNORE INTO alerts
                   (dataset, oblast, level, alarm_type, started_at, finished_at, naive, alert_level, origin)
                   VALUES ('etryvoga', ?, 'oblast', 'AIR', ?, ?, ?, ?, 'csv_import')""",
                (row["region"], norm_ts(row["started_at"]), norm_ts(row["finished_at"]),
                 int(row["naive"] == "True"), row.get("alert_level") or None),
            )
            added += cur.rowcount
    return added
