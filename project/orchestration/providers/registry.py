"""Fallback search chain — tries providers in order until one succeeds."""

from __future__ import annotations

import logging

from project.config import AppConfig
from project.orchestration.providers.arxiv import ArxivSearchProvider
from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.part_number import looks_like_ic_part
from project.orchestration.providers.duckduckgo import DuckDuckGoSearchProvider
from project.orchestration.providers.github_search import GitHubSearchProvider
from project.orchestration.providers.manufacturer import ManufacturerSearchProvider
from project.orchestration.providers.openalex import OpenAlexSearchProvider
from project.orchestration.providers.patents_search import PatentsSearchProvider
from project.orchestration.providers.searxng import SearXNGSearchProvider

logger = logging.getLogger(__name__)

PROVIDER_CLASSES: dict[str, type[SearchProvider]] = {
    "manufacturer": ManufacturerSearchProvider,
    "duckduckgo": DuckDuckGoSearchProvider,
    "searxng": SearXNGSearchProvider,
    "github": GitHubSearchProvider,
    "openalex": OpenAlexSearchProvider,
    "arxiv": ArxivSearchProvider,
    "patents": PatentsSearchProvider,
}


class FallbackSearchChain:
    """
    Try search providers in configured order.
    On failure, automatically fall back to the next free provider.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._providers: list[SearchProvider] = []
        for name in config.orchestration.search_providers:
            cls = PROVIDER_CLASSES.get(name)
            if cls:
                self._providers.append(cls(config))
            else:
                logger.warning("Unknown search provider: %s", name)

    async def close(self) -> None:
        for provider in self._providers:
            await provider.close()

    async def search(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
        min_hits: int = 1,
    ) -> tuple[list[SearchHit], list[SearchResult]]:
        """
        Search with automatic fallback.

        Returns (merged_hits, attempt_log).
        """
        attempts: list[SearchResult] = []
        all_hits: list[SearchHit] = []
        seen_urls: set[str] = set()

        for provider in self._providers:
            result = await provider.search(query, manufacturer=manufacturer, limit=limit)
            attempts.append(result)
            if result.success and result.hits:
                logger.info(
                    "Search OK via %s for %r: %d hits",
                    result.provider,
                    query,
                    len(result.hits),
                )
                for hit in result.hits:
                    if hit.part_number and not looks_like_ic_part(hit.part_number, query):
                        continue
                    key = hit.url or hit.title or hit.part_number
                    if key not in seen_urls:
                        seen_urls.add(key)
                        all_hits.append(hit)
                if len(all_hits) >= min_hits:
                    return all_hits[:limit], attempts
            else:
                logger.info(
                    "Search fallback: %s failed for %r (%s)",
                    result.provider,
                    query,
                    result.error or "no hits",
                )

        return all_hits[:limit], attempts
