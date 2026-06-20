"""Crawler orchestration agent."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from project.config import AppConfig
from project.confidence import record_flags
from project.models.product import Product, ProductCreate
from project.parsers.pdf_parser import PDFParser
from project.scrapers.adi import ADIScraper
from project.scrapers.base import BaseScraper
from project.scrapers.github import GitHubScraper
from project.scrapers.manifest import ScrapeManifest
from project.scrapers.nxp import NXPScraper
from project.scrapers.patents import PatentsScraper
from project.scrapers.run_ic import RunICScraper
from project.scrapers.st import STScraper
from project.scrapers.ti import TIScraper
from project.storage.postgres import create_product_from_payload

logger = logging.getLogger(__name__)

SCRAPER_REGISTRY: dict[str, type[BaseScraper]] = {
    "ti": TIScraper,
    "adi": ADIScraper,
    "st": STScraper,
    "nxp": NXPScraper,
    "run-ic": RunICScraper,
}


class CrawlerAgent:
    """
    Orchestrates manufacturer scrapers, PDF download, and enrichment.

    Pipeline: Internet -> Crawler -> PDF Downloader -> Extract
    """

    def __init__(self, config: AppConfig, manifest: ScrapeManifest | None = None) -> None:
        self.config = config
        self.pdf_parser = PDFParser()
        self.manifest = manifest or ScrapeManifest(config.scraper.manifests_dir)

    def get_scraper(self, name: str) -> type[BaseScraper]:
        key = name.lower().strip()
        if key not in SCRAPER_REGISTRY:
            raise ValueError(f"Unknown scraper: {name}. Available: {list(SCRAPER_REGISTRY.keys())}")
        return SCRAPER_REGISTRY[key]

    def _finalize_payload(self, payload: ProductCreate) -> Product:
        payload.raw_metadata.update(record_flags(payload))
        return create_product_from_payload(payload)

    async def crawl_part(
        self,
        manufacturer: str,
        part_number: str,
        *,
        download_datasheet: bool = True,
        enrich_patents: bool = True,
        enrich_github: bool = True,
    ) -> Product:
        """Crawl a single part from a manufacturer source."""
        scraper_cls = self.get_scraper(manufacturer)
        async with scraper_cls(self.config, manifest=self.manifest) as scraper:
            payload = await scraper.get_product(part_number)
            if payload is None:
                raise ValueError(f"Product not found: {part_number}")

            if download_datasheet and payload.datasheet_url:
                await self._maybe_download_and_parse(scraper, payload)

            if enrich_patents:
                async with PatentsScraper(self.config) as patents:
                    payload.patents = await patents.search_by_part_number(part_number)

            if enrich_github:
                async with GitHubScraper(self.config) as github:
                    payload.github_repos = await github.search_repositories(part_number)

            return self._finalize_payload(payload)

    async def search_and_crawl(
        self,
        manufacturer: str,
        query: str,
        limit: int = 5,
    ) -> list[Product]:
        """Search manufacturer catalog and crawl top results (verified on product page)."""
        from project.scrapers.part_number import looks_like_ic_part

        scraper_cls = self.get_scraper(manufacturer)
        products: list[Product] = []
        async with scraper_cls(self.config, manifest=self.manifest) as scraper:
            results = await scraper.search_products(query, limit=limit)
            for payload in results:
                if not looks_like_ic_part(payload.part_number, query):
                    continue
                verified = await scraper.get_product(payload.part_number)
                if verified is None:
                    logger.debug("Skip unverified part %s from search %r", payload.part_number, query)
                    continue
                payload = verified
                if payload.datasheet_url:
                    await self._maybe_download_and_parse(scraper, payload)
                products.append(self._finalize_payload(payload))
        return products

    async def _maybe_download_and_parse(
        self, scraper: BaseScraper, payload: ProductCreate
    ) -> None:
        """Download public datasheet PDF and extract specs when possible."""
        url = str(payload.datasheet_url)
        if not url or url.lower() in ("none", ""):
            return
        if not (url.lower().endswith(".pdf") or "/lit/" in url.lower()):
            return
        try:
            dest = await scraper.download_file(url, part_number=payload.part_number)
            if dest.suffix.lower() != ".pdf" and dest.read_bytes()[:4] != b"%PDF":
                return
            parsed = self.pdf_parser.parse(dest)
            specs = self.pdf_parser.extract_specs(parsed)
            if specs.get("package") and not payload.package:
                payload.package = specs["package"]
            if specs.get("pin_count") and not payload.pins:
                match = re.search(r"\d+", specs["pin_count"])
                if match:
                    payload.pins = int(match.group())
            payload.raw_metadata["pdf_specs"] = specs
            payload.raw_metadata["pdf_path"] = str(dest)
            payload.raw_metadata["pdf_fetch_ok"] = True
            payload.raw_metadata.update(record_flags(payload))
        except Exception as exc:
            payload.raw_metadata["pdf_fetch_ok"] = False
            payload.raw_metadata["pdf_fetch_error"] = str(exc)[:200]
            logger.warning("Datasheet download/parse skipped for %s: %s", url, exc)

    async def crawl_all_manufacturers(
        self, part_number: str, manufacturers: list[str] | None = None
    ) -> list[Product]:
        """Attempt to crawl part from multiple manufacturer sources."""
        mfrs = manufacturers or list(SCRAPER_REGISTRY.keys())
        products: list[Product] = []
        for mfr in mfrs:
            try:
                product = await self.crawl_part(mfr, part_number, download_datasheet=False)
                products.append(product)
            except Exception as exc:
                logger.debug("Crawl skipped for %s/%s: %s", mfr, part_number, exc)
        return products

    def save_manifest(self) -> None:
        self.manifest.save()
