"""Ad creatives. File placeholders here; remote/VAST in the commercial repo."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

import httpx

from talking.config import PROJECT_DIR

DEFAULT_SPOTS = PROJECT_DIR / "assets" / "ads" / "spots.json"


class AdSource(Protocol):
    def spots(self, user_id: str, n: int = 2) -> list[dict]: ...


class FileAdSource:
    """Open-core placeholders from assets/ads/spots.json."""

    def __init__(self, path: Path | None = None):
        self.path = path or DEFAULT_SPOTS

    def spots(self, user_id: str, n: int = 2) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            data = {"spots": []}
        rows = data.get("spots") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            rows = []
        out = []
        for row in rows[:n]:
            if not isinstance(row, dict):
                continue
            out.append({
                "id": str(row.get("id") or f"spot-{len(out)}")[:64],
                "duration_s": int(row.get("duration_s") or 30),
                "skip_after_s": int(row.get("skip_after_s") or 15),
                "kind": str(row.get("kind") or "placeholder")[:32],
                "title_en": str(row.get("title_en") or "Ad")[:80],
                "title_ru": str(row.get("title_ru") or "Реклама")[:80],
                "bg": str(row.get("bg") or "#2ad4c6")[:16],
                "video": str(row.get("video") or "")[:500],
            })
        while len(out) < n:
            out.append({
                "id": f"placeholder-{len(out)}", "duration_s": 30, "skip_after_s": 15,
                "kind": "placeholder", "title_en": "Test spot", "title_ru": "Тест",
                "bg": "#2ad4c6", "video": "",
            })
        return out[:n]


class RemoteAdSource:
    """HTTP hook for a proprietary ad decisioning service. No keys in this repo."""

    def __init__(self, url: str, token: str = "", timeout: float = 4.0, fallback: AdSource | None = None):
        self.url = (url or "").rstrip("/")
        self.token = token
        self.timeout = timeout
        self.fallback = fallback or FileAdSource()

    def spots(self, user_id: str, n: int = 2) -> list[dict]:
        if not self.url:
            return self.fallback.spots(user_id, n)
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.get(f"{self.url}/v1/ads/spots", params={"n": n}, headers=headers)
                r.raise_for_status()
                data = r.json()
        except Exception:
            return self.fallback.spots(user_id, n)
        rows = data.get("spots") if isinstance(data, dict) else data
        if not isinstance(rows, list) or not rows:
            return self.fallback.spots(user_id, n)
        out = []
        for i, row in enumerate(rows[:n]):
            if not isinstance(row, dict):
                continue
            out.append({
                "id": str(row.get("id") or f"r{i}")[:64],
                "duration_s": int(row.get("duration_s") or 30),
                "skip_after_s": int(row.get("skip_after_s") or 15),
                "kind": str(row.get("kind") or "remote")[:32],
                "title_en": str(row.get("title_en") or "Ad")[:80],
                "title_ru": str(row.get("title_ru") or "Реклама")[:80],
                "bg": str(row.get("bg") or "#2ad4c6")[:16],
                "video": str(row.get("video") or row.get("url") or "")[:500],
            })
        return out or self.fallback.spots(user_id, n)


def build_ad_source(settings) -> AdSource:
    url = (getattr(settings, "ads_source_url", "") or "").strip()
    token = (getattr(settings, "ads_source_token", "") or "").strip()
    files = FileAdSource()
    if url:
        return RemoteAdSource(url, token=token, fallback=files)
    return files
