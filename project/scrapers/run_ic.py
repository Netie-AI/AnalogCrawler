"""Runic Technology (Run-IC) public catalog scraper."""



from __future__ import annotations



import logging

import re

from urllib.parse import quote, urljoin



from bs4 import BeautifulSoup



from project.models.product import ApplicationUseCase, ProductCreate, classify_category

from project.scrapers.base import BaseScraper



logger = logging.getLogger(__name__)



PART_NUMBER_RE = re.compile(
    r"\b(?:RS|RT|RU|RM|RL|RC|RA|RB|RP)\d{3,}[A-Z0-9\-]*\b",
    re.I,
)


def _valid_part_number(part: str) -> bool:
    return bool(PART_NUMBER_RE.fullmatch(part.strip())) and len(part) >= 5





class RunICScraper(BaseScraper):

    """

    Scraper for Jiangsu Runic Technology public product catalog (run-ic.com).



    Uses public HTML pages only: product center categories, search, and detail pages.

    Signed AJAX catalog APIs are not accessed.



    Example URLs:

    - Product center: https://en.run-ic.com/goods/1.html

    - Search: https://en.run-ic.com/search?keyword=RS8522

    - Detail: https://en.run-ic.com/details/1/11.html

    """



    manufacturer = "Runic Technology"

    base_url = "https://en.run-ic.com/"

    SEARCH_URL = "https://en.run-ic.com/search"

    PRODUCT_CENTER_URL = "https://en.run-ic.com/goods/1.html"

    SELECTION_GUIDE_URL = (

        "https://www.run-ic.com/upload/portal/20260130/202601301353253820.pdf"

    )



    async def search_products(self, query: str, limit: int = 25) -> list[ProductCreate]:

        """Search public Runic catalog via site search and category discovery."""

        results: list[ProductCreate] = []

        seen: set[str] = set()



        try:

            search_hits = await self._search_catalog(query)

            for hit in search_hits:

                part = hit["part_number"].upper()

                if part in seen:

                    continue

                seen.add(part)

                product = await self._product_from_detail(

                    part,

                    hit.get("detail_url"),

                    hit.get("title"),

                )

                if product:

                    results.append(product)

                if len(results) >= limit:

                    return results

        except Exception as exc:

            logger.warning("Run-IC search failed for %r: %s", query, exc)



        if len(results) < limit:

            try:

                for category_url in await self._discover_category_urls():

                    for part in await self._parts_on_category_page(category_url):

                        part = part.upper()

                        if part in seen:

                            continue

                        if query.upper() not in part and query.lower() not in part.lower():

                            continue

                        seen.add(part)

                        product = await self.get_product(part)

                        if product:

                            results.append(product)

                        if len(results) >= limit:

                            return results

            except Exception as exc:

                logger.debug("Run-IC category browse skipped: %s", exc)



        return results or [self._stub_product(query)]



    async def get_product(self, part_number: str) -> ProductCreate | None:

        """Fetch product metadata from public Runic search + detail pages."""

        part = part_number.upper().strip()

        try:

            hits = await self._search_catalog(part)

            detail_url = next((h["detail_url"] for h in hits if h["part_number"].upper() == part), None)

            if not detail_url and hits:

                detail_url = hits[0]["detail_url"]

            if detail_url:

                return await self._product_from_detail(part, detail_url)

        except Exception as exc:

            logger.warning("Run-IC product fetch failed for %s: %s", part, exc)

        return self._stub_product(part)



    async def list_catalog_parts(self, limit: int = 100) -> list[ProductCreate]:

        """Walk public category pages and collect indexed part numbers."""

        products: list[ProductCreate] = []

        seen: set[str] = set()

        for category_url in await self._discover_category_urls():

            for part in await self._parts_on_category_page(category_url):

                part = part.upper()

                if part in seen:

                    continue

                seen.add(part)

                product = await self.get_product(part)

                if product:

                    products.append(product)

                if len(products) >= limit:

                    return products

        return products



    async def _search_catalog(self, query: str) -> list[dict[str, str]]:

        url = f"{self.SEARCH_URL}?keyword={quote(query)}"

        response = await self.fetch_url(url)

        soup = BeautifulSoup(response.text, "html.parser")

        hits: list[dict[str, str]] = []

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            if "/details/" not in href:

                continue

            detail_url = urljoin(self.base_url, href)

            title = anchor.get_text(strip=True)

            part_match = PART_NUMBER_RE.search(title) or PART_NUMBER_RE.search(href)

            part = part_match.group(0).upper() if part_match else query.upper()

            if not _valid_part_number(part):

                continue

            hits.append(

                {

                    "part_number": part,

                    "detail_url": detail_url,

                    "title": title or part,

                }

            )

        if not hits:

            for part in sorted(set(PART_NUMBER_RE.findall(response.text))):

                candidate = part.upper()

                if _valid_part_number(candidate):

                    hits.append({"part_number": candidate, "detail_url": "", "title": candidate})

        return hits



    async def _discover_category_urls(self) -> list[str]:

        response = await self.fetch_url(self.PRODUCT_CENTER_URL)

        soup = BeautifulSoup(response.text, "html.parser")

        urls = sorted(

            {

                urljoin(self.base_url, anchor["href"])

                for anchor in soup.find_all("a", href=True)

                if "/goods/" in anchor["href"] and anchor["href"].endswith(".html")

            }

        )

        return urls



    async def _parts_on_category_page(self, category_url: str) -> list[str]:

        try:

            response = await self.fetch_url(category_url)

        except Exception:

            return []

        return sorted({p.upper() for p in PART_NUMBER_RE.findall(response.text) if _valid_part_number(p)})



    async def _product_from_detail(

        self,

        part_number: str,

        detail_url: str | None,

        title: str | None = None,

    ) -> ProductCreate | None:

        part = part_number.upper()

        if not detail_url:

            search = await self._search_catalog(part)

            detail_url = next((h["detail_url"] for h in search if h.get("detail_url")), "")

        if not detail_url:

            return self._stub_product(part)



        response = await self.fetch_url(detail_url)

        soup = BeautifulSoup(response.text, "html.parser")

        category_name = self._category_from_page(soup)

        description = self._description(soup, part, title)

        family_parts = [
            p.upper()
            for p in PART_NUMBER_RE.findall(response.text)
            if _valid_part_number(p)
        ]
        family_parts = sorted(set(family_parts))

        datasheet_url = self._datasheet_url(soup)

        specs = self._extract_specs(soup)

        use_cases = self._infer_use_cases(description, category_name)



        return ProductCreate(

            manufacturer=self.manufacturer,

            part_number=part,

            description=description,

            category=classify_category(f"{category_name} {description}"),

            subcategory=category_name,

            application=", ".join(uc.name for uc in use_cases) if use_cases else None,

            application_use_cases=use_cases,

            electrical_params=specs,

            package=specs.get("package"),

            pins=self._parse_int(specs.get("pins")),

            voltage_min=self._parse_voltage(specs.get("supply voltage"), index=0),

            voltage_max=self._parse_voltage(specs.get("supply voltage"), index=1),

            datasheet_url=datasheet_url,

            image_urls=self._extract_images(soup),

            related_products=[p for p in family_parts if p.upper() != part],

            raw_metadata={

                "index_source": "run-ic",

                "source_url": detail_url,

                "category": category_name,

                "family_parts": family_parts,

                "selection_guide_url": self.SELECTION_GUIDE_URL,

            },

        )



    def _stub_product(self, part_number: str) -> ProductCreate:

        part = part_number.upper().replace(" ", "")

        return ProductCreate(

            manufacturer=self.manufacturer,

            part_number=part,

            description=f"Runic Technology {part} (stub — configure network access for live data)",

            category=classify_category(part),

            raw_metadata={

                "stub": True,

                "example_url": urljoin(self.base_url, f"search?keyword={quote(part)}"),

            },

        )



    @staticmethod

    def _category_from_page(soup: BeautifulSoup) -> str | None:

        for anchor in soup.find_all("a", href=True):

            if "/goods/" in anchor["href"]:

                text = anchor.get_text(strip=True)

                if text and text.lower() not in ("product center", "home"):

                    return text

        if soup.title and soup.title.string:

            return soup.title.string.strip()

        return None



    @staticmethod

    def _description(soup: BeautifulSoup, part: str, title: str | None) -> str:

        for selector in (".r-d", ".goods-detail", ".detail-content", "article"):

            for el in soup.select(selector):

                text = el.get_text(" ", strip=True)

                if part in text and len(text) > 20:

                    return text[:500]

        paragraphs = [

            p.get_text(" ", strip=True)

            for p in soup.find_all("p")

            if len(p.get_text(strip=True)) > 40

        ]

        if paragraphs:

            return paragraphs[0][:500]

        return title or f"Runic Technology {part}"



    @staticmethod

    def _datasheet_url(soup: BeautifulSoup) -> str | None:

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            text = anchor.get_text(strip=True).lower()

            if ".pdf" in href.lower() or "download" in text or "datasheet" in text:

                return href if href.startswith("http") else urljoin("https://en.run-ic.com", href)

        return None



    @staticmethod

    def _extract_specs(soup: BeautifulSoup) -> dict[str, str]:

        specs: dict[str, str] = {}

        for row in soup.find_all("tr"):

            cells = [c.get_text(strip=True) for c in row.find_all(["td", "th"])]

            if len(cells) >= 2 and cells[0]:

                specs[cells[0].lower()] = cells[1]

        text = soup.get_text(" ", strip=True).lower()

        if "sot23" in text:

            specs.setdefault("package", "SOT-23")

        if "soic" in text:

            specs.setdefault("package", specs.get("package", "SOIC"))

        pin_match = re.search(r"(\d+)\s*-?\s*lead", text, re.I)

        if pin_match:

            specs.setdefault("pins", pin_match.group(1))

        supply_match = re.search(r"(\+?\d+\.?\d*)\s*V\s*(?:to|-)\s*(\+?\d+\.?\d*)\s*V", text, re.I)

        if supply_match:

            specs["supply voltage"] = f"{supply_match.group(1)}V to {supply_match.group(2)}V"

        return specs



    @staticmethod

    def _extract_images(soup: BeautifulSoup) -> list[str]:

        images: list[str] = []

        for img in soup.find_all("img", src=True):

            src = img["src"]

            if any(k in src.lower() for k in ("upload", "product", "goods", "image")):

                abs_url = src if src.startswith("http") else urljoin("https://en.run-ic.com", src)

                if abs_url not in images:

                    images.append(abs_url)

        return images



    @staticmethod

    def _infer_use_cases(description: str, category: str | None) -> list[ApplicationUseCase]:

        text = f"{category or ''} {description}".lower()

        cases: list[ApplicationUseCase] = []

        hints = {

            "precision signal conditioning": ["precision", "auto-zero", "low offset"],

            "industrial sensor interface": ["industrial", "sensor", "-40°c"],

            "automotive analog signal chain": ["automotive", "-q1", "aec"],

            "general-purpose amplification": ["operational amplifier", "op amp", "general"],

        }

        for name, keywords in hints.items():

            if any(kw in text for kw in keywords):

                cases.append(

                    ApplicationUseCase(

                        name=name,

                        description=f"Derived from public Runic product documentation",

                        methodology_tags=["manufacturer_datasheet", "industry_standard"],

                        source="run_ic_product_page",

                    )

                )

        if not cases:

            cat = classify_category(text)

            cases.append(

                ApplicationUseCase(

                    name=cat.value if cat.value != "Unknown" else "general analog ic",

                    description=description[:200],

                    methodology_tags=["manufacturer_datasheet"],

                    source="run_ic_product_page",

                )

            )

        return cases



    @staticmethod

    def _parse_int(value: str | None) -> int | None:

        if not value:

            return None

        match = re.search(r"(\d+)", value.replace(",", ""))

        return int(match.group(1)) if match else None



    @staticmethod

    def _parse_voltage(value: str | None, index: int = 0) -> float | None:

        if not value:

            return None

        numbers = re.findall(r"[\d.]+", value.replace(",", ""))

        if index < len(numbers):

            return float(numbers[index])

        return float(numbers[0]) if numbers else None

