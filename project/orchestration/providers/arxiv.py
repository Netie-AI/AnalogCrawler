"""arXiv API search — free, no API key."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET

import httpx

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


class ArxivSearchProvider(SearchProvider):
    name = "arxiv"

    API_URL = "https://export.arxiv.org/api/query"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._limiter = RateLimiter(0.5, burst=3)
        self._client = httpx.AsyncClient(timeout=20.0)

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
                    "search_query": f"all:{query}+AND+all:analog+circuit",
                    "start": 0,
                    "max_results": limit,
                },
            )
            response.raise_for_status()
            root = ET.fromstring(response.text)
            hits: list[SearchHit] = []
            for entry in root.findall("atom:entry", ATOM_NS)[:limit]:
                title = (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
                link_el = entry.find("atom:id", ATOM_NS)
                url = link_el.text if link_el is not None else ""
                summary = (entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or "")[:200]
                hits.append(
                    SearchHit(
                        title=title,
                        url=url,
                        snippet=summary,
                        part_number=query.upper(),
                        source=self.name,
                        score=0.45,
                    )
                )
            return SearchResult(provider=self.name, hits=hits, success=len(hits) > 0)
        except Exception as exc:
            logger.warning("arXiv search failed for %r: %s", query, exc)
            return SearchResult(provider=self.name, hits=[], success=False, error=str(exc))
