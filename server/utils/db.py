from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from .timeutil import now_str

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str) -> sqlite3.Connection:
    """Open a connection. One per thread: scheduler jobs and requests each open their own."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=60, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Write transaction. BEGIN IMMEDIATE so concurrent writers wait instead of failing mid-way."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def body_hash(source: str, body: str) -> str:
    return hashlib.sha256(f"{source}\n{body}".encode()).hexdigest()


def insert_raw_event(
    conn: sqlite3.Connection,
    source: str,
    body: str,
    external_ts: Optional[str] = None,
    headers: Optional[dict] = None,
    sig_ok: Optional[bool] = None,
    received_at: Optional[str] = None,
) -> Optional[int]:
    """Store a raw input. Returns the new row id, or None if the same body was already stored."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO raw_events (source, external_ts, received_at, body, headers_json, sig_ok, body_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            source,
            external_ts,
            received_at or now_str(),
            body,
            json.dumps(headers, ensure_ascii=False) if headers else None,
            None if sig_ok is None else int(sig_ok),
            body_hash(source, body),
        ),
    )
    return cur.lastrowid if cur.rowcount else None


def get_meta(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: Optional[str]) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
