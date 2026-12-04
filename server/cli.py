"""flask --app server.app <command>"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import click
from flask import Flask, current_app

from .utils.db import connect, transaction


def _conn():
    return connect(current_app.config["DB_PATH"])


def _ua_client():
    from .parsers.ukrainealarm.client import UkraineAlarmClient

    return UkraineAlarmClient(current_app.config["UKRAINEALARM_TOKEN"])


def _echo(data) -> None:
    click.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _date(value: str) -> date:
    return date.fromisoformat(value)


def register(app: Flask) -> None:
    # ------------------------------------------------------------ regions
    @app.cli.group()
    def regions():
        """Region id/slug -> place name mapping."""

    @regions.command("sync")
    @click.option("--skip-ukrainealarm", is_flag=True, help="Only sync eTryvoga (no token needed).")
    def regions_sync(skip_ukrainealarm):
        """Load eTryvoga regions and add ukrainealarm ids missing from server/utils/states.json."""
        from .parsers.etryvoga.client import EtryvogaClient
        from .utils import regions as reg

        conn = _conn()
        with transaction(conn):
            reg.ensure_seeded(conn)
            n = reg.sync_etryvoga(conn, EtryvogaClient(current_app.config["ETRYVOGA_BASE_URL"]).regions())
            added = [] if skip_ukrainealarm else reg.sync_ukrainealarm(conn, _ua_client().regions())
        _echo({"etryvoga_regions": n, "ukrainealarm_added": added})

    # ------------------------------------------------------------ live sources
    @app.cli.group()
    def poll():
        """Pollers (they also run in the app's background jobs)."""

    @poll.command("etryvoga")
    def poll_etryvoga():
        """Poll eTryvoga once, for debugging (the app polls every POLL_SECONDS)."""
        from .parsers.etryvoga.client import EtryvogaClient
        from .parsers.etryvoga.poller import poll_once

        _echo(poll_once(_conn(), EtryvogaClient(current_app.config["ETRYVOGA_BASE_URL"])))

    @app.cli.group()
    def ukrainealarm():
        """ukrainealarm API."""

    @ukrainealarm.command("webhook")
    @click.argument("action", type=click.Choice(["subscribe", "update", "unsubscribe"]))
    @click.argument("url", required=False)
    def ua_webhook(action, url):
        """Subscribe/update/unsubscribe the webhook URL, e.g. https://<domain>/alerts/webhook/ukrainealarm"""
        method = {"subscribe": "POST", "update": "PATCH", "unsubscribe": "DELETE"}[action]
        if action != "unsubscribe" and not url:
            raise click.UsageError("URL is required")
        click.echo(_ua_client().webhook(method, url) or "OK")

    @app.cli.command("reconcile")
    @click.option("--date", "day", type=_date, default=None, help="YYYY-MM-DD, default yesterday (UTC).")
    def reconcile_cmd(day):
        """Compare dateHistory for a day with the alerts built from webhooks (report only)."""
        from .parsers.ukrainealarm.reconcile import reconcile
        from .utils.timeutil import now_utc

        _echo(reconcile(_conn(), _ua_client(), day or (now_utc() - timedelta(days=1)).date()))

    # ------------------------------------------------------------ backfill
    @app.cli.group()
    def backfill():
        """One-time imports. Each is safe to re-run."""

    @backfill.command("import-csv")
    @click.option("--datasets-dir", type=click.Path(exists=True, file_okay=False, path_type=Path), default=None)
    def backfill_import_csv(datasets_dir):
        """Load the existing datasets/*_uk.csv (Telegram-era history)."""
        from .backfill import import_csv

        d = datasets_dir or import_csv.DATASETS_DIR
        conn = _conn()
        _echo({
            "official_added": import_csv.import_official(conn, d / "official_data_uk.csv"),
            "volunteer_added": import_csv.import_volunteer(conn, d / "volunteer_data_uk.csv"),
        })

    @backfill.command("date-history")
    @click.option("--from", "start", type=_date, required=True)
    @click.option("--to", "end", type=_date, required=True)
    @click.option("--sleep", "sleep_seconds", type=int, default=60, show_default=True)
    def backfill_date_history(start, end, sleep_seconds):
        """Fetch ukrainealarm dateHistory day by day, then rebuild."""
        from .backfill import date_history
        from .backfill.rebuild import rebuild

        conn = _conn()
        fetched = date_history.fetch_range(conn, _ua_client(), start, end, sleep_seconds=sleep_seconds)
        _echo({"fetched_days": [d.isoformat() for d in fetched], "rebuild": rebuild(conn)})

    @backfill.command("webhooks")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    def backfill_webhooks(path):
        """Import a webhook JSONL log, then rebuild."""
        from .backfill import webhooks_jsonl
        from .backfill.rebuild import rebuild

        conn = _conn()
        _echo({"import": webhooks_jsonl.import_file(conn, path), "rebuild": rebuild(conn)})

    @backfill.command("etryvoga-csv")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    def backfill_etryvoga_csv(path):
        """Import an eTryvoga event export (siren/cancel per area), then rebuild."""
        from .backfill import etryvoga_csv
        from .backfill.rebuild import rebuild

        conn = _conn()
        _echo({"import": etryvoga_csv.import_file(conn, path), "rebuild": rebuild(conn)})

    @backfill.command("infer-levels")
    @click.option("--validate", "validate_range", default=None,
                  help="START..END (YYYY-MM-DD): measure agreement on webhook alerts instead of filling the gap.")
    def backfill_infer_levels(validate_range):
        """Fill Yellow/Red for the dateHistory gap from eTryvoga."""
        from .backfill import infer_levels

        conn = _conn()
        if validate_range:
            start, end = validate_range.split("..")
            _echo(infer_levels.validate(conn, f"{_date(start)} 00:00:00+00:00", f"{_date(end)} 00:00:00+00:00"))
        else:
            _echo(infer_levels.infer(conn))

    @app.cli.command("rebuild")
    def rebuild_cmd():
        """Recompute all derived alerts from imported CSV rows + raw events."""
        from .backfill.rebuild import rebuild

        _echo(rebuild(_conn()))

    # ------------------------------------------------------------ export
    @app.cli.command("export")
    @click.option("--out", type=click.Path(file_okay=False, path_type=Path), required=True)
    def export_cmd(out):
        """Write the four CSVs to a directory (what the GitHub Action fetches over SSH)."""
        from .exporters.csv_export import export_all

        _echo(export_all(_conn(), out))
