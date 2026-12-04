"""ukrainealarm GET /api/v3/alerts/dateHistory: official alerts for the gap between the old CSV
(ends 2026-09-07) and the first webhook (2026-11-01). It has no Yellow/Red level."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import date, timedelta
from typing import Callable, Optional

from ..parsers.builder import _place, insert_alert
from ..parsers.ukrainealarm.client import UkraineAlarmClient
from ..utils.db import insert_raw_event, transaction
from ..utils.timeutil import norm_ts, parse_ts

logger = logging.getLogger(__name__)

SOURCE = "ukrainealarm_date_history"
DEDUPE_SECONDS = 60


def fetch_range(
    conn: sqlite3.Connection,
    client: UkraineAlarmClient,
    start: date,
    end: date,
    sleep_seconds: int = 60,
    sleep: Callable[[float], None] = time.sleep,
) -> list[date]:
    """Fetch every day in [start, end]. Days already stored are skipped, so it can be resumed."""
    fetched: list[date] = []
    day = start
    first = True
    while day <= end:
        key = day.isoformat()
        if conn.execute("SELECT 1 FROM raw_events WHERE source=? AND external_ts=?", (SOURCE, key)).fetchone():
            logger.info("dateHistory %s already stored, skipping", key)
        else:
            if not first:
                sleep(sleep_seconds)
            first = False
            body, items = client.date_history(day)
            with transaction(conn):
                insert_raw_event(conn, SOURCE, body, external_ts=key)
            logger.info("dateHistory %s: %d alerts", key, len(items))
            fetched.append(day)
        day += timedelta(days=1)
    return fetched


def store_day(conn: sqlite3.Connection, day: date, body: str) -> None:
    with transaction(conn):
        insert_raw_event(conn, SOURCE, body, external_ts=day.isoformat())


def latest_days(conn: sqlite3.Connection, start: Optional[str] = None, end: Optional[str] = None):
    """Newest stored body per day: [(day, items)]."""
    rows = conn.execute(
        f"""SELECT external_ts, body FROM raw_events WHERE id IN (
              SELECT MAX(id) FROM raw_events WHERE source=? GROUP BY external_ts)
            {"AND external_ts >= ?" if start else ""} {"AND external_ts <= ?" if end else ""}
            ORDER BY external_ts""",
        [SOURCE] + [x for x in (start, end) if x],
    ).fetchall()
    return [(row["external_ts"], json.loads(row["body"])) for row in rows]


def gap_bounds(conn: sqlite3.Connection) -> tuple[Optional[str], Optional[str]]:
    """(last started_at in the imported official CSV, first webhook createdAt)."""
    csv_cutoff = conn.execute(
        "SELECT MAX(started_at) AS v FROM alerts WHERE dataset='ukrainealarm' AND origin='csv_import'"
    ).fetchone()["v"]
    first_webhook = conn.execute(
        "SELECT MIN(external_ts) AS v FROM raw_events WHERE source='ukrainealarm_webhook'"
    ).fetchone()["v"]
    return csv_cutoff, first_webhook


def _has_close_duplicate(conn, place: dict, alarm_type: str, started_at: str) -> bool:
    start = parse_ts(started_at)
    lo, hi = start - timedelta(seconds=DEDUPE_SECONDS), start + timedelta(seconds=DEDUPE_SECONDS)
    return conn.execute(
        """SELECT 1 FROM alerts WHERE dataset='ukrainealarm' AND oblast=? AND raion=? AND hromada=?
           AND alarm_type=? AND started_at BETWEEN ? AND ? LIMIT 1""",
        (place["oblast"], place["raion"], place["hromada"], alarm_type, str(lo), str(hi)),
    ).fetchone() is not None


def build_gap_alerts(conn: sqlite3.Connection) -> int:
    """Create origin=date_history alerts that start after the CSV and before the first webhook."""
    csv_cutoff, first_webhook = gap_bounds(conn)
    added = 0
    for _day, items in latest_days(conn):
        for item in items:
            started = norm_ts(item.get("startDate"))
            if not started:
                continue
            if csv_cutoff and started <= csv_cutoff:
                continue
            if first_webhook and started >= first_webhook:
                continue
            finished = None if item.get("isContinue") else norm_ts(item.get("endDate"))
            alarm_type = item.get("alertType") or "AIR"
            place = _place(conn, "ukrainealarm", str(item["regionId"]))
            if _has_close_duplicate(conn, place, alarm_type, started):
                continue
            insert_alert(
                conn, dataset="ukrainealarm", region_id=str(item["regionId"]), alarm_type=alarm_type,
                started_at=started, finished_at=finished, origin="date_history", **place,
            )
            added += 1
    return added
