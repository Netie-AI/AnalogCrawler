"""DAG pipeline node implementations."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

from project.agents.crawler import CrawlerAgent
from project.agents.graph_builder import GraphBuilderAgent
from project.agents.image_collector import ImageCollectorAgent
from project.agents.open_set_classifier import OpenSetClassifier
from project.agents.research_organizer import ResearchOrganizerAgent
from project.agents.validator import ValidatorAgent
from project.agents.vision_exporter import VisionTrainingExporter
from project.orchestration.context import DAGContext
from project.scrapers.part_number import is_category_query, looks_like_ic_part
from project.parsers.circuit_vision import CircuitVisionPipeline

logger = logging.getLogger(__name__)


class DAGNode(ABC):
    name: str = "node"

    @abstractmethod
    async def run(self, ctx: DAGContext) -> DAGContext:
        """Execute node and return updated context."""


class SearchNode(DAGNode):
    name = "search"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if ctx.search_chain is None:
            ctx.errors.append("search_chain not initialized")
            return ctx
        hits, attempts = await ctx.search_chain.search(
            ctx.query,
            manufacturer=ctx.manufacturer,
            limit=ctx.limit,
        )
        ctx.search_attempts = attempts

        quality = [h for h in hits if h.part_number and looks_like_ic_part(h.part_number, ctx.query)]

        if is_category_query(ctx.query) or len(quality) < max(1, ctx.limit // 2):
            from project.orchestration.command_router import execute_search_plan

            extra_hits, extra_attempts = await execute_search_plan(ctx, ctx.search_chain, existing_hits=hits)
            ctx.search_attempts.extend(extra_attempts)
            hits = extra_hits
            quality = [h for h in hits if h.part_number and looks_like_ic_part(h.part_number, ctx.query)]

        ctx.search_hits = quality + [
            h for h in hits
            if h.url and (h.source == "github" or not h.part_number)
            and h not in quality
        ][: ctx.limit]
        if not hits:
            ctx.errors.append(f"all search providers failed for {ctx.query!r}")
        return ctx


class ScrapeNode(DAGNode):
    name = "scrape"

    async def run(self, ctx: DAGContext) -> DAGContext:
        from project.agents.github_repo_scraper import GitHubRepoScraper

        crawler = CrawlerAgent(ctx.config)
        validator = ValidatorAgent()
        products = []
        scrape_errors: list[str] = []
        seen_parts: set[str] = set()

        def _track(part: str, exc: Exception, source: str) -> None:
            msg = f"{source} {ctx.manufacturer}/{part}: {exc}"
            scrape_errors.append(msg)
            logger.warning("Scrape failed: %s", msg)

        # Direct part crawl only for real MPN queries (not categories like AFE)
        if (
            ctx.manufacturer
            and looks_like_ic_part(ctx.query.upper(), ctx.query)
            and not is_category_query(ctx.query)
        ):
            try:
                product = await crawler.crawl_part(ctx.manufacturer, ctx.query.upper())
                products.append(product)
                seen_parts.add(ctx.query.upper())
            except Exception as exc:
                _track(ctx.query, exc, "direct")

        # Crawl from search hits with verified part numbers
        for hit in ctx.search_hits:
            if not hit.part_number or not ctx.manufacturer:
                continue
            if not looks_like_ic_part(hit.part_number, ctx.query):
                continue
            part_key = hit.part_number.upper()
            if part_key in seen_parts:
                continue
            seen_parts.add(part_key)
            try:
                product = await crawler.crawl_part(
                    ctx.manufacturer,
                    hit.part_number,
                    download_datasheet=True,
                    enrich_github=True,
                    enrich_patents=False,
                )
                products.append(product)
            except Exception as exc:
                _track(hit.part_number, exc, "search_hit")

        # Deep-scrape GitHub repos from search hits (reference designs, datasheets in repos)
        repo_scraper = GitHubRepoScraper(ctx.config)
        try:
            gh_products = await repo_scraper.scrape_search_hits(
                ctx.search_hits, category_hint=ctx.query, limit_repos=3
            )
            for gp in gh_products:
                key = gp.part_number.upper()
                if key not in seen_parts:
                    seen_parts.add(key)
                    products.append(crawler._finalize_payload(gp))
            ctx.metadata["github_repos_scraped"] = len(gh_products)
        except Exception as exc:
            scrape_errors.append(f"github_repo_scrape: {exc}")
        finally:
            await repo_scraper.close()

        # Manufacturer bulk search fallback — only for category queries
        if not products and ctx.manufacturer and is_category_query(ctx.query):
            try:
                bulk = await crawler.search_and_crawl(ctx.manufacturer, ctx.query, limit=ctx.limit)
                for product in bulk:
                    if looks_like_ic_part(product.part_number, ctx.query):
                        products.append(product)
            except Exception as exc:
                msg = f"scrape fallback failed: {exc}"
                scrape_errors.append(msg)
                ctx.errors.append(msg)

        crawler.save_manifest()
        ctx.products = validator.filter_valid(products)
        ctx.metadata["scrape_errors"] = scrape_errors
        ctx.metadata["scrape_attempted"] = len(seen_parts) + (1 if not seen_parts else 0)
        ctx.metadata["scrape_manifest"] = crawler.manifest.stats
        ctx.metadata["products_before_validation"] = len(products)
        ctx.metadata["products_after_validation"] = len(ctx.products)
        return ctx


class ExtractNode(DAGNode):
    name = "extract"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if ctx.llm_chain is None:
            return ctx
        for product in ctx.products:
            text = product.description or ""
            if product.raw_metadata.get("pdf_specs"):
                text += " " + str(product.raw_metadata["pdf_specs"])
            fields, provider = await ctx.llm_chain.extract(text, product.part_number)
            fields["extraction_provider"] = provider
            ctx.extracted.append(fields)
            if fields.get("category") and not product.category:
                from project.models.product import classify_category

                product.category = classify_category(str(fields["category"]))
        return ctx


class StoreNode(DAGNode):
    name = "store"

    def __init__(self, builder: GraphBuilderAgent) -> None:
        self.builder = builder

    async def run(self, ctx: DAGContext) -> DAGContext:
        if ctx.products:
            stored = await self.builder.ingest_products(ctx.products)
            ctx.products = stored
            ctx.metadata["stored_count"] = len(stored)
        return ctx


class CollectImagesNode(DAGNode):
    name = "collect_images"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.config.orchestration.collect_images:
            return ctx
        collector = ImageCollectorAgent(ctx.config)
        all_records = []
        try:
            for product in ctx.products:
                records = await collector.collect_for_product(product)
                product.raw_metadata["training_image_count"] = len(records)
                all_records.extend(records)
            ctx.training_records.extend(all_records)
            ctx.metadata["images_collected"] = len(all_records)
        finally:
            await collector.close()
        return ctx


class VisionScanNode(DAGNode):
    name = "vision_scan"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.config.orchestration.vision_ocr_enabled or not ctx.training_records:
            return ctx
        vision = CircuitVisionPipeline(ctx.config.orchestration.vision_prompts_path)
        llm = ctx.llm_chain
        refined = []
        for record in ctx.training_records:
            if llm and (record.ocr_confidence or 0) < vision.min_confidence:
                record = await vision.refine_with_llm(record, llm)
            refined.append(record)
        ctx.training_records = refined
        ctx.metadata["vision_scanned"] = len(refined)
        return ctx


class ClassifyUnknownNode(DAGNode):
    name = "classify_unknown"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.config.orchestration.openset_enabled:
            return ctx
        classifier = OpenSetClassifier()
        for i, record in enumerate(ctx.training_records):
            ctx.training_records[i] = classifier.apply_to_record(record)
        for product in ctx.products:
            if product.category.value == "Unknown":
                result = classifier.classify_text(
                    product.description or "", product.part_number
                )
                product.raw_metadata["openset"] = {
                    "is_unknown": result.is_unknown,
                    "suggested_category": result.suggested_category,
                    "scores": result.top_scores,
                }
        return ctx


class OrganizeResearchNode(DAGNode):
    name = "organize_research"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.config.orchestration.organize_research:
            return ctx
        organizer = ResearchOrganizerAgent(ctx.config)
        try:
            papers = await organizer.fetch_for_query(ctx.query, limit=5)
            ctx.research_papers.extend(papers)

            for i, record in enumerate(ctx.training_records):
                if record.is_unknown_openset:
                    extra = await organizer.enrich_unknown_record(
                        record.part_number, record.suggested_category
                    )
                    record.research_papers.extend(extra)
                    ctx.training_records[i] = record

            for product in ctx.products:
                if product.raw_metadata.get("openset", {}).get("is_unknown"):
                    suggested = product.raw_metadata["openset"].get("suggested_category")
                    extra = await organizer.enrich_unknown_record(product.part_number, suggested)
                    product.raw_metadata["research_papers"] = [p.model_dump() for p in extra]
        finally:
            await organizer.close()
        return ctx


class ExportTrainingNode(DAGNode):
    name = "export_training"

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.training_records:
            return ctx
        exporter = VisionTrainingExporter(ctx.config.orchestration.training_dir)
        added = exporter.append_records(ctx.training_records)
        if ctx.training_records:
            exporter.export_coco_stub(ctx.training_records)
        stats = {
            "records_added": added,
            "total_records": len(exporter._seen_ids),
            "images_dir": str(ctx.config.orchestration.images_dir),
            "training_jsonl": str(exporter.jsonl_path),
            "queries_processed": ctx.query,
        }
        exporter.write_manifest(stats)
        ctx.metadata["training_exported"] = added
        logger.info("Vision training export: +%d records -> %s", added, exporter.jsonl_path)
        return ctx


class ExportNode(DAGNode):
    name = "export"

    def __init__(self, builder: GraphBuilderAgent, kg_path: Any = None) -> None:
        self.builder = builder
        self.kg_path = kg_path

    async def run(self, ctx: DAGContext) -> DAGContext:
        if not ctx.products:
            return ctx
        products_path = ctx.export_dir / "products.json"
        await self.builder.postgres.export_json(str(products_path))
        if self.kg_path:
            await self.builder.export_kg_training_jsonl(ctx.products, self.kg_path)
        ctx.metadata["exported"] = True
        return ctx


NODE_REGISTRY: dict[str, type[DAGNode]] = {
    "search": SearchNode,
    "scrape": ScrapeNode,
    "collect_images": CollectImagesNode,
    "vision_scan": VisionScanNode,
    "classify_unknown": ClassifyUnknownNode,
    "organize_research": OrganizeResearchNode,
    "extract": ExtractNode,
    "export_training": ExportTrainingNode,
}
