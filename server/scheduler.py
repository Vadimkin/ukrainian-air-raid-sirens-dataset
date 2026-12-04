"""Background jobs inside the Flask process (Flask-APScheduler):

- poll_etryvoga: every POLL_SECONDS (30 s)
- reconcile:     daily at RECONCILE_AT (UTC) for yesterday, if UKRAINEALARM_TOKEN is set

Only one process may run them: an exclusive lock on <DB_PATH>.scheduler.lock is taken first.
A second process (or a second create_app() in the same process) serves HTTP only.
"""

from __future__ import annotations

import fcntl
import logging
import sqlite3
from datetime import timedelta
from typing import Callable, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask
from flask_apscheduler import APScheduler

from .utils.db import connect, set_meta, transaction
from .utils.timeutil import now_str, now_utc

logger = logging.getLogger(__name__)


def _job(app: Flask, name: str, fn: Callable[[sqlite3.Connection], object]) -> Callable[[], None]:
    def run() -> None:
        with app.app_context():
            conn = connect(app.config["DB_PATH"])
            try:
                fn(conn)
                with transaction(conn):
                    set_meta(conn, f"job_ok_{name}", now_str())
                    set_meta(conn, f"job_error_{name}", None)
            except Exception as exc:
                logger.exception("Job %s failed", name)
                with transaction(conn):
                    set_meta(conn, f"job_error_{name}", f"{now_str()} {type(exc).__name__}: {exc}")
            finally:
                conn.close()

    run.__name__ = f"job_{name}"
    return run


def _acquire_lock(app: Flask) -> bool:
    handle = open(f"{app.config['DB_PATH']}.scheduler.lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return False
    app.extensions["scheduler_lock"] = handle  # keep open (and locked) for the life of the process
    return True


def init_scheduler(app: Flask) -> Optional[APScheduler]:
    if not _acquire_lock(app):
        logger.info("Another process runs the background jobs; this one serves HTTP only")
        return None

    from .parsers.etryvoga.client import EtryvogaClient
    from .parsers.etryvoga.poller import poll_once

    scheduler = APScheduler(scheduler=BackgroundScheduler(timezone="UTC"))
    scheduler.init_app(app)

    if app.config["ETRYVOGA_BASE_URL"]:
        etryvoga = EtryvogaClient(app.config["ETRYVOGA_BASE_URL"])
        scheduler.add_job(
            id="poll_etryvoga", func=_job(app, "poll_etryvoga", lambda conn: poll_once(conn, etryvoga)),
            trigger="interval", seconds=app.config["POLL_SECONDS"], next_run_time=now_utc(),
            max_instances=1, coalesce=True,
        )
    else:
        logger.warning("ETRYVOGA_BASE_URL not set: eTryvoga polling is disabled")

    if app.config["UKRAINEALARM_TOKEN"]:
        from .parsers.ukrainealarm.client import UkraineAlarmClient
        from .parsers.ukrainealarm.reconcile import reconcile

        def reconcile_yesterday(conn):
            client = UkraineAlarmClient(app.config["UKRAINEALARM_TOKEN"])
            reconcile(conn, client, (now_utc() - timedelta(days=1)).date())

        hour, minute = (int(x) for x in app.config["RECONCILE_AT"].split(":"))
        scheduler.add_job(
            id="reconcile", func=_job(app, "reconcile", reconcile_yesterday),
            trigger="cron", hour=hour, minute=minute, max_instances=1, coalesce=True, misfire_grace_time=3600,
        )
    else:
        logger.warning("UKRAINEALARM_TOKEN not set: nightly reconcile is disabled")

    scheduler.start()
    app.extensions["alerts_scheduler"] = scheduler
    logger.info("Background jobs started: %s", [job.id for job in scheduler.get_jobs()])
    return scheduler
