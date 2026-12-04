# Decisions

<!-- Newest first, grouped by month. One entry per decision: what, why, what was rejected.
     A reversal is a new entry; mark the old heading "(reversed DD.MM)". Not a changelog. -->

Why the dataset and its pipeline are the way they are. Read before changing a source, a column or a rule, so a rejected option is not tried again by accident.

## December 2026

### 04.12 · The server does not publish; a GitHub Action pulls the data over SSH

The daily publish job, the git clone and the deploy key on the server are gone. A GitHub Action logs in over SSH, runs `flask export` and commits the CSVs itself. The server only collects data and has no write access to the repository; when and how the data is published is decided in the workflow.

Rejected: the server pushing with a deploy key (earlier the same day); an HTTP export endpoint (`POST /alerts/export`), not needed when the Action can log in.

### 04.12 · Open: what "oblast under alert" means in the volunteer dataset from September 2026

The volunteer CSV is oblast level. eTryvoga's API is per district, so the oblast row is built by merging district alerts: the oblast is under alert while any district is. Compared with the Telegram-era rows for the same weeks (2026-09-06…12-03) this gives about 2.5× more alert-hours (≈1,200–1,800 h/week vs ≈450–720 h) and about 25% fewer rows. Counting only Red time gives similar hours to Telegram but about 5× fewer rows. Neither reproduces the Telegram numbers, so the series has a break at 2026-09-05 21:09 UTC whatever we choose. Current code: any level, `alert_level` column says whether Red was reached. To decide before the first export.

### 04.12 · eTryvoga export replaces Telegram volunteer rows from 2026-09-05 21:09 UTC

The eTryvoga event export (107,812 siren/cancel events, 2026-09-05…12-03) is replayed through the same code as the live poller. Telegram rows from its first event on (15,358) are dropped, so each period has one source. Alerts after the export's end and before the server starts polling are missing; a newer export can be imported later (deduplicated by event id).

Rejected: keeping Telegram rows until the server starts (two sources with different granularity overlapping in one file).

### 04.12 · Yellow/Red for the Sep–Oct official gap is copied from eTryvoga, marked as such

`dateHistory` has no level. A gap alert gets eTryvoga's level when an eTryvoga alert in the same oblast (and raion, when both have one) starts within 5 minutes; red wins. `alert_level_source` says `official` or `etryvoga`. Checked on 2026-11-02…12-03, where the official level is known: a level was found for 94.6% of official alerts and it was the same in 99.4% (81 yellow→red, 16 red→yellow out of 16,811).

Rejected: leaving the gap without levels; mixing inferred levels in without a source column.

### 04.12 · Polling eTryvoga: start from first sight, not from `statusAt`

`statusAt` on the map moves on every Red↔Yellow switch, so it is the start only for a new alert. While polling, an alert keeps the start of the poll that first saw it. After a polling gap (start, downtime) the start of an already running alert is read from the district's last 10 notifications, and stored in the raw event so `rebuild` gives the same answer.

### 04.12 · One Flask process, the server pushes the CSVs to GitHub (reversed 04.12)

Webhooks, the 30 s eTryvoga poll, the daily publish (00:00 UTC) and the nightly reconcile run in one Flask process (Flask-APScheduler, a file lock makes sure only one process runs the jobs). The server writes the CSVs into its own clone and pushes with a deploy key; git sends only the changed lines, so the ~20 MB files are not a problem. No GitHub Actions. `GET /alerts/health` answers 503 when webhooks, polls or the publish are late; point an uptime checker at it if you want alerts.

Rejected: GitHub Action downloading CSVs from the server ("It is too heavy, about 20mb for each file"); separate systemd services and timers ("I want have only flask instance"); serving CSVs over HTTP.

### 04.12 · SQLite with raw events; everything else is rebuilt from them

Every webhook body, dateHistory day, map change and export event is stored as received (`raw_events`, deduplicated by content). Alerts, levels and region state are derived, and `flask rebuild` recomputes them with the same code live ingestion uses. A bug in interval logic is fixed by fixing code and rebuilding, not by editing data. Only the Telegram-era CSV rows are kept as rows, because they have no raw events.

### 04.12 · Official data from the ukrainealarm API; Yellow/Red columns added

The @air_alert_ua channel paused on 2026-08-30 and our official CSV stops on 2026-09-07. The same system's API (ukrainealarm) is used instead: webhooks from 2026-11-01 (we have the log), `dateHistory` for 2026-09-07…11-01. An alert is the time between `activeAlertLevels` becoming non-empty and empty again; the start is the earliest `createdAt` in the list. New official columns `alert_level` (red if Red was ever active, else yellow) and `alert_level_source`; empty before levels existed. Only `AIR` is exported (fake CHEMICAL/NUCLEAR/CUSTOM alerts have been sent through the system). No new naive rows: both APIs give real end times.

Rejected: polling the API instead of webhooks (≈1 request/minute per key); deriving state from `status` (a DEACTIVATE can remove one reason while others stay); `regionHistory` for backfill (last 25 alerts only).

### 04.12 · Duplicate official rows removed (PR #11)

113,845 repeated rows dropped from each official CSV, keeping the first of each identical row; the writer now skips rows already in the file. Cause: losing the checkpoint files made the parser replay the channel and append everything again.

## January 2026

### 25.01 · Raion-level alerts and renamed places

Since December 2025 alerts are announced per raion (nationwide from 15.12, except Donetsk and Luhansk oblasts). `processors/legacy_states.py` maps old raion and hromada names to new ones (Новомосковський → Самарівський, Новоград-Волинський → Звягельський, …) so alerts for renamed places are not skipped. Official CSVs regenerated.

### 11.01 · Fix swapped oblast/raion for Гребінківська громада (PR #5)

## June 2024

### 01.06 · Checkpoints between runs

Open alerts and the last processed Telegram message id are saved in `processors/pkl/`, and CSVs are appended instead of rewritten, so a run does not re-read the whole channel. Consequence: losing these files replays history (see 04.12.2026, duplicates).

## February 2023

### 16.02 · One processor per source; stale-alert rules

`OfficialAirAlertProcessor` and `VolunteerEtryvogaProcessor`, files renamed to `official_data_*` / `volunteer_data_*`. If a place gets a new alert more than 3 hours after one that never ended, the old one is closed at start + 30 min (volunteer, `naive=True`) or start + 1 h (official, not flagged); under 3 hours the old record is replaced.

### 16.02 · Permanent alerts left out

Luhansk oblast (since 2022-04-04 16:45 UTC) and Crimea (since 2022-12-10 22:22 UTC) are not in the datasets; an alert without an end would distort durations. Users add them by hand (README).

## May 2022

### 01.05 · Daily update, UTC everywhere

GitHub Actions runs `process.py` at 00:00 UTC and commits "Add new data" (hourly was tried the same day). All times are UTC, as Telegram gives them.

## April 2022

### 01.04 · Official dataset from @air_alert_ua; uk and en files

A second dataset from the official channel, with oblast/raion/hromada from its hashtags (`processors/states.json`). Every dataset is written in Ukrainian and transliterated English (`translitua`); "м. Київ" and "Київ" become "Kyiv City" so the city does not clash with Kyiv oblast.

## March 2022

### 17.03 · Volunteer dataset from the eTryvoga Telegram channel; naive alerts

Telethon reads the channel history from 2022-02-25 (the official one starts on 2022-03-15). Oblasts are found by keywords. An alert without an "all clear" message ends after 30 minutes and is marked `naive=True`.
