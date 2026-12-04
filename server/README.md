# Alerts server

A small Flask app that collects air raid alerts into SQLite, and the setup that publishes them as the CSV files in [`datasets/`](../datasets/).

- **Official alerts:** webhooks from the [ukrainealarm API](https://api.ukrainealarm.com) (`POST /alerts/webhook/ukrainealarm`, RSA-signed).
- **Volunteer alerts:** the [eTryvoga](https://app.etryvoga.com) API, polled every 30 seconds.
- **Nightly reconcile:** compares the day with ukrainealarm's `dateHistory` and reports differences.
- `GET /alerts/health` answers 503 when webhooks or polls are late.

Everything runs in one process (waitress + Flask-APScheduler). Raw API data is kept in `raw_events`, and alerts are rebuilt from it with `flask rebuild`. A GitHub Action pulls the CSVs over SSH once a day and commits them.

How the sources behave and why the pipeline works this way: [`docs/`](../docs/). Keys and secrets: [`docs/api-keys.md`](../docs/api-keys.md).

## Layout

| Path | What |
|---|---|
| `app.py`, `routes.py`, `scheduler.py`, `config.py` | Flask app, endpoints, background jobs, settings from `.env` |
| `cli.py` | `flask …` commands: `regions sync`, `poll etryvoga`, `reconcile`, `backfill …`, `rebuild`, `export` |
| `parsers/` | ukrainealarm and eTryvoga clients, and the code that turns events into alerts |
| `backfill/` | one-time imports: old CSVs, webhook log, eTryvoga export, `dateHistory`, inferred levels |
| `exporters/` | CSV export |
| `utils/` | database, schema, regions, transliteration |
| `deploy/` | the export script run by the GitHub Action |

## Run locally

```shell
python3 -m venv .venv
. .venv/bin/activate
pip install -r server/requirements.txt
cp .env.example .env   # fill in UKRAINEALARM_TOKEN, ETRYVOGA_BASE_URL and the other settings
flask --app server.app backfill import-csv   # load the existing datasets
flask --app server.app export --out datasets
waitress-serve --threads=8 --call server.app:create_app
```

Tests: `pip install pytest && pytest tests/server`.

## Deploy

One long-running process (`waitress-serve --call server.app:create_app`) behind a reverse proxy that forwards `/alerts/` to it, with the prefix kept. The host, the process manager and proxy configs, and the secrets are not in this repo.

```sh
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt
cp .env.example .env && chmod 600 .env   # fill in, see docs/api-keys.md
# var/webhook-public.pem: download https://api.ukrainealarm.com/webhook-public.pem in a browser (Cloudflare blocks curl)
# var/alerts.sqlite3: copy an existing database, or backfill
```

Then point the webhook at it: `FLASK_APP=server.app .venv/bin/flask ukrainealarm webhook update https://<domain>/alerts/webhook/ukrainealarm`. On 04.12.2026 the change took about 10 minutes to take effect on ukrainealarm's side.
