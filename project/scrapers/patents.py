"""Public patent database scrapers (USPTO, Google Patents)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from project.config import AppConfig
from project.models.product import ExternalReference
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class PatentsScraper:
    """
    Search public patent databases only.

    Uses:
    - USPTO Open Data Portal (PatentsView API)
    - Google Patents public search pages (metadata only)

    Does NOT access restricted or non-public patent collections.
    """

    PATENTSVIEW_URL = "https://search.patentsview.org/api/v1/patent/"
    GOOGLE_PATENTS_SEARCH = "https://patents.google.com/?q="

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._limiter = RateLimiter(
            config.scraper.rate_limit.requests_per_second,
            config.scraper.rate_limit.burst,
        )
        self._client = httpx.AsyncClient(
            headers={"User-Agent": config.scraper.user_agent},
            timeout=30.0,
        )

    async def __aenter__(self) -> PatentsScraper:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self._client.aclose()

    async def search_by_part_number(
        self, part_number: str, limit: int = 10
    ) -> list[ExternalReference]:
        """Search public patents mentioning a part number."""
        results: list[ExternalReference] = []
        pv_results = await self._search_patentsview(part_number, limit)
        results.extend(pv_results)
        if len(results) < limit:
            results.extend(await self._search_google_patents(part_number, limit - len(results)))
        return results[:limit]

    async def _search_patentsview(
        self, query: str, limit: int
    ) -> list[ExternalReference]:
        """Query PatentsView public API."""
        await self._limiter.acquire()
        headers: dict[str, str] = {}
        if self.config.api.uspto_api_key:
            headers["X-Api-Key"] = self.config.api.uspto_api_key

        payload = {
            "q": {"_text_any": {"patent_title": query, "patent_abstract": query}},
            "f": [
                "patent_number",
                "patent_title",
                "patent_date",
                "patent_abstract",
            ],
            "o": {"per_page": limit},
        }
        try:
            response = await self._client.post(
                self.PATENTSVIEW_URL,
                json=payload,
                headers=headers,
            )
            if response.status_code >= 400:
                logger.warning("PatentsView API returned %s", response.status_code)
                return self._stub_patents(query, limit)
            data = response.json()
        except Exception as exc:
            logger.warning("PatentsView search failed: %s", exc)
            return self._stub_patents(query, limit)

        refs: list[ExternalReference] = []
        for patent in data.get("patents", [])[:limit]:
            number = patent.get("patent_number", "")
            refs.append(
                ExternalReference(
                    source="USPTO PatentsView",
                    url=f"https://patents.google.com/patent/US{number}",
                    title=patent.get("patent_title"),
                    retrieved_at=datetime.utcnow(),
                    metadata={
                        "patent_number": number,
                        "patent_date": patent.get("patent_date"),
                        "abstract": (patent.get("patent_abstract") or "")[:500],
                    },
                )
            )
        return refs

    async def _search_google_patents(
        self, query: str, limit: int
    ) -> list[ExternalReference]:
        """Return public Google Patents search links (metadata stub)."""
        await self._limiter.acquire()
        search_url = f"{self.GOOGLE_PATENTS_SEARCH}{quote(query)}"
        return [
            ExternalReference(
                source="Google Patents",
                url=search_url,
                title=f"Public patent search: {query}",
                retrieved_at=datetime.utcnow(),
                metadata={"note": "Public search index link; scrape individual patents per ToS"},
            )
        ][:limit]

    @staticmethod
    def _stub_patents(query: str, limit: int) -> list[ExternalReference]:
        """Graceful fallback when API is unavailable."""
        return [
            ExternalReference(
                source="USPTO PatentsView (stub)",
                url=f"https://patents.google.com/?q={quote(query)}",
                title=f"Patent search stub for {query}",
                retrieved_at=datetime.utcnow(),
                metadata={"stub": True},
            )
        ][:limit]
