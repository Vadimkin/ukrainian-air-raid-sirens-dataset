from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import click
from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from . import config
from .utils.db import connect, set_meta, transaction
from .utils.regions import ensure_seeded
from .utils.timeutil import now_str


def _started_by_cli_command() -> bool:
    """True for `flask <command>` other than `flask run`: those must not start background jobs."""
    ctx = click.get_current_context(silent=True)
    if ctx is None:
        return False
    while ctx.parent is not None and ctx.info_name != "run":
        ctx = ctx.parent
    return ctx.info_name != "run" and getattr(ctx, "invoked_subcommand", None) != "run"


def create_app(test_config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(config.load())
    if test_config:
        app.config.update(test_config)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    conn = connect(app.config["DB_PATH"])
    try:
        with transaction(conn):
            ensure_seeded(conn)
            set_meta(conn, "app_started_at", now_str())
    finally:
        conn.close()

    pubkey_path = app.config["UKRAINEALARM_WEBHOOK_PUBKEY_PATH"]
    if pubkey_path:
        from .parsers.ukrainealarm.signature import load_public_key

        app.extensions["ukrainealarm_pubkey"] = load_public_key(Path(pubkey_path).read_bytes())

    from .routes import bp

    app.register_blueprint(bp, url_prefix="/alerts")

    from .cli import register

    register(app)

    if app.config["SCHEDULER_ENABLED"] and not _started_by_cli_command():
        from .scheduler import init_scheduler

        init_scheduler(app)
    return app
