"""DAG execution context shared across nodes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from project.config import AppConfig
from project.models.product import Product
from project.orchestration.providers.base import SearchHit, SearchResult
from project.orchestration.providers.llm import FallbackLLMChain
from project.orchestration.providers.registry import FallbackSearchChain


@dataclass
class DAGContext:
    """Mutable state passed through the pipeline."""

    config: AppConfig
    query: str
    manufacturer: str | None = None
    limit: int = 10

    search_hits: list[SearchHit] = field(default_factory=list)
    search_attempts: list[SearchResult] = field(default_factory=list)
    products: list[Product] = field(default_factory=list)
    extracted: list[dict[str, Any]] = field(default_factory=list)
    training_records: list[Any] = field(default_factory=list)
    research_papers: list[Any] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    search_chain: FallbackSearchChain | None = None
    llm_chain: FallbackLLMChain | None = None

    @property
    def export_dir(self) -> Path:
        return self.config.export_dir

    def log_provider_trace(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "manufacturer": self.manufacturer,
            "search_providers_tried": [
                {"provider": a.provider, "success": a.success, "error": a.error, "hits": len(a.hits)}
                for a in self.search_attempts
            ],
            "products_found": len(self.products),
            "training_images": len(self.training_records),
            "research_papers": len(self.research_papers),
            "errors": self.errors,
        }
