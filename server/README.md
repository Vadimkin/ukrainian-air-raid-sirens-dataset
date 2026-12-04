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
| `deploy/` | supervisor config and the export script run by the GitHub Action |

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

One process behind nginx, kept alive by supervisor. The host and the secrets are not in this repo.

```sh
git clone --depth 1 git@github.com:Vadimkin/ukrainian-air-raid-sirens-dataset.git /home/ukrainian-air-raid-sirens-dataset
cd /home/ukrainian-air-raid-sirens-dataset
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt
cp .env.example .env && chmod 600 .env   # fill in, see docs/api-keys.md
# var/webhook-public.pem: download https://api.ukrainealarm.com/webhook-public.pem in a browser (Cloudflare blocks curl)
# var/alerts.sqlite3: copy an existing database, or backfill
cp server/deploy/supervisor.conf /etc/supervisor/conf.d/ukrainian-air-raid-sirens-dataset.conf
supervisorctl reread && supervisorctl update ukrainian-air-raid-sirens-dataset
```

Run `supervisorctl update <name>` with the name. Without it, supervisor applies every pending change, including removing programs whose config files are gone.

nginx, inside the site's `server { … }`. No trailing slash on `proxy_pass`: the app expects the `/alerts/` prefix.

```nginx
location /alerts/ {
  proxy_pass http://127.0.0.1:8011;
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_set_header X-Forwarded-Proto $scheme;
  client_max_body_size 1m;
}
```

Then point the webhook at it: `FLASK_APP=server.app .venv/bin/flask ukrainealarm webhook update https://<domain>/alerts/webhook/ukrainealarm`. On 04.12.2026 the change took about 10 minutes to take effect on ukrainealarm's side.

Update the code: `git pull && supervisorctl restart ukrainian-air-raid-sirens-dataset`.

## Daily export (GitHub Action)

`.github/workflows/update_datasets.yml` runs at 00:30 UTC and on demand (Actions → Update datasets → Run workflow). It connects over SSH with a key that can only run `server/deploy/export-over-ssh.sh`, which writes the four CSVs from the database and sends them back as a tar.gz. The Action checks them, copies them into `datasets/`, then commits and pushes `Add new data` if anything changed. It stops if a file would get fewer rows than before, unless started by hand with `allow_fewer_rows`.

Key on the server, limited in `authorized_keys`:

```sh
ssh-keygen -t ed25519 -N "" -C github-actions-export -f /root/.ssh/github_actions_export
printf 'restrict,command="/home/ukrainian-air-raid-sirens-dataset/server/deploy/export-over-ssh.sh" %s\n' \
  "$(cat /root/.ssh/github_actions_export.pub)" >> /root/.ssh/authorized_keys
```

Repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `SSH_HOST` | server IP. The domain is behind Cloudflare, which does not pass SSH. |
| `SSH_USER` | `root` |
| `SSH_PRIVATE_KEY` | contents of `/root/.ssh/github_actions_export`. Delete the file from the server after copying. |
| `SSH_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 <ip>` |

The export takes about 20 s and up to about 360 MB of memory.
