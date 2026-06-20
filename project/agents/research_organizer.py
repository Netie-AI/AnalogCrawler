"""Organize research papers by category and link to products."""

from __future__ import annotations

import logging

from project.models.product import classify_category
from project.models.training import ResearchPaperRecord
from project.orchestration.providers.base import SearchHit
from project.orchestration.providers.openalex import OpenAlexSearchProvider
from project.orchestration.providers.arxiv import ArxivSearchProvider

logger = logging.getLogger(__name__)


class ResearchOrganizerAgent:
    """Fetch, classify, and organize public research papers for the knowledge graph."""

    def __init__(self, config) -> None:
        self.config = config
        self._openalex = OpenAlexSearchProvider(config)
        self._arxiv = ArxivSearchProvider(config)

    async def close(self) -> None:
        await self._openalex.close()
        await self._arxiv.close()

    async def fetch_for_query(
        self,
        query: str,
        category_hint: str | None = None,
        limit: int = 5,
    ) -> list[ResearchPaperRecord]:
        papers: list[ResearchPaperRecord] = []
        seen_titles: set[str] = set()

        for provider in (self._openalex, self._arxiv):
            result = await provider.search(query, limit=limit)
            if not result.success:
                continue
            for hit in result.hits:
                title_key = hit.title.lower().strip()
                if title_key in seen_titles:
                    continue
                seen_titles.add(title_key)
                cat = self._classify_paper(hit, category_hint)
                papers.append(
                    ResearchPaperRecord(
                        title=hit.title or "Untitled",
                        url=hit.url or "",
                        doi=hit.metadata.get("doi"),
                        year=hit.metadata.get("year"),
                        category=cat,
                        use_cases=self._infer_use_cases(self._text_blob(hit)),
                        methodology_tags=self._methodology_tags(hit),
                        source=hit.source.split(":")[0] if hit.source else "research",
                    )
                )
        return papers[:limit]

    @staticmethod
    def _text_blob(hit: SearchHit) -> str:
        title = hit.title or ""
        snippet = hit.snippet if isinstance(hit.snippet, str) else ""
        return f"{title} {snippet}".strip()

    def _classify_paper(self, hit: SearchHit, hint: str | None) -> str:
        if hint and hint != "Unknown":
            return hint
        return classify_category(self._text_blob(hit) or hit.title or "research").value

    @staticmethod
    def _infer_use_cases(text: str) -> list[str]:
        lower = text.lower()
        cases = []
        mapping = {
            "power supply": "power_conversion",
            "ldo": "linear_regulation",
            "adc": "precision_measurement",
            "motor": "motor_control",
            "battery": "battery_management",
            "rf": "rf_front_end",
            "crosstalk": "signal_integrity",
            "emi": "emc_compliance",
        }
        for kw, tag in mapping.items():
            if kw in lower:
                cases.append(tag)
        return cases[:5]

    @staticmethod
    def _methodology_tags(hit: SearchHit) -> list[str]:
        tags = ["peer_reviewed_literature"]
        if "arxiv" in hit.source.lower():
            tags.append("preprint")
        if hit.metadata.get("year"):
            tags.append(f"year_{hit.metadata['year']}")
        return tags

    async def enrich_unknown_record(
        self,
        part_number: str,
        suggested_category: str | None,
    ) -> list[ResearchPaperRecord]:
        query = f"{part_number} {suggested_category or 'analog integrated circuit'}"
        return await self.fetch_for_query(query, category_hint=suggested_category, limit=5)
