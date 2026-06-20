"""Base protocols for search/scrape providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from project.config import AppConfig


@dataclass
class SearchHit:
    """Normalized search result from any provider."""

    title: str
    url: str
    snippet: str = ""
    part_number: str = ""
    manufacturer: str = ""
    source: str = ""
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchResult:
    """Result of a provider search attempt."""

    provider: str
    hits: list[SearchHit]
    success: bool
    error: str | None = None


class SearchProvider(ABC):
    """Pluggable search provider with uniform interface."""

    name: str = "base"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @abstractmethod
    async def search(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
    ) -> SearchResult:
        """Execute search; return empty hits on failure (do not raise)."""

    async def close(self) -> None:
        """Release resources."""
