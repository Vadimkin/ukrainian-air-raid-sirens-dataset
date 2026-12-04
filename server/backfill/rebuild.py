"""Recompute every derived alert from the imported CSV rows plus raw_events.

Kept as-is: origin csv_import (the Telegram-era CSVs have no raw events).
Rebuilt: webhook alerts, dateHistory gap alerts, eTryvoga alerts (event export + polls),
inferred levels, live state. Runs in one transaction, so live webhooks/polls wait for it.
"""

from __future__ import annotations

import json
import logging
import sqlite3

from ..parsers.builder import apply_etryvoga_item, apply_ukrainealarm_event
from ..utils.db import transaction
from . import date_history, infer_levels

logger = logging.getLogger(__name__)

DERIVED_ORIGINS = ("webhook", "date_history", "etryvoga_import", "etryvoga_poll")


def _replay_etryvoga(conn: sqlite3.Connection) -> dict:
    """Export events (time = event time) and poll observations (time = when polled), merged in time order."""
    rows = conn.execute(
        """SELECT id, source, body, received_at, external_ts FROM raw_events
           WHERE source IN ('etryvoga_csv_event', 'etryvoga_snapshot')"""
    ).fetchall()

    def key(row):
        when = row["external_ts"] if row["source"] == "etryvoga_csv_event" else row["received_at"]
        return (when or "", row["id"])

    actions: dict[str, int] = {}
    for row in sorted(rows, key=key):
        if row["source"] == "etryvoga_csv_event":
            action = apply_etryvoga_item(conn, json.loads(row["body"]), row["external_ts"], origin="etryvoga_import")
        else:
            action = apply_etryvoga_item(conn, json.loads(row["body"]), row["received_at"])
        actions[action] = actions.get(action, 0) + 1
    return actions


def rebuild(conn: sqlite3.Connection) -> dict:
    stats: dict = {}
    with transaction(conn):
        conn.execute(f"DELETE FROM alerts WHERE origin IN {DERIVED_ORIGINS}")
        conn.execute(
            "UPDATE alerts SET alert_level=NULL, alert_level_source=NULL "
            "WHERE dataset='ukrainealarm' AND alert_level_source='etryvoga'"
        )
        conn.execute("DELETE FROM region_state")

        webhook_actions: dict[str, int] = {}
        for row in conn.execute(
            "SELECT body FROM raw_events WHERE source='ukrainealarm_webhook' ORDER BY external_ts, id"
        ).fetchall():
            action = apply_ukrainealarm_event(conn, json.loads(row["body"]))
            webhook_actions[action] = webhook_actions.get(action, 0) + 1
        stats["webhooks"] = webhook_actions

        stats["date_history_alerts"] = date_history.build_gap_alerts(conn)
        stats["etryvoga"] = _replay_etryvoga(conn)
        stats["inferred_levels"] = infer_levels.infer(conn)
    logger.info("Rebuild: %s", stats)
    return stats
