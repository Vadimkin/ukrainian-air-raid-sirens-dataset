"""Poll GET /api/v3/map/alerts and turn changes into alerts.

Every district/city entry carries its current status and the time of its latest change (statusAt):
- 'cancel' -> statusAt is when the alert ended
- 'siren'  -> statusAt is the latest SIREN event: the start, or a later red<->yellow switch
While we keep polling, an alert keeps the start of the first poll that saw it, so level switches
do not split it. When we were not polling (first start, downtime), a district already under alert
may report a level switch as statusAt; then the start is looked up in that district's recent
notifications (/api/v1/notification, last 10 events) and stored in the raw event as statusAt,
with startFrom='notifications', so a rebuild gives the same result.
Only entries that changed since the previous poll are stored (raw_events dedupes by content).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Optional

from ...utils.db import get_meta, insert_raw_event, set_meta, transaction
from ...utils.timeutil import norm_ts, now_str, now_utc, parse_ts
from ..builder import apply_etryvoga_item, etryvoga_items
from .client import EtryvogaClient

logger = logging.getLogger(__name__)

SOURCE = "etryvoga_snapshot"
STALE_AFTER_SECONDS = 120


def item_body(item: dict) -> str:
    keep = {k: item.get(k) for k in ("slug", "status", "statusAt", "alertLevel")}
    if item.get("startFrom"):
        keep["startFrom"] = item["startFrom"]
    return json.dumps(keep, sort_keys=True, ensure_ascii=False)


def episode_start(events: list, status_at: str) -> Optional[str]:
    """Earliest SIREN of the run after the latest CANCEL (events newest first or in any order).
    Returns None when it is not earlier than status_at."""
    current = parse_ts(status_at)
    start = None
    for event in sorted(events, key=lambda e: e.get("createdAt") or "", reverse=True):
        created = parse_ts(event.get("createdAt"))
        if created is None or created > current:
            continue
        kind = (event.get("type") or "").upper()
        if kind == "CANCEL":
            break
        if kind == "SIREN":
            start = created
    if start is None or start >= current:
        return None
    return str(start)


def _poll_was_stale(conn: sqlite3.Connection) -> bool:
    last = get_meta(conn, "last_poll_at")
    return last is None or (now_utc() - parse_ts(last)).total_seconds() > STALE_AFTER_SECONDS


def _has_open_alert(conn: sqlite3.Connection, slug: str) -> bool:
    row = conn.execute(
        "SELECT open_alert_id FROM region_state WHERE source='etryvoga' AND region_id=? AND alarm_type='AIR'", (slug,)
    ).fetchone()
    return bool(row and row["open_alert_id"])


def refine_starts(conn: sqlite3.Connection, client: EtryvogaClient, snapshot: dict) -> int:
    """After a gap in polling, replace statusAt of newly seen sirens with the episode start."""
    refined = 0
    for item in etryvoga_items(snapshot):
        if (item.get("status") or "").lower() != "siren" or _has_open_alert(conn, item["slug"]):
            continue
        try:
            events = client.notifications(item["slug"])
        except Exception as exc:  # keep statusAt; the alert is still recorded
            logger.warning("eTryvoga notifications for %s failed: %s", item["slug"], exc)
            continue
        start = episode_start(events if isinstance(events, list) else [], norm_ts(item["statusAt"]))
        if start:
            item["statusAt"] = start
            item["startFrom"] = "notifications"
            refined += 1
    return refined


def ingest_snapshot(conn: sqlite3.Connection, snapshot: dict, observed_at: Optional[str] = None) -> dict:
    observed_at = observed_at or now_str()
    counts: dict[str, int] = {}
    with transaction(conn):
        for item in etryvoga_items(snapshot):
            body = item_body(item)
            if insert_raw_event(conn, SOURCE, body, external_ts=norm_ts(item.get("statusAt")),
                                received_at=observed_at) is None:
                continue  # unchanged since an earlier poll
            action = apply_etryvoga_item(conn, json.loads(body), observed_at)
            counts[action] = counts.get(action, 0) + 1
        set_meta(conn, "last_poll_at", observed_at)
    return counts


def ensure_regions(conn: sqlite3.Connection, client: EtryvogaClient) -> None:
    """A fresh database has no eTryvoga slug -> place mapping yet; load it before the first poll."""
    if conn.execute("SELECT 1 FROM regions WHERE source='etryvoga' LIMIT 1").fetchone():
        return
    from ...utils.regions import sync_etryvoga

    with transaction(conn):
        count = sync_etryvoga(conn, client.regions())
    logger.info("Loaded %d eTryvoga regions", count)


def poll_once(conn: sqlite3.Connection, client: EtryvogaClient) -> dict:
    ensure_regions(conn, client)
    snapshot = client.map_alerts()
    refined = refine_starts(conn, client, snapshot) if _poll_was_stale(conn) else 0
    counts = ingest_snapshot(conn, snapshot)
    if refined:
        counts["start_from_notifications"] = refined
    if counts:
        logger.info("eTryvoga poll: %s", counts)
    return counts
