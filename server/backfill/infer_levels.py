"""Yellow/Red for official alerts that have no level (the dateHistory gap), copied from eTryvoga.

A match is an eTryvoga alert in the same oblast that starts within MATCH_SECONDS of the official
alert; when both sides name a raion, the raion must match too. The level is red if any match is
red, else yellow. Matches without a level are ignored.
"""

from __future__ import annotations

import bisect
import sqlite3
from collections import defaultdict
from datetime import timedelta
from typing import Optional

from ..utils.db import transaction
from ..utils.timeutil import parse_ts

MATCH_SECONDS = 300

# Official name -> eTryvoga name
OBLAST_ALIASES = {"м. Київ": "Київ"}

_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'", "`": "'", "‘": "'"})


def _same_raion(a: str, b: str) -> bool:
    return a.translate(_APOSTROPHES).strip().lower() == b.translate(_APOSTROPHES).strip().lower()


class _Index:
    def __init__(self, conn: sqlite3.Connection, start: str, end: str):
        rows = conn.execute(
            """SELECT oblast, raion, started_at, alert_level FROM alerts
               WHERE dataset='etryvoga' AND alert_level IS NOT NULL AND started_at BETWEEN ? AND ?
               ORDER BY started_at""",
            (start, end),
        ).fetchall()
        self.by_oblast: dict[str, list] = defaultdict(list)
        for row in rows:
            self.by_oblast[row["oblast"]].append((parse_ts(row["started_at"]), row["raion"], row["alert_level"]))
        self.keys = {oblast: [r[0] for r in items] for oblast, items in self.by_oblast.items()}

    def level_for(self, oblast: str, raion: str, started_at: str) -> Optional[str]:
        oblast = OBLAST_ALIASES.get(oblast, oblast)
        items = self.by_oblast.get(oblast)
        if not items:
            return None
        start = parse_ts(started_at)
        window = timedelta(seconds=MATCH_SECONDS)
        keys = self.keys[oblast]
        levels = set()
        for i in range(bisect.bisect_left(keys, start - window), bisect.bisect_right(keys, start + window)):
            _s, e_raion, level = items[i]
            if raion and e_raion and not _same_raion(raion, e_raion):
                continue
            levels.add(level)
        if "red" in levels:
            return "red"
        if "yellow" in levels:
            return "yellow"
        return None


def _bounds(conn, where: str, args: tuple) -> Optional[tuple[str, str]]:
    row = conn.execute(f"SELECT MIN(started_at) AS lo, MAX(started_at) AS hi FROM alerts WHERE {where}", args).fetchone()
    if not row["lo"]:
        return None
    pad = timedelta(seconds=MATCH_SECONDS)
    return str(parse_ts(row["lo"]) - pad), str(parse_ts(row["hi"]) + pad)


def infer(conn: sqlite3.Connection) -> dict:
    where = "dataset='ukrainealarm' AND origin='date_history' AND alert_level IS NULL"
    bounds = _bounds(conn, where, ())
    if not bounds:
        return {"candidates": 0, "filled": 0}
    index = _Index(conn, *bounds)
    rows = conn.execute(f"SELECT id, oblast, raion, started_at FROM alerts WHERE {where}").fetchall()
    filled = 0
    with transaction(conn):
        for row in rows:
            level = index.level_for(row["oblast"], row["raion"], row["started_at"])
            if level:
                conn.execute(
                    "UPDATE alerts SET alert_level=?, alert_level_source='etryvoga' WHERE id=?", (level, row["id"])
                )
                filled += 1
    return {"candidates": len(rows), "filled": filled}


def validate(conn: sqlite3.Connection, start: str, end: str) -> dict:
    """Run the matching on webhook alerts (real official level known) and measure agreement."""
    where = "dataset='ukrainealarm' AND origin='webhook' AND alert_level IS NOT NULL AND started_at >= ? AND started_at < ?"
    bounds = _bounds(conn, where, (start, end))
    if not bounds:
        return {"official": 0}
    index = _Index(conn, *bounds)
    stats = {"official": 0, "matched": 0, "agree": 0}
    confusion: dict[str, int] = defaultdict(int)
    for row in conn.execute(f"SELECT oblast, raion, started_at, alert_level FROM alerts WHERE {where}", (start, end)):
        stats["official"] += 1
        inferred = index.level_for(row["oblast"], row["raion"], row["started_at"])
        if inferred is None:
            continue
        stats["matched"] += 1
        stats["agree"] += inferred == row["alert_level"]
        confusion[f"official={row['alert_level']} inferred={inferred}"] += 1
    stats["coverage_pct"] = round(100 * stats["matched"] / stats["official"], 1) if stats["official"] else 0.0
    stats["agreement_pct"] = round(100 * stats["agree"] / stats["matched"], 1) if stats["matched"] else 0.0
    stats["confusion"] = dict(confusion)
    return stats
