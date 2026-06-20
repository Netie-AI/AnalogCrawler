"""Shared ingest pipeline for build, incremental, and daemon entry points."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from project.agents.crawler import CrawlerAgent
from project.agents.validator import ValidatorAgent
from project.config import AppConfig
from project.models.product import Product
from project.orchestration.dag import DAGRunner

logger = logging.getLogger(__name__)


@dataclass
class BatchResult:
    """Outcome of a single query/manufacturer ingest batch."""

    products: list[Product] = field(default_factory=list)
    provider_used: str = "manufacturer"
    scrape_errors: list[str] = field(default_factory=list)
    dag_errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


async def run_ingest_batch(
    config: AppConfig,
    query: str,
    manufacturer: str,
    limit: int,
    *,
    dag_runner: DAGRunner | None = None,
    crawler: CrawlerAgent | None = None,
    validator: ValidatorAgent | None = None,
) -> BatchResult:
    """
    Run one ingest batch via DAG pipeline (preferred) or legacy crawler path.

    DAG mode gives search fallbacks, vision, LLM extract, and training export.
    Legacy mode is a direct manufacturer search-and-crawl.
    """
    validator = validator or ValidatorAgent()
    result = BatchResult()

    if dag_runner is not None:
        ctx = await dag_runner.run_task(query, manufacturer=manufacturer, limit=limit)
        result.products = ctx.products
        result.dag_errors = list(ctx.errors)
        result.scrape_errors = list(ctx.metadata.get("scrape_errors", []))
        result.metadata = dict(ctx.metadata)
        result.provider_used = next(
            (a.provider for a in reversed(ctx.search_attempts) if a.success),
            "none",
        )
        return result

    crawler = crawler or CrawlerAgent(config)
    products = await crawler.search_and_crawl(manufacturer, query, limit=limit)
    result.products = validator.filter_valid(products)
    result.provider_used = "manufacturer"
    crawler.save_manifest()
    return result
