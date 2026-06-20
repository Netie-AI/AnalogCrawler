"""GitHub public search — free (60 req/hr unauthenticated, 5000/hr with token)."""

from __future__ import annotations

import logging

import httpx

from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.base import RateLimiter
from project.scrapers.part_number import extract_part_numbers, looks_like_ic_part

logger = logging.getLogger(__name__)


class GitHubSearchProvider(SearchProvider):
    name = "github"

    SEARCH_URL = "https://api.github.com/search/code"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._limiter = RateLimiter(0.5, burst=2)
        headers = {
            "User-Agent": config.scraper.user_agent,
            "Accept": "application/vnd.github+json",
        }
        if config.api.github_token:
            headers["Authorization"] = f"Bearer {config.api.github_token}"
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
        q = f"{query} schematic OR datasheet OR footprint extension:pdf OR extension:sch"
        try:
            response = await self._client.get(
                self.SEARCH_URL,
                params={"q": q, "sort": "indexed", "order": "desc", "per_page": limit},
            )
            if response.status_code in (403, 422):
                # Fallback to repo search if code search unavailable
                response = await self._client.get(
                    "https://api.github.com/search/repositories",
                    params={"q": f"{query} analog", "sort": "stars", "per_page": limit},
                )
            response.raise_for_status()
            data = response.json()
            hits: list[SearchHit] = []
            for item in data.get("items", [])[:limit]:
                if "html_url" in item and "repository" not in item:
                    title = item.get("full_name") or item.get("name", "")
                    snippet = item.get("description") or ""
                    parts = extract_part_numbers(f"{title} {snippet} {query}", limit=3)
                    hits.append(
                        SearchHit(
                            title=title,
                            url=item["html_url"],
                            snippet=snippet,
                            part_number=parts[0] if parts else None,
                            source=self.name,
                            score=0.6,
                            metadata={"repo_full_name": title, "all_parts": parts},
                        )
                    )
                elif "repository" in item:
                    repo = item["repository"]
                    repo_name = repo.get("full_name", "")
                    snippet = f"repo: {repo_name}"
                    parts = extract_part_numbers(
                        f"{repo_name} {item.get('name', '')} {query}", limit=3
                    )
                    hits.append(
                        SearchHit(
                            title=item.get("name", ""),
                            url=item.get("html_url", repo.get("html_url", "")),
                            snippet=snippet,
                            part_number=parts[0] if parts else None,
                            source=self.name,
                            score=0.55,
                            metadata={"repo_full_name": repo_name, "all_parts": parts},
                        )
                    )
            return SearchResult(provider=self.name, hits=hits, success=len(hits) > 0)
        except Exception as exc:
            logger.warning("GitHub search failed for %r: %s", query, exc)
            return SearchResult(provider=self.name, hits=[], success=False, error=str(exc))
