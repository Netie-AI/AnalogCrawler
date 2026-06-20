"""USPTO PatentsView search — free public API."""

from __future__ import annotations

import logging

import httpx

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class PatentsSearchProvider(SearchProvider):
    name = "patents"

    PATENTSVIEW_URL = "https://search.patentsview.org/api/v1/patent/"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._limiter = RateLimiter(0.5, burst=2)
        headers = {"User-Agent": config.scraper.user_agent}
        if config.api.uspto_api_key:
            headers["X-Api-Key"] = config.api.uspto_api_key
        self._client = httpx.AsyncClient(headers=headers, timeout=20.0)

    async def close(self) -> None:
        await self._client.aclose()

    async def search(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
    ) -> SearchResult:
        await self._limiter.acquire()
        try:
            payload = {
                "q": {"_text_any": {"patent_title": query, "patent_abstract": query}},
                "f": ["patent_id", "patent_title", "patent_date"],
                "o": {"size": limit},
            }
            response = await self._client.post(self.PATENTSVIEW_URL, json=payload)
            if response.status_code != 200:
                return SearchResult(
                    provider=self.name,
                    hits=[],
                    success=False,
                    error=f"HTTP {response.status_code}",
                )
            data = response.json()
            hits: list[SearchHit] = []
            for patent in data.get("patents", [])[:limit]:
                pid = patent.get("patent_id", "")
                title = patent.get("patent_title", "")
                hits.append(
                    SearchHit(
                        title=title,
                        url=f"https://patents.google.com/patent/US{pid}",
                        snippet=f"US patent {pid}",
                        part_number=query.upper(),
                        source=self.name,
                        score=0.4,
                        metadata={"patent_id": pid},
                    )
                )
            return SearchResult(provider=self.name, hits=hits, success=len(hits) > 0)
        except Exception as exc:
            logger.warning("Patents search failed for %r: %s", query, exc)
            return SearchResult(provider=self.name, hits=[], success=False, error=str(exc))
