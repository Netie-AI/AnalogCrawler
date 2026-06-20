"""Base scraper with robots.txt compliance, rate limiting, and retries."""

from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from project.config import AppConfig, ScraperConfig
from project.models.product import ProductCreate
from project.scrapers.manifest import ScrapeManifest, content_addressable_name

logger = logging.getLogger(__name__)


class RateLimitError(Exception):
    """Raised when server returns HTTP 429."""


class RobotsCache:
    """Cache robots.txt parsers per origin."""

    def __init__(self) -> None:
        self._cache: dict[str, RobotFileParser] = {}

    async def can_fetch(
        self,
        client: httpx.AsyncClient,
        url: str,
        user_agent: str,
    ) -> bool:
        """Return True if robots.txt permits fetching the URL."""
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._cache:
            rp = RobotFileParser()
            robots_url = urljoin(origin, "/robots.txt")
            try:
                response = await client.get(robots_url, timeout=10.0)
                if response.status_code == 200:
                    rp.parse(response.text.splitlines())
                else:
                    rp.parse([])
            except Exception as exc:
                logger.warning("Failed to fetch robots.txt for %s: %s", origin, exc)
                rp.parse([])
            self._cache[origin] = rp
        return self._cache[origin].can_fetch(user_agent, url)


class RateLimiter:
    """Simple token-bucket style async rate limiter."""

    def __init__(self, requests_per_second: float, burst: int = 5) -> None:
        self._interval = 1.0 / max(requests_per_second, 0.01)
        self._burst = burst
        self._tokens = float(burst)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_refill
            self._tokens = min(self._burst, self._tokens + elapsed / self._interval)
            self._last_refill = now
            if self._tokens < 1.0:
                wait_time = (1.0 - self._tokens) * self._interval
                await asyncio.sleep(wait_time)
                self._tokens = 0.0
            else:
                self._tokens -= 1.0


class BaseScraper(ABC):
    """
    Base class for manufacturer scrapers.

    Only crawls publicly available documentation. Respects robots.txt,
    rate limits, and copyright/access restrictions.
    """

    manufacturer: str = "Unknown"
    base_url: str = ""

    def __init__(self, config: AppConfig, manifest: ScrapeManifest | None = None) -> None:
        self.config = config
        self.scraper_config: ScraperConfig = config.scraper
        self._robots = RobotsCache()
        self._limiter = RateLimiter(
            config.scraper.rate_limit.requests_per_second,
            config.scraper.rate_limit.burst,
        )
        self._client: httpx.AsyncClient | None = None
        self._manifest = manifest

    async def __aenter__(self) -> BaseScraper:
        self._client = httpx.AsyncClient(
            headers={"User-Agent": self.scraper_config.user_agent},
            follow_redirects=True,
            timeout=30.0,
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Scraper must be used as async context manager")
        return self._client

    async def fetch_url(
        self, url: str, *, part_number: str | None = None, record_fetch: bool = True
    ) -> httpx.Response:
        """Fetch URL with robots.txt check, rate limiting, retries, and manifest tracking."""
        if self.scraper_config.respect_robots_txt:
            allowed = await self._robots.can_fetch(
                self.client, url, self.scraper_config.user_agent
            )
            if not allowed:
                if record_fetch:
                    self._record(url, "blocked", part_number=part_number, error="robots.txt disallows")
                raise PermissionError(f"robots.txt disallows fetching: {url}")

        await self._limiter.acquire()
        try:
            response = await self._fetch_with_retry(url)
            if record_fetch:
                self._record(
                    url,
                    "ok",
                    part_number=part_number,
                    content_type=response.headers.get("content-type"),
                    bytes_count=len(response.content),
                )
            return response
        except Exception as exc:
            if record_fetch:
                self._record(url, "error", part_number=part_number, error=str(exc))
            raise

    @retry(
        retry=retry_if_exception_type(
            (httpx.HTTPError, httpx.TimeoutException, RateLimitError)
        ),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        reraise=True,
    )
    async def _fetch_with_retry(self, url: str) -> httpx.Response:
        response = await self.client.get(url)
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After", "5"))
            logger.warning("Rate limited on %s; sleeping %.0fs", url, retry_after)
            await asyncio.sleep(retry_after)
            raise RateLimitError(f"429 on {url}")
        response.raise_for_status()
        return response

    async def download_file(
        self,
        url: str,
        dest: Path | None = None,
        *,
        part_number: str | None = None,
    ) -> Path:
        """Download a public file with content-addressable naming and idempotent skip."""
        if self._manifest:
            cached = self._manifest.get_cached_path(url)
            if cached is not None:
                self._record(
                    url, "ok", part_number=part_number, path=cached,
                    bytes_count=cached.stat().st_size, skipped=True,
                )
                return cached

        response = await self.fetch_url(url, part_number=part_number, record_fetch=False)
        if dest is None:
            parsed_path = Path(urlparse(url).path)
            suffix = parsed_path.suffix or ".bin"
            filename = content_addressable_name(url, suffix)
            dest = self.scraper_config.download_dir / self.manufacturer / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)
        self._record(
            url, "ok", part_number=part_number, path=dest,
            bytes_count=len(response.content),
        )
        logger.info("Downloaded %s -> %s", url, dest)
        return dest

    def _record(
        self,
        url: str,
        status: str,
        *,
        part_number: str | None = None,
        content_type: str | None = None,
        path: Path | None = None,
        bytes_count: int | None = None,
        error: str | None = None,
        skipped: bool = False,
    ) -> None:
        if self._manifest is None:
            return
        self._manifest.record(
            url,
            status,
            manufacturer=self.manufacturer,
            part_number=part_number,
            content_type=content_type,
            path=path,
            bytes_count=bytes_count,
            error=error,
            skipped=skipped,
        )

    @abstractmethod
    async def search_products(self, query: str, limit: int = 25) -> list[ProductCreate]:
        """Search public product catalog for a query string."""

    @abstractmethod
    async def get_product(self, part_number: str) -> ProductCreate | None:
        """Fetch detailed product metadata from public pages."""

    def build_product_url(self, part_number: str) -> str:
        """Build canonical public product page URL."""
        return urljoin(self.base_url, part_number)
