from __future__ import annotations

import json
import logging
import os

from flask import Blueprint, current_app, g, jsonify, request

from .utils.db import connect
from .utils.timeutil import now_utc, parse_ts

logger = logging.getLogger(__name__)

bp = Blueprint("alerts", __name__)


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


@bp.teardown_app_request
def _close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@bp.post("/webhook/ukrainealarm")
def ukrainealarm_webhook():
    from .parsers.ukrainealarm.events import ingest_webhook
    from .parsers.ukrainealarm.signature import SignatureError, verify

    raw = request.get_data(cache=False)
    sig_ok = None
    if current_app.config["WEBHOOK_VERIFY_SIGNATURE"]:
        public_key = current_app.extensions.get("ukrainealarm_pubkey")
        if public_key is None:
            logger.error("Webhook received but UKRAINEALARM_WEBHOOK_PUBKEY_PATH is not set")
            return jsonify(error="signature key not configured"), 503
        try:
            verify(public_key, request.headers, raw)
        except SignatureError as exc:
            logger.warning("Rejected webhook from %s: %s", request.remote_addr, exc)
            return jsonify(error="invalid signature"), 401
        sig_ok = True

    try:
        body = raw.decode("utf-8")
        headers = {
            "key_id": request.headers.get("X-Webhook-Key-Id"),
            "webhook_ts": request.headers.get("X-Webhook-Timestamp"),
            "ip": request.remote_addr,
        }
        action = ingest_webhook(get_db(), body, headers=headers, sig_ok=sig_ok)
    except (UnicodeDecodeError, ValueError, KeyError) as exc:
        logger.warning("Bad webhook body: %s", exc)
        return jsonify(error="bad body"), 400
    return jsonify(status=action)


def _age(value):
    ts = parse_ts(value) if value else None
    return None if ts is None else int((now_utc() - ts).total_seconds())


@bp.get("/health")
def health():
    """Is the server receiving webhooks and polling eTryvoga? 200 if yes, 503 with problems if not."""
    conn = get_db()
    cfg = current_app.config
    meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
    started_age = _age(meta.get("app_started_at"))
    problems = []

    def check(name, key, limit, required=True):
        age = _age(meta.get(key))
        # Before the first event, measure from app start so a fresh deploy is not reported as broken.
        effective = age if age is not None else started_age
        if required and effective is not None and effective > limit:
            problems.append(f"{name}: last {'never' if age is None else f'{age}s ago'} (limit {limit}s)")
        return age

    status = {
        "last_webhook_at": meta.get("last_webhook_at"),
        "webhook_age_s": check("webhook", "last_webhook_at", cfg["HEALTH_MAX_WEBHOOK_AGE"]),
        "last_poll_at": meta.get("last_poll_at"),
        "poll_age_s": check("etryvoga poll", "last_poll_at", cfg["HEALTH_MAX_POLL_AGE"],
                            required=cfg["SCHEDULER_ENABLED"] and bool(cfg["ETRYVOGA_BASE_URL"])),
        "job_errors": {k: v for k, v in meta.items() if k.startswith("job_error_") and v},
        "last_reconcile": json.loads(meta["last_reconcile"]) if meta.get("last_reconcile") else None,
        "open_alerts": {
            row["dataset"]: row["n"]
            for row in conn.execute(
                "SELECT dataset, COUNT(*) AS n FROM alerts WHERE finished_at IS NULL GROUP BY dataset"
            )
        },
        "db_size_bytes": os.path.getsize(cfg["DB_PATH"]) if os.path.exists(cfg["DB_PATH"]) else None,
        "scheduler_running": bool(current_app.extensions.get("scheduler_lock")),
    }
    status["ok"] = not problems
    status["problems"] = problems
    return jsonify(status), (200 if not problems else 503)
