"""Map source region ids/slugs to the oblast/raion/hromada names used in the CSVs.

ukrainealarm: states.json (next to this file) holds ukrainealarm's ids (stateId/districtId/communityId)
with the names the official CSV has always used, so it is the primary source. /api/v3/regions only
adds ids that states.json does not know.

eTryvoga: /api/v4/notification/region returns oblasts -> districts -> cities with slugs.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

from .names import to_en

logger = logging.getLogger(__name__)

STATES_JSON = Path(__file__).with_name("states.json")

# eTryvoga top-level slugs that are not real regions.
ETRYVOGA_IGNORED_SLUGS = {"ALL", "TEST"}

_COLUMNS = """regions (source, region_id, region_type, parent_id, name_uk, name_en, oblast, raion, hromada, level)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_UPSERT = f"""INSERT INTO {_COLUMNS}
ON CONFLICT(source, region_id) DO UPDATE SET
    region_type = excluded.region_type, parent_id = excluded.parent_id, name_uk = excluded.name_uk,
    name_en = excluded.name_en, oblast = excluded.oblast, raion = excluded.raion,
    hromada = excluded.hromada, level = excluded.level"""
_INSERT_IF_MISSING = f"INSERT OR IGNORE INTO {_COLUMNS}"


def _put(conn, source, region_id, region_type, parent_id, name, oblast, raion, hromada, level, overwrite=True):
    sql = _UPSERT if overwrite else _INSERT_IF_MISSING
    conn.execute(
        sql,
        (source, str(region_id), region_type, None if parent_id is None else str(parent_id), name, to_en(name),
         oblast, raion, hromada, level),
    )


# ---------------------------------------------------------------- ukrainealarm


def seed_ukrainealarm(conn: sqlite3.Connection, states_path: Path = STATES_JSON) -> int:
    states = json.loads(states_path.read_text())["states"]
    count = 0
    for state in states:
        oblast = state["stateName"]
        _put(conn, "ukrainealarm", state["stateId"], "State", None, oblast, oblast, "", "", "oblast")
        count += 1
        for district in state.get("districts", []):
            raion = district["districtName"]
            _put(conn, "ukrainealarm", district["districtId"], "District", state["stateId"], raion,
                 oblast, raion, "", "raion")
            count += 1
            for community in district.get("communities", []):
                hromada = community["communityName"]
                _put(conn, "ukrainealarm", community["communityId"], "Community", district["districtId"],
                     hromada, oblast, raion, hromada, "hromada")
                count += 1
    return count


def sync_ukrainealarm(conn: sqlite3.Connection, api_regions: dict) -> list[str]:
    """Add ids from GET /api/v3/regions that states.json does not have. Returns the added ids."""
    added: list[str] = []

    def walk(node: dict, parent_id, oblast: str, raion: str, hromada: str):
        rtype = node.get("regionType")
        name = node.get("regionName") or ""
        if rtype == "State":
            oblast, raion, hromada, level = name, "", "", "oblast"
        elif rtype == "District":
            raion, hromada, level = name, "", "raion"
        elif rtype == "Community":
            hromada, level = name, "hromada"
        else:  # CityOrVillage / CityDistrict: report as the community (or raion) they belong to
            level = "hromada" if hromada else ("raion" if raion else "oblast")
        rid = str(node["regionId"])
        exists = conn.execute(
            "SELECT 1 FROM regions WHERE source='ukrainealarm' AND region_id=?", (rid,)
        ).fetchone()
        if not exists:
            _put(conn, "ukrainealarm", rid, rtype, parent_id, name, oblast, raion, hromada, level, overwrite=False)
            added.append(rid)
        for child in node.get("regionChildIds") or []:
            walk(child, rid, oblast, raion, hromada)

    for state in api_regions.get("states", []):
        walk(state, None, "", "", "")
    return added


# ---------------------------------------------------------------- eTryvoga


def etryvoga_oblast_name(name: str) -> str:
    """'Харківська обл.' -> 'Харківська область'; 'Київ' and 'Крим' stay as they are,
    matching the names in volunteer_data_uk.csv."""
    name = name.strip()
    if name.endswith(" обл."):
        return name[: -len(" обл.")] + " область"
    return name


def sync_etryvoga(conn: sqlite3.Connection, regions: Iterable[dict]) -> int:
    count = 0
    for top in regions:
        slug = top["slug"]
        if slug in ETRYVOGA_IGNORED_SLUGS:
            continue
        oblast = etryvoga_oblast_name(top["name"])
        _put(conn, "etryvoga", slug, "oblast", None, oblast, oblast, "", "", "oblast")
        count += 1
        for district in top.get("districts") or []:
            raion = district["name"]
            _put(conn, "etryvoga", district["slug"], "district", slug, raion, oblast, raion, "", "raion")
            count += 1
            for city in district.get("cities") or []:
                _put(conn, "etryvoga", city["slug"], "city", district["slug"], city["name"], oblast, raion,
                     city["name"], "city")
                count += 1
    return count


# ---------------------------------------------------------------- lookups


def lookup(conn: sqlite3.Connection, source: str, region_id) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM regions WHERE source = ? AND region_id = ?", (source, str(region_id))
    ).fetchone()


def ensure_seeded(conn: sqlite3.Connection) -> None:
    if not conn.execute("SELECT 1 FROM regions WHERE source='ukrainealarm' LIMIT 1").fetchone():
        n = seed_ukrainealarm(conn)
        logger.info("Seeded %d ukrainealarm regions from %s", n, STATES_JSON)
