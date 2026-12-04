"""Nightly check: compare ukrainealarm dateHistory for a day with the alerts built from webhooks.

Only reports differences (stored in meta 'last_reconcile'); it never changes alerts.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, timedelta

from ...backfill.date_history import SOURCE as DATE_HISTORY_SOURCE
from ...utils.db import insert_raw_event, set_meta, transaction
from ...utils.timeutil import norm_ts, now_str, parse_ts
from ..builder import _place
from .client import UkraineAlarmClient

logger = logging.getLogger(__name__)

MATCH_SECONDS = 120


def compare_day(conn: sqlite3.Connection, day: date, items: list) -> dict:
    day_start = f"{day.isoformat()} 00:00:00+00:00"
    day_end = f"{(day + timedelta(days=1)).isoformat()} 00:00:00+00:00"
    ours = conn.execute(
        """SELECT id, oblast, raion, hromada, alarm_type, started_at FROM alerts
           WHERE dataset='ukrainealarm' AND origin='webhook' AND started_at >= ? AND started_at < ?""",
        (day_start, day_end),
    ).fetchall()
    unmatched_ours = {row["id"]: row for row in ours}
    missing = []
    for item in items:
        started = norm_ts(item.get("startDate"))
        if not started or not (day_start <= started < day_end):
            continue
        place = _place(conn, "ukrainealarm", str(item["regionId"]))
        alarm_type = item.get("alertType") or "AIR"
        start = parse_ts(started)
        match = next(
            (row_id for row_id, row in unmatched_ours.items()
             if (row["oblast"], row["raion"], row["hromada"], row["alarm_type"])
             == (place["oblast"], place["raion"], place["hromada"], alarm_type)
             and abs((parse_ts(row["started_at"]) - start).total_seconds()) <= MATCH_SECONDS),
            None,
        )
        if match is None:
            missing.append({"regionId": item["regionId"], "startDate": started})
        else:
            del unmatched_ours[match]
    return {
        "date": day.isoformat(),
        "date_history": len(items),
        "webhook_alerts": len(ours),
        "missing_from_webhooks": len(missing),
        "only_in_webhooks": len(unmatched_ours),
        "missing_sample": missing[:20],
    }


def reconcile(conn: sqlite3.Connection, client: UkraineAlarmClient, day: date) -> dict:
    body, items = client.date_history(day)
    with transaction(conn):
        insert_raw_event(conn, DATE_HISTORY_SOURCE, body, external_ts=day.isoformat())
    result = compare_day(conn, day, items)
    result["checked_at"] = now_str()
    with transaction(conn):
        set_meta(conn, "last_reconcile", json.dumps(result, ensure_ascii=False))
    level = logging.WARNING if result["missing_from_webhooks"] or result["only_in_webhooks"] else logging.INFO
    logger.log(level, "Reconcile %s: %s", day, {k: v for k, v in result.items() if k != "missing_sample"})
    return result
