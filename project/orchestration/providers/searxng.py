"""SearXNG public instance search — free, no API key."""

from __future__ import annotations

import logging

import httpx

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class SearXNGSearchProvider(SearchProvider):
    name = "searxng"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._instances = config.orchestration.searxng_instances
        self._limiter = RateLimiter(0.3, burst=2)
        self._client = httpx.AsyncClient(
            headers={"User-Agent": config.scraper.user_agent, "Accept": "application/json"},
            follow_redirects=True,
            timeout=15.0,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def search(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
    ) -> SearchResult:
        site = ""
        if manufacturer == "ti":
            site = " site:ti.com"
        elif manufacturer == "run-ic":
            site = " site:run-ic.com"
        full_query = f"{query} datasheet{site}"
        errors: list[str] = []

        for instance in self._instances:
            await self._limiter.acquire()
            try:
                url = f"{instance.rstrip('/')}/search"
                response = await self._client.get(
                    url,
                    params={"q": full_query, "format": "json", "categories": "science,it"},
                )
                if response.status_code != 200:
                    errors.append(f"{instance}: HTTP {response.status_code}")
                    continue
                data = response.json()
                hits: list[SearchHit] = []
                for item in data.get("results", [])[:limit]:
                    hits.append(
                        SearchHit(
                            title=item.get("title", ""),
                            url=item.get("url", ""),
                            snippet=item.get("content", ""),
                            part_number=query.upper(),
                            manufacturer=manufacturer or "",
                            source=f"{self.name}:{instance}",
                            score=0.65,
                        )
                    )
                if hits:
                    return SearchResult(provider=self.name, hits=hits, success=True)
            except Exception as exc:
                errors.append(f"{instance}: {exc}")
                logger.debug("SearXNG instance failed %s: %s", instance, exc)

        return SearchResult(
            provider=self.name,
            hits=[],
            success=False,
            error="; ".join(errors) if errors else "no instances available",
        )
