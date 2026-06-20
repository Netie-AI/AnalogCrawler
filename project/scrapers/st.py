"""STMicroelectronics public documentation scraper."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from project.models.product import ProductCreate, classify_category
from project.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class STScraper(BaseScraper):
    """
    Scraper for st.com public product pages.

    Example URLs:
    - Search: https://www.st.com/en/search.html?q=
    - Product: https://www.st.com/en/power-management/ld1117.html
    - Datasheet: https://www.st.com/resource/en/datasheet/ld1117.pdf
    """

    manufacturer = "STMicroelectronics"
    base_url = "https://www.st.com/en/"
    SEARCH_URL = "https://www.st.com/en/search.html"
    DATASHEET_PATTERN = "https://www.st.com/resource/en/datasheet/{part_lower}.pdf"

    async def search_products(self, query: str, limit: int = 25) -> list[ProductCreate]:
        url = f"{self.SEARCH_URL}?q={quote(query)}"
        try:
            response = await self.fetch_url(url)
        except Exception as exc:
            logger.warning("ST search failed for %r: %s", query, exc)
            return [self._stub_product(query)]

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[ProductCreate] = []
        for link in soup.select("a[href*='.html']")[: limit * 2]:
            href = link.get("href", "")
            part = self._extract_part_from_href(href)
            if not part or len(results) >= limit:
                continue
            title = link.get_text(strip=True) or part
            if query.lower() not in title.lower() and query.lower() not in part.lower():
                continue
            results.append(
                ProductCreate(
                    manufacturer=self.manufacturer,
                    part_number=part,
                    description=title,
                    category=classify_category(title),
                    datasheet_url=self.DATASHEET_PATTERN.format(part_lower=part.lower()),
                    raw_metadata={"source_url": urljoin("https://www.st.com", href)},
                )
            )
        return results or [self._stub_product(query)]

    async def get_product(self, part_number: str) -> ProductCreate | None:
        part = part_number.upper()
        search_url = f"{self.SEARCH_URL}?q={quote(part)}"
        try:
            response = await self.fetch_url(search_url)
        except Exception as exc:
            logger.warning("ST product fetch failed for %s: %s", part, exc)
            return self._stub_product(part)

        soup = BeautifulSoup(response.text, "html.parser")
        product_url = None
        for link in soup.select("a[href*='.html']"):
            href = link.get("href", "")
            if part.lower() in href.lower():
                product_url = urljoin("https://www.st.com", href)
                break

        description = f"STMicroelectronics {part}"
        if product_url:
            try:
                page = await self.fetch_url(product_url)
                page_soup = BeautifulSoup(page.text, "html.parser")
                h1 = page_soup.find("h1")
                if h1:
                    description = h1.get_text(strip=True)
            except Exception:
                pass

        return ProductCreate(
            manufacturer=self.manufacturer,
            part_number=part,
            description=description,
            category=classify_category(description),
            datasheet_url=self.DATASHEET_PATTERN.format(part_lower=part.lower()),
            raw_metadata={"source_url": product_url or search_url},
        )

    def _stub_product(self, part_number: str) -> ProductCreate:
        part = part_number.upper().replace(" ", "")
        return ProductCreate(
            manufacturer=self.manufacturer,
            part_number=part,
            description=f"ST {part} (stub — configure network access for live data)",
            category=classify_category(part),
            datasheet_url=self.DATASHEET_PATTERN.format(part_lower=part.lower()),
            raw_metadata={"stub": True},
        )

    @staticmethod
    def _extract_part_from_href(href: str) -> str | None:
        match = re.search(r"/([a-z0-9\-]+)\.html", href, re.I)
        if match:
            candidate = match.group(1).upper()
            if len(candidate) >= 3:
                return candidate
        return None
