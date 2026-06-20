"""OpenAlex scholarly search — free, no API key."""

from __future__ import annotations

import logging

import httpx

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class OpenAlexSearchProvider(SearchProvider):
    name = "openalex"

    API_URL = "https://api.openalex.org/works"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._limiter = RateLimiter(1.0, burst=5)
        self._client = httpx.AsyncClient(
            headers={"User-Agent": f"mailto:acid-bot@{config.scraper.user_agent[:20]}"},
            timeout=20.0,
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
        await self._limiter.acquire()
        try:
            response = await self._client.get(
                self.API_URL,
                params={
                    "search": f"{query} analog integrated circuit",
                    "per_page": limit,
                    "filter": "type:article",
                },
            )
            response.raise_for_status()
            data = response.json()
            hits: list[SearchHit] = []
            for work in data.get("results", [])[:limit]:
                title = work.get("title") or work.get("display_name") or "Untitled"
                url = work.get("doi") or work.get("id", "")
                if work.get("open_access", {}).get("oa_url"):
                    url = work["open_access"]["oa_url"]
                abstract = work.get("abstract_inverted_index")
                snippet = "academic paper"
                if isinstance(abstract, dict) and abstract:
                    snippet = " ".join(sorted(abstract.keys()))[:200]
                hits.append(
                    SearchHit(
                        title=str(title),
                        url=str(url or ""),
                        snippet=snippet,
                        part_number=query.upper(),
                        source=self.name,
                        score=0.5,
                        metadata={"doi": work.get("doi"), "year": work.get("publication_year")},
                    )
                )
            return SearchResult(provider=self.name, hits=hits, success=len(hits) > 0)
        except Exception as exc:
            logger.warning("OpenAlex search failed for %r: %s", query, exc)
            return SearchResult(provider=self.name, hits=[], success=False, error=str(exc))
