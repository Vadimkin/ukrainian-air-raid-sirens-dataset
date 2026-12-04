from __future__ import annotations

import json
import sqlite3
from typing import Optional

from ...utils.db import insert_raw_event, set_meta, transaction
from ...utils.timeutil import norm_ts, now_str
from ..builder import apply_ukrainealarm_event

SOURCE = "ukrainealarm_webhook"


def ingest_webhook(
    conn: sqlite3.Connection,
    raw_body: str,
    headers: Optional[dict] = None,
    sig_ok: Optional[bool] = None,
    received_at: Optional[str] = None,
    apply: bool = True,
) -> str:
    """Store a webhook body and apply it. Returns the builder action, or 'duplicate'."""
    event = json.loads(raw_body)
    created = norm_ts(event.get("createdAt"))
    with transaction(conn):
        row_id = insert_raw_event(
            conn, SOURCE, raw_body, external_ts=created, headers=headers, sig_ok=sig_ok,
            received_at=received_at or now_str(),
        )
        if row_id is None:
            return "duplicate"
        set_meta(conn, "last_webhook_at", received_at or now_str())
        return apply_ukrainealarm_event(conn, event) if apply else "stored"
