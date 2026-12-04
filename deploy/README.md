# Deploy

One Flask process (waitress) behind nginx, kept alive by supervisor. The host and the secrets are not in this repo.

## Server

```sh
git clone --depth 1 git@github.com:Vadimkin/ukrainian-air-raid-sirens-dataset.git /home/ukrainian-air-raid-sirens-dataset
cd /home/ukrainian-air-raid-sirens-dataset
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt
cp .env.example .env && chmod 600 .env   # fill in, see docs/api-keys.md
# var/webhook-public.pem: download https://api.ukrainealarm.com/webhook-public.pem in a browser (Cloudflare blocks curl)
# var/alerts.sqlite3: copy an existing database, or backfill (README.md)
cp deploy/supervisor.conf /etc/supervisor/conf.d/ukrainian-air-raid-sirens-dataset.conf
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

Then point the webhook at it: `FLASK_APP=server.app .venv/bin/flask ukrainealarm webhook update https://<domain>/alerts/webhook/ukrainealarm`. The change took about 10 minutes to take effect on ukrainealarm's side on 04.12.2026.

Update the code: `git pull && supervisorctl restart ukrainian-air-raid-sirens-dataset`.

## Daily export (GitHub Action)

`.github/workflows/update_datasets.yml` runs at 00:30 UTC and on demand (Actions → Update datasets → Run workflow). It connects over SSH with a key that can only run `deploy/export-over-ssh.sh`, which writes the four CSVs from the database and sends them back as a tar.gz. The Action checks them, copies them into `datasets/`, then commits and pushes `Add new data` if anything changed. It stops if a file would get fewer rows than before, unless started by hand with `allow_fewer_rows`.

Key on the server, limited in `authorized_keys`:

```sh
ssh-keygen -t ed25519 -N "" -C github-actions-export -f /root/.ssh/github_actions_export
printf 'restrict,command="/home/ukrainian-air-raid-sirens-dataset/deploy/export-over-ssh.sh" %s\n' \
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
