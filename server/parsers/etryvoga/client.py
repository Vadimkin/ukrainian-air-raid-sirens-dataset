from __future__ import annotations

import requests

USER_AGENT = "air-raid-sirens-dataset/1.0"


class EtryvogaClient:
    def __init__(self, base_url: str, timeout: int = 20):
        if not base_url:
            raise RuntimeError("ETRYVOGA_BASE_URL is not set (put it in .env)")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

    def _get(self, path: str, **params):
        response = self.session.get(f"{self.base_url}{path}", params=params or None, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def map_alerts(self) -> dict:
        """{"updatedAt": ..., "districts": [{slug, title, titleEn, status: siren|cancel, statusAt, alertLevel}]}"""
        return self._get("/api/v3/map/alerts")

    def regions(self) -> list:
        """[{slug, name, districts: [{slug, name, cities: [{slug, name}]}]}]"""
        return self._get("/api/v4/notification/region")

    def notifications(self, region_slug: str) -> list:
        """Latest events (max 80): [{type: SIREN|CANCEL|DRONE|..., createdAt, region, alertLevel, title, body}]"""
        return self._get("/api/v1/notification", region=region_slug)
