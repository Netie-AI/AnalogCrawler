"""Manufacturer direct scraper provider (TI, Run-IC, ADI, ST, NXP)."""

from __future__ import annotations

import logging

from project.agents.crawler import SCRAPER_REGISTRY
from project.orchestration.providers.base import SearchHit, SearchProvider, SearchResult
from project.scrapers.part_number import looks_like_ic_part

logger = logging.getLogger(__name__)


class ManufacturerSearchProvider(SearchProvider):
    name = "manufacturer"

    async def search(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
    ) -> SearchResult:
        mfrs = [manufacturer] if manufacturer else list(SCRAPER_REGISTRY.keys())
        hits: list[SearchHit] = []
        errors: list[str] = []

        scraper_cls = SCRAPER_REGISTRY.get
        for mfr in mfrs:
            cls = scraper_cls(mfr)
            if cls is None:
                continue
            try:
                async with cls(self.config) as scraper:
                    for payload in await scraper.search_products(query, limit=limit):
                        if payload.raw_metadata.get("stub"):
                            continue
                        if not looks_like_ic_part(payload.part_number, query):
                            continue
                        hits.append(
                            SearchHit(
                                title=payload.part_number,
                                url=str(payload.datasheet_url or payload.raw_metadata.get("source_url") or ""),
                                snippet=payload.description or "",
                                part_number=payload.part_number,
                                manufacturer=payload.manufacturer,
                                source=f"manufacturer:{mfr}",
                                score=1.0,
                                metadata={"category": payload.category.value if payload.category else None},
                            )
                        )
            except Exception as exc:
                errors.append(f"{mfr}: {exc}")
                logger.warning("Manufacturer search failed %s/%r: %s", mfr, query, exc)

        return SearchResult(
            provider=self.name,
            hits=hits[:limit],
            success=len(hits) > 0,
            error="; ".join(errors) if errors and not hits else None,
        )
