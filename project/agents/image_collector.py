"""Download and organize training images from public product pages and PDFs."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from urllib.parse import urlparse

import httpx

from project.config import AppConfig
from project.models.product import Product
from project.models.training import VisionTrainingRecord
from project.parsers.circuit_vision import CircuitVisionPipeline
from project.parsers.pdf_images import PDFImageExtractor
from project.scrapers.base import RateLimiter

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}


class ImageCollectorAgent:
    """Collect schematic/diagram photos for vision training dataset."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.images_root = Path(config.orchestration.images_dir)
        self.pdf_extractor = PDFImageExtractor()
        self.vision = CircuitVisionPipeline(config.orchestration.vision_prompts_path)
        self._limiter = RateLimiter(config.scraper.rate_limit.requests_per_second, burst=3)
        self._client = httpx.AsyncClient(
            headers={"User-Agent": config.scraper.user_agent},
            follow_redirects=True,
            timeout=30.0,
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _product_image_dir(self, product: Product) -> Path:
        mfr = product.manufacturer.replace(" ", "_").lower()
        part = product.part_number.upper()
        return self.images_root / mfr / part

    async def download_url(self, url: str, dest_dir: Path, prefix: str = "img") -> Path | None:
        parsed = urlparse(url)
        ext = Path(parsed.path).suffix.lower()
        if ext not in IMAGE_EXTENSIONS:
            ext = ".png"
        digest = hashlib.md5(url.encode()).hexdigest()[:10]
        dest = dest_dir / f"{prefix}_{digest}{ext}"
        if dest.exists():
            return dest
        await self._limiter.acquire()
        try:
            response = await self._client.get(url)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "")
            if "image" not in content_type and ext == ".png":
                if "pdf" in content_type:
                    return None
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(response.content)
            return dest
        except Exception as exc:
            logger.debug("Image download failed %s: %s", url, exc)
            return None

    async def collect_for_product(self, product: Product) -> list[VisionTrainingRecord]:
        dest_dir = self._product_image_dir(product)
        dest_dir.mkdir(parents=True, exist_ok=True)
        records: list[VisionTrainingRecord] = []
        seen_paths: set[str] = set()

        # Download explicit image URLs from product page
        for idx, url in enumerate(product.image_urls):
            path = await self.download_url(str(url), dest_dir / "web", prefix=f"web_{idx}")
            if path and str(path) not in seen_paths:
                seen_paths.add(str(path))
                records.append(
                    self.vision.build_training_record(
                        path,
                        part_number=product.part_number,
                        manufacturer=product.manufacturer,
                        category=product.category,
                        package=product.package,
                        footprint=product.package,
                        image_url=str(url),
                        extra_text=product.description or "",
                    )
                )

        # Extract figures from downloaded datasheet PDF
        pdf_path = product.raw_metadata.get("pdf_path")
        if not pdf_path or not Path(pdf_path).exists():
            pdf_path = self._find_datasheet_pdf(product)
        if pdf_path and Path(pdf_path).exists():
            figures = self.pdf_extractor.extract(
                pdf_path,
                dest_dir / "pdf_figures",
                part_number=product.part_number,
            )
            pdf_text = ""
            if product.raw_metadata.get("pdf_specs"):
                pdf_text = str(product.raw_metadata["pdf_specs"])
            for fig in figures:
                if str(fig.file_path) in seen_paths:
                    continue
                seen_paths.add(str(fig.file_path))
                records.append(
                    self.vision.build_training_record(
                        fig.file_path,
                        part_number=product.part_number,
                        manufacturer=product.manufacturer,
                        category=product.category,
                        package=product.package,
                        footprint=product.package,
                        extra_text=pdf_text,
                    )
                )

        logger.info(
            "Collected %d training images for %s",
            len(records),
            product.part_number,
        )
        return records

    def _find_datasheet_pdf(self, product: Product) -> str | None:
        """Locate downloaded PDF by part number in download dirs."""
        part = product.part_number.lower()
        mfr_dir = self.config.scraper.download_dir / product.manufacturer
        search_dirs = [mfr_dir, self.config.scraper.download_dir]
        for directory in search_dirs:
            if not directory.exists():
                continue
            for pdf in directory.rglob("*.pdf"):
                if part in pdf.name.lower():
                    return str(pdf)
        return None
