"""Import the webhook log (one JSON object per line, from 2026-11-01):

{"ts": 1793566101.379, "webhook_ts": "1793566101", "key_id": "ua-webhook-main", "ip": "18.185.79.239",
 "body": "{\"status\":\"Activate\",\"regionId\":35,...}"}

Lines are not in time order, and may repeat. They are sorted by the body's createdAt (full precision)
and stored as ukrainealarm_webhook raw events; `rebuild` then replays them.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..utils.db import insert_raw_event, transaction
from ..utils.timeutil import fmt_ts, norm_ts

logger = logging.getLogger(__name__)

SOURCE = "ukrainealarm_webhook"


def _precise(created_at: str) -> datetime:
    """createdAt with up to microsecond precision, for ordering events within the same second."""
    text = created_at.strip().replace("Z", "+00:00")
    text = re.sub(r"\.(\d{1,6})\d*", lambda m: "." + m.group(1).ljust(6, "0"), text, count=1)
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_lines(path: Path) -> tuple[list[tuple], int]:
    entries, bad = [], 0
    with open(path) as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                body = record["body"]
                event = json.loads(body)
                key = _precise(event["createdAt"])
            except (ValueError, KeyError, TypeError) as exc:
                logger.warning("Line %d skipped: %s", number, exc)
                bad += 1
                continue
            headers = {k: record.get(k) for k in ("key_id", "webhook_ts", "ip", "ts") if k in record}
            received = fmt_ts(datetime.fromtimestamp(record["ts"], timezone.utc)) if record.get("ts") else None
            entries.append((key, number, body, event, headers, received))
    entries.sort(key=lambda e: (e[0], e[1]))
    return entries, bad


def import_file(conn: sqlite3.Connection, path: Path) -> dict:
    entries, bad = read_lines(path)
    added = 0
    with transaction(conn):
        for _key, _number, body, event, headers, received in entries:
            if insert_raw_event(conn, SOURCE, body, external_ts=norm_ts(event["createdAt"]), headers=headers,
                                received_at=received) is not None:
                added += 1
    return {"lines": len(entries) + bad, "bad": bad, "added": added, "duplicates": len(entries) - added}
