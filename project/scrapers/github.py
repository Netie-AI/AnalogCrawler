"""GitHub public repository scraper using the official Search API."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from project.config import AppConfig
from project.models.product import ExternalReference
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)


class GitHubScraper:
    """
    Search public GitHub repositories related to analog IC part numbers.

    Requires GITHUB_TOKEN for higher rate limits. Respects GitHub API limits
    and only accesses public repositories.
    """

    SEARCH_URL = "https://api.github.com/search/repositories"

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._limiter = RateLimiter(
            min(config.scraper.rate_limit.requests_per_second, 0.5),
            burst=2,
        )
        headers = {
            "User-Agent": config.scraper.user_agent,
            "Accept": "application/vnd.github+json",
        }
        if config.api.github_token:
            headers["Authorization"] = f"Bearer {config.api.github_token}"
        self._client = httpx.AsyncClient(headers=headers, timeout=30.0)

    async def __aenter__(self) -> GitHubScraper:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self._client.aclose()

    async def search_repositories(
        self, part_number: str, limit: int = 10
    ) -> list[ExternalReference]:
        """Search public repos mentioning a part number."""
        await self._limiter.acquire()
        query = f"{part_number} in:readme,description,name"
        params = {"q": query, "sort": "stars", "order": "desc", "per_page": limit}

        try:
            response = await self._client.get(self.SEARCH_URL, params=params)
            if response.status_code == 403:
                logger.warning("GitHub rate limit exceeded; returning stub results")
                return self._stub_results(part_number, limit)
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            logger.warning("GitHub search failed for %s: %s", part_number, exc)
            return self._stub_results(part_number, limit)

        refs: list[ExternalReference] = []
        for repo in data.get("items", [])[:limit]:
            refs.append(
                ExternalReference(
                    source="GitHub",
                    url=repo.get("html_url", ""),
                    title=repo.get("full_name"),
                    retrieved_at=datetime.utcnow(),
                    metadata={
                        "description": repo.get("description"),
                        "stars": repo.get("stargazers_count"),
                        "language": repo.get("language"),
                        "license": (repo.get("license") or {}).get("spdx_id"),
                    },
                )
            )
        return refs

    @staticmethod
    def _stub_results(part_number: str, limit: int) -> list[ExternalReference]:
        return [
            ExternalReference(
                source="GitHub (stub)",
                url=f"https://github.com/search?q={part_number}&type=repositories",
                title=f"Public GitHub search for {part_number}",
                retrieved_at=datetime.utcnow(),
                metadata={"stub": True, "note": "Set GITHUB_TOKEN for API access"},
            )
        ][:limit]
