from __future__ import annotations

import logging
import time
from datetime import date
from typing import Callable, Optional

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.ukrainealarm.com"
USER_AGENT = "air-raid-sirens-dataset/1.0"


class UkraineAlarmClient:
    def __init__(self, token: str, base_url: str = BASE_URL, timeout: int = 30,
                 sleep: Callable[[float], None] = time.sleep):
        if not token:
            raise RuntimeError("UKRAINEALARM_TOKEN is not set")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers.update({"Authorization": token, "User-Agent": USER_AGENT, "Accept": "application/json"})

    def _request(self, method: str, path: str, retries: int = 3, **kwargs) -> requests.Response:
        """The API answers 429 with Retry-After when called too often (about 1 request/minute per key)."""
        for attempt in range(retries + 1):
            response = self.session.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
            if response.status_code != 429 or attempt == retries:
                break
            wait = int(response.headers.get("Retry-After") or 60)
            logger.warning("ukrainealarm 429 on %s, retrying in %ss", path, wait)
            self.sleep(min(wait, 300))
        response.raise_for_status()
        return response

    def regions(self) -> dict:
        return self._request("GET", "/api/v3/regions").json()

    def date_history(self, day: date) -> tuple[str, list]:
        """Returns (raw body, parsed list) for GET /api/v3/alerts/dateHistory?date=YYYYMMDD."""
        response = self._request("GET", "/api/v3/alerts/dateHistory", params={"date": day.strftime("%Y%m%d")})
        return response.text, response.json()

    def webhook(self, method: str, url: Optional[str] = None) -> str:
        """method: POST (subscribe), PATCH (update URL) or DELETE (unsubscribe)."""
        body = {"webHookUrl": url} if url else None
        return self._request(method, "/api/v3/webhook", json=body).text
