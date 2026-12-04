# ukrainealarm API: what we know

Updated 2026-12-04. Source of the **official** dataset (`official_data_*.csv`) from 2026-11-01 on. Facts marked *(unverified)* come from third-party code or reports, not from ukrainealarm itself.

## What it is

The "Повітряна тривога" system: operator interface, mobile app, map, API and the Telegram channel @air_alert_ua are one system, built by Ajax Systems and Stfalcon as volunteers with support of the Ministry of Digital Transformation. Alerts are entered by civil-protection operators. So the API and the channel the old parser read carry the same data.

On 2026-08-30 the channel paused posting "for technical reasons" and pointed developers to the API *(reported in a third-party issue)*. Our official CSV has no rows for 2026-08-30…09-01 and ends on 2026-09-07; that is why we moved to the API.

Not to be confused with alerts.in.ua or uasa.io: different projects, different data.

## Access

- Base URL `https://api.ukrainealarm.com`, swagger at `/swagger/index.html` (spec `/swagger/v3/swagger.json`).
- Header `Authorization: <token>`, no `Bearer` prefix. Token: form on the site, sent by email; approval looks manual.
- The site is behind Cloudflare: curl and scripts get 403 on the landing page, swagger and docs. Open them in a browser. API calls with a token are expected to work (other clients use them); check this first on a new server.
- One webhook subscription per key *(third-party docs)*.
- Rate limit: 429 with `Retry-After`. About one request per minute per key is safe *(inferred from other clients)*. Polling every 15 s gets 429 on every call. Our client waits for `Retry-After` and retries.
- Attribution: Home Assistant shows "Data provided by Ukraine Alarm". No published terms found.

## Endpoints

| Endpoint | Returns | Used by us |
|---|---|---|
| `GET /api/v3/alerts` | regions with active alerts | no |
| `GET /api/v3/alerts/{regionId}` | one region's status, `activeAlerts[].activeAlertLevels[]` | no |
| `GET /api/v3/alerts/status` | `{lastActionIndex}`, to know if anything changed | no; some keys get 401 here *(third-party)* |
| `GET /api/v3/alerts/regionHistory?regionId=` | last 25 alerts of a region | no, too short for backfill |
| `GET /api/v3/alerts/dateHistory?date=YYYYMMDD` | all alerts that day: `regionId, regionName, startDate, endDate, duration, alertType, isContinue` | gap backfill and nightly reconcile |
| `GET /api/v3/regions` | tree `states[] → regionChildIds[]`, `regionType` State / District / Community / CityOrVillage / CityDistrict | `flask regions sync` |
| `POST / PATCH / DELETE /api/v3/webhook` `{webHookUrl}` | subscribe / change URL / unsubscribe | `flask ukrainealarm webhook …` |

`dateHistory` accepts only `YYYYMMDD` (400 otherwise). It has **no Yellow/Red level**. How far back it goes and whether every key may call it are unknown: test with a single day first.

Enums: `AlertType` = UNKNOWN, AIR, ARTILLERY, URBAN_FIGHTS, CHEMICAL, NUCLEAR, INFO, CUSTOM. `AlertLevel` = Red, Yellow (levels only mean something for AIR).

## Webhooks

The body (`WebHookMessageModel`):

```json
{"status": "Activate", "regionId": 35, "alarmType": "AIR", "createdAt": "2026-11-01T20:48:19.0983988Z",
 "alertLevel": "Red", "reason": "",
 "activeAlertLevels": [{"alertLevel": "Red", "reason": "", "createdAt": "2026-11-01T20:48:19.0989879Z"}]}
```

- `status` (Activate / DEACTIVATE), `alertLevel`, `reason` describe only this change.
- `activeAlertLevels` is the region's full state **after** the event. Empty means no alert. A DEACTIVATE can remove one reason while others stay; never derive the state from `status`. Several Red items with different reasons can be active at once; order means nothing.
- `activeAlertLevels[].createdAt` is when that level started, not the event time. We use the earliest one as the alert start, which also recovers alerts that were already running when we first heard about the region.
- `createdAt` has 7 fractional digits, UTC. We truncate to seconds.
- Our log is not in time order and can repeat a body: sort by `createdAt`, dedupe by body.
- Senders seen: `18.185.79.239`, `18.193.224.150` (AWS). Do not rely on IPs, check signatures.

### Signature

RSA-SHA256, PKCS#1 v1.5, over `"{X-Webhook-Timestamp}.{raw body}"`, with headers `X-Webhook-Signature` (base64), `X-Webhook-Timestamp` (unix seconds), `X-Webhook-Key-Id`, `X-Webhook-Signature-Alg` (`rsa-sha256`). Verify on the raw bytes before parsing JSON. Reject timestamps older than 5 minutes. Public key: `/webhook-public.pem`. Code: `server/parsers/ukrainealarm/signature.py`.

## Region ids

`stateId / districtId / communityId` in `server/utils/states.json` are ukrainealarm ids, with the names the official CSV always used. Examples: 31 = м. Київ (oblast level), 35 = Жмеринський район, 153 = Золотоніський район. `/api/v3/regions` only adds ids missing there (`server/utils/regions.py`). States.json has the current names of renamed raions and hromadas, so ids need no rename table (the Telegram parser needed one for old hashtags).

Since 2025-12-15 alerts are announced per raion nationwide, except Donetsk and Luhansk oblasts (Cabinet of Ministers announcement). Raion rows started growing from about August 2025.

## Known quirks and risks

- The operator interface was once accessed without authorisation and fake alerts were sent (radiation, chemical, urban fights, CUSTOM). They can be in raw data. The CSV export takes only `AIR`.
- The `siren.pp.ua` keyless wrapper used by Home Assistant has been down since 2026-11-26 *(third-party issue)*; we call the API directly.
- Unknown: whether region ids ever change, history depth of `dateHistory`, whether dateHistory and webhooks always agree. The nightly reconcile measures the last one (`last_reconcile` in `GET /alerts/health`).

## How we use it

Webhook → `POST /alerts/webhook/ukrainealarm` → `raw_events` → `parsers/builder.py` (one alert per region and alert type from empty to empty `activeAlertLevels`, level = red if any Red was active). Backfill and design: `docs/decisions.md`. Secrets: `docs/api-keys.md`.
