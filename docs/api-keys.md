# API keys and secrets

Updated 2026-12-04. Where every secret lives and how to replace it. The repo is public: values are never committed, only names. On the server all settings are in `.env` (template: `.env.example`, loaded by `server/config.py`; real environment variables override it).

1. **ukrainealarm API token** (server `.env`, `UKRAINEALARM_TOKEN`). Used by `server/parsers/ukrainealarm/client.py` for `dateHistory` backfill, the nightly reconcile, `regions sync` and webhook subscription. Request it with the form on https://api.ukrainealarm.com; it arrives by email. One key has one webhook subscription, so do not share the key with another integration.
2. **ukrainealarm webhook public key** (server file, path in `UKRAINEALARM_WEBHOOK_PUBKEY_PATH`). Not secret, but required: without it the webhook endpoint answers 503. Download `https://api.ukrainealarm.com/webhook-public.pem` in a browser (the site blocks non-browser clients) and save it to `var/webhook-public.pem`.
3. **SSH key for the GitHub Action** (private half in GitHub → Settings → Secrets → Actions; public half in `~/.ssh/authorized_keys` on the server). The Action logs in, runs `flask --app server.app export --out <dir>` and copies the CSVs back. Use a key made only for this, ideally limited in `authorized_keys` (`command=`, `from=`) to that export.

Replacing a key: put the new value in `.env` (or the new file in place), restart the Flask process, then revoke the old one at the provider. For the ukrainealarm token also run `flask --app server.app ukrainealarm webhook update https://<domain>/alerts/webhook/ukrainealarm`, because the subscription belongs to the key. For the Action's SSH key, add the new public key on the server before replacing the secret, then remove the old one.

eTryvoga needs no key.

## Legacy secrets

`API_ID`, `API_HASH`, `API_SESSION_STRING`, `BOT_TOKEN` in GitHub Actions secrets belonged to the Telegram parser, removed with its workflow; the new workflow uses `SSH_*` secrets only. Delete them in GitHub → Settings → Secrets → Actions, and revoke the Telegram session at https://my.telegram.org.

## What does not hold a key

The datasets themselves are public. The SQLite database (`DB_PATH`) has no secrets, but it keeps webhook sender IPs in `raw_events.headers_json`, so it is not published.
