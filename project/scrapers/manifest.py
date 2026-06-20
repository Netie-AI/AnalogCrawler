"""Manifest-first scrape tracking (Digital Crawler pattern)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def content_addressable_name(url: str, suffix: str = "") -> str:
    """Stable filename: {host}_{sha256(url)[:12]}{suffix}."""
    host = urlparse(url).netloc.replace(".", "_") or "unknown"
    digest = hashlib.sha256(url.encode()).hexdigest()[:12]
    return f"{host}_{digest}{suffix}"


class ScrapeManifest:
    """
    Track every HTTP fetch and download with status, path, and timestamps.

    Enables auditability, incremental re-runs, and failure visibility.
    """

    def __init__(self, manifest_dir: Path) -> None:
        self.manifest_dir = manifest_dir
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = manifest_dir / "scrape_manifest.json"
        self._records: list[dict] = []
        self._url_index: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        if not self.manifest_path.exists():
            return
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            self._records = data.get("records", [])
            self._url_index = {r["url"]: i for i, r in enumerate(self._records) if "url" in r}
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Could not load scrape manifest: %s", exc)

    def record(
        self,
        url: str,
        status: str,
        *,
        manufacturer: str | None = None,
        part_number: str | None = None,
        content_type: str | None = None,
        path: Path | None = None,
        bytes_count: int | None = None,
        error: str | None = None,
        skipped: bool = False,
    ) -> None:
        entry = {
            "url": url,
            "status": status,
            "manufacturer": manufacturer,
            "part_number": part_number,
            "content_type": content_type,
            "path": str(path) if path else None,
            "bytes": bytes_count,
            "error": error,
            "skipped": skipped,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        if url in self._url_index:
            self._records[self._url_index[url]] = entry
        else:
            self._url_index[url] = len(self._records)
            self._records.append(entry)

    def get_cached_path(self, url: str) -> Path | None:
        """Return existing download path if previously fetched successfully."""
        idx = self._url_index.get(url)
        if idx is None:
            return None
        record = self._records[idx]
        if record.get("status") != "ok":
            return None
        path_str = record.get("path")
        if not path_str:
            return None
        path = Path(path_str)
        return path if path.exists() else None

    def save(self) -> None:
        stats = {
            "updated_at": datetime.now(UTC).isoformat(),
            "total": len(self._records),
            "ok": sum(1 for r in self._records if r.get("status") == "ok"),
            "error": sum(1 for r in self._records if r.get("status") == "error"),
            "skipped": sum(1 for r in self._records if r.get("skipped")),
        }
        payload = {"stats": stats, "records": self._records}
        self.manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @property
    def stats(self) -> dict:
        return {
            "total": len(self._records),
            "ok": sum(1 for r in self._records if r.get("status") == "ok"),
            "error": sum(1 for r in self._records if r.get("status") == "error"),
        }
