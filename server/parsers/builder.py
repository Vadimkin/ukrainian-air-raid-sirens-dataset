"""Turn source events into alert intervals.

The same functions are used for live ingestion and for `flask rebuild`, so a replay of raw_events
always produces exactly what live ingestion produced.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Iterable, Optional

from ..utils import regions
from ..utils.timeutil import norm_ts

logger = logging.getLogger(__name__)

LEVEL_RANK = {None: 0, "": 0, "yellow": 1, "red": 2}


def max_level(*levels: Optional[str]) -> Optional[str]:
    best = None
    for level in levels:
        if LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(best, 0):
            best = level
    return best


def _norm_level(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip().lower()
    return value if value in ("yellow", "red") else None


# ---------------------------------------------------------------- shared helpers


def _place(conn: sqlite3.Connection, source: str, region_id: str) -> dict:
    row = regions.lookup(conn, source, region_id)
    if row is None:
        logger.warning("Unknown %s region %s; stored without a place name (not exported)", source, region_id)
        # oblast='' keeps it out of the export; hromada keeps different unknown regions apart
        return {"oblast": "", "raion": "", "hromada": f"#{region_id}", "level": None}
    return {"oblast": row["oblast"], "raion": row["raion"], "hromada": row["hromada"], "level": row["level"]}


def insert_alert(conn: sqlite3.Connection, **fields) -> int:
    """Insert an alert; if one already exists for the same place/type/start, reuse (and reopen) it."""
    fields.setdefault("raion", "")
    fields.setdefault("hromada", "")
    fields.setdefault("alarm_type", "AIR")
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    cur = conn.execute(f"INSERT OR IGNORE INTO alerts ({cols}) VALUES ({marks})", tuple(fields.values()))
    if cur.rowcount:
        return cur.lastrowid
    row = conn.execute(
        """SELECT id FROM alerts WHERE dataset=? AND oblast=? AND raion=? AND hromada=? AND alarm_type=?
           AND started_at=?""",
        (fields["dataset"], fields["oblast"], fields["raion"], fields["hromada"], fields["alarm_type"],
         fields["started_at"]),
    ).fetchone()
    conn.execute("UPDATE alerts SET finished_at = ? WHERE id = ?", (fields.get("finished_at"), row["id"]))
    return row["id"]


def _get_state(conn, source, region_id, alarm_type) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM region_state WHERE source=? AND region_id=? AND alarm_type=?",
        (source, region_id, alarm_type),
    ).fetchone()


def _put_state(conn, source, region_id, alarm_type, active: list, open_alert_id, updated_at) -> None:
    conn.execute(
        """INSERT INTO region_state (source, region_id, alarm_type, active_json, open_alert_id, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(source, region_id, alarm_type) DO UPDATE SET
             active_json=excluded.active_json, open_alert_id=excluded.open_alert_id, updated_at=excluded.updated_at""",
        (source, region_id, alarm_type, json.dumps(active, ensure_ascii=False), open_alert_id, updated_at),
    )


def _open_segment(conn, alert_id, level, reason, started_at) -> None:
    conn.execute(
        "INSERT INTO level_segments (alert_id, alert_level, reason, started_at) VALUES (?, ?, ?, ?)",
        (alert_id, level, reason or "", started_at),
    )


def _close_segments(conn, alert_id, finished_at, level=None, reason=None, started_at=None) -> None:
    sql = "UPDATE level_segments SET finished_at=? WHERE alert_id=? AND finished_at IS NULL"
    args: list = [finished_at, alert_id]
    if level is not None:
        sql += " AND alert_level=? AND reason=? AND started_at=?"
        args += [level, reason or "", started_at]
    conn.execute(sql, args)


def _raise_level(conn, alert_id, level) -> None:
    row = conn.execute("SELECT alert_level FROM alerts WHERE id=?", (alert_id,)).fetchone()
    new = max_level(row["alert_level"], level)
    if new != row["alert_level"]:
        conn.execute("UPDATE alerts SET alert_level=? WHERE id=?", (new, alert_id))


# ---------------------------------------------------------------- ukrainealarm


def _ua_active_items(event: dict, created: str) -> list[list]:
    """[(level, reason, createdAt)] after the event. activeAlertLevels is the source of truth;
    fall back to status only for payloads without it."""
    if "activeAlertLevels" in event and event["activeAlertLevels"] is not None:
        items = []
        for item in event["activeAlertLevels"]:
            level = _norm_level(item.get("alertLevel"))
            if level:
                items.append([level, item.get("reason") or "", norm_ts(item.get("createdAt")) or created])
        return sorted(items)
    if str(event.get("status", "")).lower() == "activate":
        level = _norm_level(event.get("alertLevel")) or "red"
        return [[level, event.get("reason") or "", created]]
    return []


def apply_ukrainealarm_event(conn: sqlite3.Connection, event: dict) -> str:
    """Apply one webhook message. Returns what happened: opened | updated | closed | ignored | stale."""
    region_id = str(event["regionId"])
    alarm_type = event.get("alarmType") or "AIR"
    created = norm_ts(event["createdAt"])
    new = _ua_active_items(event, created)

    state = _get_state(conn, "ukrainealarm", region_id, alarm_type)
    if state and state["updated_at"] and created < state["updated_at"]:
        logger.warning("Stale ukrainealarm event for %s at %s (state at %s); skipped",
                       region_id, created, state["updated_at"])
        return "stale"
    prev = json.loads(state["active_json"]) if state else []
    open_id = state["open_alert_id"] if state else None

    if new and (not prev or open_id is None):
        place = _place(conn, "ukrainealarm", region_id)
        started = min([item[2] for item in new] + [created])
        open_id = insert_alert(
            conn, dataset="ukrainealarm", region_id=region_id, alarm_type=alarm_type, started_at=started,
            finished_at=None, alert_level=max_level(*(i[0] for i in new)), alert_level_source="official",
            origin="webhook", **place,
        )
        for level, reason, since in new:
            _open_segment(conn, open_id, level, reason, since)
        action = "opened"
    elif new:
        prev_set, new_set = {tuple(i) for i in prev}, {tuple(i) for i in new}
        for level, reason, since in prev_set - new_set:
            _close_segments(conn, open_id, created, level, reason, since)
        for level, reason, since in sorted(new_set - prev_set):
            _open_segment(conn, open_id, level, reason, since)
        _raise_level(conn, open_id, max_level(*(i[0] for i in new)))
        action = "updated"
    elif prev and open_id is not None:
        conn.execute("UPDATE alerts SET finished_at=? WHERE id=?", (created, open_id))
        _close_segments(conn, open_id, created)
        open_id = None
        action = "closed"
    else:
        action = "ignored"  # deactivation for a region we never saw active

    _put_state(conn, "ukrainealarm", region_id, alarm_type, new, open_id, created)
    return action


# ---------------------------------------------------------------- eTryvoga


def apply_etryvoga_item(conn: sqlite3.Connection, item: dict, observed_at: str, origin: str = "etryvoga_poll") -> str:
    """Apply one district/city entry from GET /api/v3/map/alerts.

    status 'siren' -> active (statusAt = start), 'cancel' -> not active (statusAt = end).
    """
    slug = item["slug"]
    status = (item.get("status") or "").lower()
    status_at = norm_ts(item.get("statusAt")) or observed_at
    level = _norm_level(item.get("alertLevel"))

    state = _get_state(conn, "etryvoga", slug, "AIR")
    open_id = state["open_alert_id"] if state else None
    current = (json.loads(state["active_json"]) or [None])[0] if state else None

    if status == "siren":
        if open_id is None:
            place = _place(conn, "etryvoga", slug)
            open_id = insert_alert(
                conn, dataset="etryvoga", region_id=slug, started_at=status_at, finished_at=None,
                alert_level=level, alert_level_source="etryvoga" if level else None, origin=origin,
                **place,
            )
            if level:
                _open_segment(conn, open_id, level, "", status_at)
            action = "opened"
        elif level and level != current:
            started = conn.execute("SELECT started_at FROM alerts WHERE id=?", (open_id,)).fetchone()["started_at"]
            switch_at = status_at if status_at >= started else observed_at
            _close_segments(conn, open_id, switch_at)
            _open_segment(conn, open_id, level, "", switch_at)
            _raise_level(conn, open_id, level)
            conn.execute("UPDATE alerts SET alert_level_source='etryvoga' WHERE id=?", (open_id,))
            action = "updated"
        else:
            action = "unchanged"
        _put_state(conn, "etryvoga", slug, "AIR", [level or current], open_id, status_at)
        return action

    if status == "cancel":
        if open_id is None:
            return "ignored"
        started = conn.execute("SELECT started_at FROM alerts WHERE id=?", (open_id,)).fetchone()["started_at"]
        finished = status_at if status_at >= started else observed_at
        conn.execute("UPDATE alerts SET finished_at=? WHERE id=?", (finished, open_id))
        _close_segments(conn, open_id, finished)
        _put_state(conn, "etryvoga", slug, "AIR", [], None, status_at)
        return "closed"

    logger.warning("Unknown eTryvoga status %r for %s", item.get("status"), slug)
    return "ignored"


def etryvoga_items(snapshot: dict) -> Iterable[dict]:
    """All region entries from a map snapshot (districts, plus any other list the API adds)."""
    for key, value in snapshot.items():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and item.get("slug"):
                    yield item
