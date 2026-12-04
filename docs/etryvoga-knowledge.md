# eTryvoga API: what we know

Updated 2026-12-04, from probing the API that day (about 50 GETs) and the event export `preprocessed/etryvoga-sirens-2026-09-06_2026-12-03.csv`. Source of the **volunteer** dataset (`volunteer_data_*.csv`) from 2026-09-05 21:09 UTC on. There is no official documentation; everything below is observed behaviour and can change without notice.

## What it is

eTryvoga is a volunteer alert service (Telegram channel, web map, landing page https://app.etryvoga.com). Until 2026 we parsed its Telegram channel. Its API has districts, cities and Yellow/Red levels; the export file marks almost every event `source=ajax`, i.e. eTryvoga relays the same official system as ukrainealarm, plus a few own events (`source=etryvoga`, 16 of 107,812).

## Access

- The API host is private: eTryvoga gave it to the maintainer only. It lives in `.env` as `ETRYVOGA_BASE_URL` and must never appear in the repo, docs, issues or logs that are shared. Paths below are relative to it.
- No key, no auth. Behind Cloudflare: `/api/*` works for scripts, other pages answer 403 to curl.
- No rate-limit headers seen. We send `User-Agent: air-raid-sirens-dataset/1.0`.
- CORS allows only `http://localhost:4200`, so it is not meant for other browser apps.

## Endpoints

| Endpoint | Returns | Used by us |
|---|---|---|
| `GET /api/v3/map/alerts` | `{updatedAt, districts: [{slug, title, titleEn, status: siren\|cancel, statusAt, alertLevel: red\|yellow\|null}]}`, 144 entries | poller, every 30 s |
| `GET /api/v4/notification/region` | tree: 28 top-level `{slug, name, districts: [{slug, name, cities: [{slug, name}]}]}` (138 districts, 613 cities) | region mapping |
| `GET /api/v1/notification?region=<slug>` | the **last 10** events of a region (oblast or district slug) | start of alerts already running when polling (re)starts |
| `GET /api/v3/currentStatus?region=<slug>` | `{type, title, body, alert_level}` (snake_case here) | no |
| `GET /api/v1/map/confirmed` | grouped live threats (drones etc.) with English text, city slug, approach direction | no |

`/v1/notification` ignores `limit`, `offset`, `page`, `from`, `before`: always 10 events (`limit>80` is a validation error). 10 events cover about 1 hour for Kharkiv oblast and a week for Zakarpattia. Without `region` it returns the latest 10 nationwide. There is no history API: the export file is the only source of the past.

## The map (`/v3/map/alerts`)

- Districts (`*-DSTR`) and 8 city entries: `KIYEW` (Kyiv, a top-level region in the tree), `KHARKIV-CITY`, `ZAPORIZHZHIA-CITY`, `NIKOPOL-CITY`, `MARHANETS-CITY`, `POKROV-CITY`, `SLAVUTICH-CITY`, `SEVASTOPOL-CITY`. No oblast entries.
- **`statusAt` is the time of the latest change, not the start.** For `cancel` it is when the alert ended. For `siren` it moves on every Red↔Yellow switch (example: Sumy district red at 11:42, yellow at 13:18, map shows `statusAt` 13:18). So the start must be tracked across polls; after a polling gap it is looked up in `/v1/notification` (earliest SIREN after the latest CANCEL).
- A Red→Yellow downgrade is a new SIREN with `alertLevel: yellow`, not a CANCEL.
- CDN cache 5 s (`max-age=5, stale-while-revalidate=15`); `updatedAt` changes every ~5 s and ETags change even when nothing changed. Compare entries by content, never by ETag. Polling faster than 5 s is useless.
- Timestamps: ISO-8601 UTC with milliseconds and `Z`. `createdAtParsed` in notifications is Kyiv local time without a year; ignore it.

## Slugs and places

- Oblast names come as `Харківська обл.`; we write `Харківська область` (as in the old volunteer CSV). Kyiv city is `KIYEW` / `Київ`, written `Київ` (the official dataset says `м. Київ`).
- Dnipropetrovsk oblast is `DNIPROPETROVSKAYA` (`DNIPROPETROVSKA` returns `[]`). Other slugs are irregular too (`HARKIVSKA`, `LVIVKA`, `POLTASKA`): always take them from the tree.
- Slugs keep old names after renames: `KRASNOHRADSKYI-DSTR` is titled "Берестинський район".
- Quirks: `SEVASTOPOL-CITY` sits under `KERCHENSKYI-DSTR`; `SLAVUTICH-CITY` is under Vyshhorod district in the tree but Chernihiv district in the map app; `KYIV_PLCHD-DSTR` and `TEST-DSTR` are in the tree but not on the map. `ALL` and `TEST` are not regions.
- The export has one area the tree lacks (`VOSKRESENKA-CDS`, a Kyiv city district); the importer registers unknown slugs from the file's own columns.

## Event types

Notifications: `SIREN`, `CANCEL`, `DRONE`, `EXPLOSION`, `KAB` seen; the map app also knows `artillery`, `rocket`, `recon_drone`, `important_info`. Only `SIREN` has `alertLevel` (always red or yellow). Drone/explosion events often name a city but are returned for the district. We use only SIREN/CANCEL.

## The export file

`preprocessed/etryvoga-sirens-2026-09-06_2026-12-03.csv`, 107,812 events from 2026-09-05 21:09 to 2026-12-03 17:00 UTC. Columns: `id, created_at_utc, sent_at_utc, type (siren|cancel), alert_level, source, area_level (raion|city|oblast|city_district), oblast, raion, city, city_district` (each with `_en`), `area_slug`. Sorted by time; 9,055 siren→siren pairs are level switches. Imported with `flask backfill etryvoga-csv <file>`; ids make re-imports of a newer export safe.

## How we use it

Poll → changed entries stored as `etryvoga_snapshot` raw events → `parsers/builder.py` (one alert per area from siren to cancel; level = red if it was ever red) → the volunteer CSV merges all areas of an oblast: the oblast is under alert while any area is. Alerts that start and end while the server is down are lost (no history API): ask eTryvoga for an export to fill such a gap.

Open question: merged per oblast, eTryvoga gives about 2.5× more alert-hours per week than the Telegram channel did, mostly from Yellow; see `docs/decisions.md`.
