"""Write datasets/{official,volunteer}_data_{uk,en}.csv from the database.

Only finished air-raid (AIR) alerts are written, sorted by start time then place, without duplicates.
Lines end with \\r\\n like the existing files (csv module default).
"""

from __future__ import annotations

import csv
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Iterable

from ..utils.names import to_en

OFFICIAL_FIELDS = ["oblast", "raion", "hromada", "level", "started_at", "finished_at", "source",
                   "alert_level", "alert_level_source"]
VOLUNTEER_FIELDS = ["region", "started_at", "finished_at", "naive", "alert_level"]

# Not listed in the volunteer dataset (permanent alert, see datasets/README.md).
VOLUNTEER_EXCLUDED = {"", "Крим"}
# ukrainealarm's test region (id 0) and Crimea (id 9999, permanent alert) are not in the official dataset.
OFFICIAL_EXCLUDED = {"", "Тестовий регіон", "Автономна Республіка Крим"}

LEVEL_RANK = {None: 0, "yellow": 1, "red": 2}


def official_rows(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT DISTINCT oblast, raion, hromada, level, started_at, finished_at, alert_level, alert_level_source
           FROM alerts
           WHERE dataset='ukrainealarm' AND alarm_type='AIR' AND finished_at IS NOT NULL
           ORDER BY started_at, oblast, raion, hromada, finished_at"""
    ).fetchall()
    rows = [row for row in rows if row["oblast"] not in OFFICIAL_EXCLUDED]
    return [
        {**dict(row), "source": "official", "alert_level": row["alert_level"] or "",
         "alert_level_source": row["alert_level_source"] or ""}
        for row in rows
    ]


def _union(intervals: list[tuple]) -> Iterable[tuple]:
    """Merge overlapping (start, end|None, level) intervals into (start, end, max level).
    end=None means still active; a group containing an active interval is not finished, so it is skipped."""
    group = None  # [start, end, level, is_open]
    for start, end, level in sorted(intervals, key=lambda i: i[0]):
        if group and (group[3] or start <= group[1]):
            if end is None:
                group[3] = True
            elif not group[3]:
                group[1] = max(group[1], end)
            if LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(group[2], 0):
                group[2] = level
            continue
        if group and not group[3]:
            yield tuple(group[:3])
        group = [start, end, level, end is None]
    if group and not group[3]:
        yield tuple(group[:3])


def volunteer_rows(conn: sqlite3.Connection) -> list[dict]:
    """Oblast level. Telegram-era rows are kept as they are; eTryvoga district/city alerts are merged
    per oblast: the oblast is under alert while any of its districts is."""
    out: dict[tuple, dict] = {}
    for row in conn.execute(
        """SELECT oblast, started_at, finished_at, naive, alert_level FROM alerts
           WHERE dataset='etryvoga' AND origin='csv_import' AND alarm_type='AIR' AND finished_at IS NOT NULL"""
    ):
        if row["oblast"] in VOLUNTEER_EXCLUDED:
            continue
        key = (row["started_at"], row["oblast"], row["finished_at"])
        out[key] = {"region": row["oblast"], "started_at": row["started_at"], "finished_at": row["finished_at"],
                    "naive": str(bool(row["naive"])), "alert_level": row["alert_level"] or ""}

    per_oblast: dict[str, list] = {}
    for row in conn.execute(
        """SELECT oblast, started_at, finished_at, alert_level FROM alerts
           WHERE dataset='etryvoga' AND origin IN ('etryvoga_import', 'etryvoga_poll') AND alarm_type='AIR'"""
    ):
        if row["oblast"] in VOLUNTEER_EXCLUDED:
            continue
        per_oblast.setdefault(row["oblast"], []).append((row["started_at"], row["finished_at"], row["alert_level"]))
    for oblast, intervals in per_oblast.items():
        for start, end, level in _union(intervals):
            out[(start, oblast, end)] = {"region": oblast, "started_at": start, "finished_at": end,
                                         "naive": "False", "alert_level": level or ""}
    return [out[key] for key in sorted(out, key=lambda k: (k[0], k[1], k[2]))]


def _translate(rows: list[dict], fields: Iterable[str]) -> list[dict]:
    return [{**row, **{f: to_en(row[f]) for f in fields}} for row in rows]


def _write(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def export_all(conn: sqlite3.Connection, datasets_dir: Path) -> dict:
    official = official_rows(conn)
    volunteer = volunteer_rows(conn)
    _write(datasets_dir / "official_data_uk.csv", OFFICIAL_FIELDS, official)
    _write(datasets_dir / "official_data_en.csv", OFFICIAL_FIELDS, _translate(official, ("oblast", "raion", "hromada")))
    _write(datasets_dir / "volunteer_data_uk.csv", VOLUNTEER_FIELDS, volunteer)
    _write(datasets_dir / "volunteer_data_en.csv", VOLUNTEER_FIELDS, _translate(volunteer, ("region",)))
    return {"official_rows": len(official), "volunteer_rows": len(volunteer)}
