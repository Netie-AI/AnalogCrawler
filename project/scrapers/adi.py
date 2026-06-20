"""Analog Devices public documentation scraper."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from project.models.product import ProductCreate, classify_category
from project.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class ADIScraper(BaseScraper):
    """
    Scraper for analog.com public product documentation.

    Example URLs:
    - Search: https://www.analog.com/en/search.html?q=
    - Product: https://www.analog.com/en/products/AD8221.html
    - Datasheet: https://www.analog.com/media/en/technical-documentation/data-sheets/AD8221.pdf
    """

    manufacturer = "Analog Devices"
    base_url = "https://www.analog.com/en/products/"

    SEARCH_URL = "https://www.analog.com/en/search.html"
    DATASHEET_PATTERN = (
        "https://www.analog.com/media/en/technical-documentation/data-sheets/{part}.pdf"
    )

    async def search_products(self, query: str, limit: int = 25) -> list[ProductCreate]:
        url = f"{self.SEARCH_URL}?q={quote(query)}"
        try:
            response = await self.fetch_url(url)
        except Exception as exc:
            logger.warning("ADI search failed for %r: %s", query, exc)
            return [self._stub_product(query)]

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[ProductCreate] = []
        for link in soup.select("a[href*='/products/']")[:limit]:
            href = link.get("href", "")
            part = self._extract_part(href)
            if not part:
                continue
            title = link.get_text(strip=True) or part
            results.append(
                ProductCreate(
                    manufacturer=self.manufacturer,
                    part_number=part,
                    description=title,
                    category=classify_category(title),
                    datasheet_url=self.DATASHEET_PATTERN.format(part=part),
                    raw_metadata={"source_url": urljoin(self.base_url, f"{part}.html")},
                )
            )
        return results or [self._stub_product(query)]

    async def get_product(self, part_number: str) -> ProductCreate | None:
        part = part_number.upper()
        url = urljoin(self.base_url, f"{part}.html")
        try:
            response = await self.fetch_url(url)
        except Exception as exc:
            logger.warning("ADI product fetch failed for %s: %s", part, exc)
            return self._stub_product(part)

        soup = BeautifulSoup(response.text, "html.parser")
        description = self._meta_or_h1(soup) or f"Analog Devices {part}"
        return ProductCreate(
            manufacturer=self.manufacturer,
            part_number=part,
            description=description,
            category=classify_category(description),
            datasheet_url=self.DATASHEET_PATTERN.format(part=part),
            reference_design_urls=self._filter_links(soup, "reference"),
            spice_model_urls=self._filter_links(soup, "spice"),
            ibis_model_urls=self._filter_links(soup, "ibis"),
            image_urls=self._filter_links(soup, "image"),
            raw_metadata={"source_url": url},
        )

    def _stub_product(self, part_number: str) -> ProductCreate:
        part = part_number.upper().replace(" ", "")
        return ProductCreate(
            manufacturer=self.manufacturer,
            part_number=part,
            description=f"ADI {part} (stub — configure network access for live data)",
            category=classify_category(part),
            datasheet_url=self.DATASHEET_PATTERN.format(part=part),
            raw_metadata={
                "stub": True,
                "example_url": urljoin(self.base_url, f"{part}.html"),
            },
        )

    @staticmethod
    def _extract_part(href: str) -> str | None:
        match = re.search(r"/products/([A-Za-z0-9\-]+)", href)
        if match:
            return match.group(1).upper().replace(".HTML", "")
        return None

    @staticmethod
    def _meta_or_h1(soup: BeautifulSoup) -> str | None:
        meta = soup.find("meta", attrs={"name": "description"})
        if meta and meta.get("content"):
            return str(meta["content"])
        h1 = soup.find("h1")
        return h1.get_text(strip=True) if h1 else None

    @staticmethod
    def _filter_links(soup: BeautifulSoup, keyword: str) -> list[str]:
        links: list[str] = []
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"]
            if keyword in href.lower() or keyword in anchor.get_text(strip=True).lower():
                links.append(
                    href if href.startswith("http") else urljoin("https://www.analog.com", href)
                )
        return links
