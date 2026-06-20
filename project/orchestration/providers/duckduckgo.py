"""DuckDuckGo HTML search — free, no API key."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class DuckDuckGoSearchProvider(SearchProvider):
    name = "duckduckgo"

    DDG_HTML = "https://html.duckduckgo.com/html/"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._limiter = RateLimiter(0.5, burst=2)
        self._client = httpx.AsyncClient(
            headers={"User-Agent": config.scraper.user_agent},
            follow_redirects=True,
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
        site_filter = ""
        if manufacturer == "ti":
            site_filter = " site:ti.com"
        elif manufacturer == "run-ic":
            site_filter = " site:run-ic.com"
        full_query = f"{query} datasheet schematic{site_filter}"

        try:
            response = await self._client.post(
                self.DDG_HTML,
                data={"q": full_query, "b": "", "kl": "us-en"},
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            hits: list[SearchHit] = []
            for result in soup.select(".result")[:limit]:
                link = result.select_one(".result__a")
                snippet_el = result.select_one(".result__snippet")
                if not link:
                    continue
                url = link.get("href", "")
                title = link.get_text(strip=True)
                snippet = snippet_el.get_text(strip=True) if snippet_el else ""
                part_match = re.search(r"\b([A-Z]{1,4}\d{2,}[A-Z0-9-]*)\b", title + " " + snippet)
                hits.append(
                    SearchHit(
                        title=title,
                        url=url,
                        snippet=snippet,
                        part_number=part_match.group(1) if part_match else query.upper(),
                        manufacturer=manufacturer or "",
                        source=self.name,
                        score=0.7,
                    )
                )
            return SearchResult(provider=self.name, hits=hits, success=len(hits) > 0)
        except Exception as exc:
            logger.warning("DuckDuckGo search failed for %r: %s", query, exc)
            return SearchResult(provider=self.name, hits=[], success=False, error=str(exc))
