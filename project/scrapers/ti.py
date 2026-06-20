"""Texas Instruments public documentation scraper."""



from __future__ import annotations



import json

import logging

import re

from typing import Any

from urllib.parse import quote, urljoin



from bs4 import BeautifulSoup



from project.models.product import (

    ApplicationUseCase,

    CircuitCategory,

    ProductCreate,

    classify_category,

)

from project.scrapers.base import BaseScraper



logger = logging.getLogger(__name__)





class TIScraper(BaseScraper):

    """

    Scraper for TI.com public product pages and datasheets.



    Example URLs:

    - Search: https://www.ti.com/sitesearch/en-us/docs/universalsearch.tsp

    - Product: https://www.ti.com/product/LM358

    - Datasheet: https://www.ti.com/lit/ds/symlink/lm358.pdf

    """



    manufacturer = "Texas Instruments"

    base_url = "https://www.ti.com/product/"



    SEARCH_URL = "https://www.ti.com/sitesearch/en-us/docs/universalsearch.tsp"

    TI_ORIGIN = "https://www.ti.com"

    DATASHEET_PATTERN = "https://www.ti.com/lit/ds/symlink/{part_lower}.pdf"

    GPN_DATASHEET_PATTERN = "https://www.ti.com/lit/gpn/{part_lower}"



    async def search_products(self, query: str, limit: int = 25) -> list[ProductCreate]:

        """Search TI public site search (HTML fallback when API unavailable)."""

        params = {"searchTerm": query, "lang": "en-us"}

        try:

            response = await self.fetch_url(f"{self.SEARCH_URL}?{self._encode_params(params)}")

        except Exception as exc:

            logger.warning("TI search failed for %r: %s", query, exc)

            return self._stub_results(query, limit)



        soup = BeautifulSoup(response.text, "html.parser")

        results: list[ProductCreate] = []

        seen: set[str] = set()

        for link in soup.select("a[href*='/product/']"):

            href = link.get("href", "")

            part = self._extract_part_number(href)

            if not part or part in seen:

                continue

            from project.scrapers.part_number import looks_like_ic_part

            if not looks_like_ic_part(part, query):

                continue

            seen.add(part)

            title = link.get_text(strip=True) or part

            results.append(

                ProductCreate(

                    manufacturer=self.manufacturer,

                    part_number=part,

                    description=title,

                    category=classify_category(title),

                    datasheet_url=self.DATASHEET_PATTERN.format(part_lower=part.lower()),

                    raw_metadata={"source_url": urljoin(self.base_url, part)},

                )

            )

            if len(results) >= limit:

                break

        return results or self._stub_results(query, limit)



    async def get_product(self, part_number: str) -> ProductCreate | None:

        """Fetch product page metadata from public TI product URL."""

        part = part_number.upper()

        url = urljoin(self.base_url, part)

        try:

            response = await self.fetch_url(url)

        except Exception as exc:

            logger.warning("TI product fetch failed for %s: %s", part, exc)

            return None



        soup = BeautifulSoup(response.text, "html.parser")

        json_ld = self._parse_json_ld(soup)

        rubin = self._parse_rubin_blob(response.text)

        specs = self._extract_parametric_table(soup)

        package, pins = self._extract_package_table(soup)

        description = (

            json_ld.get("description")

            or self._extract_description(soup)

            or f"TI {part}"

        )

        category = classify_category(

            description + " " + " ".join(f"{k} {v}" for k, v in specs.items())

        )



        datasheet_url = self._resolve_datasheet_url(soup, part)

        reference_designs = self._extract_reference_designs(soup, part)

        eval_boards = self._extract_eval_boards(soup, part)

        app_notes = self._extract_application_notes(soup)

        spice_models = self._extract_links(soup, "pspice") + self._extract_links(soup, "universal-software")

        related = self._extract_related_parts(rubin)

        use_cases = self._infer_use_cases(description, specs, reference_designs)

        applications_text = ", ".join(uc.name for uc in use_cases) if use_cases else None



        voltage_min, voltage_max = self._specs_to_voltage(specs)

        current_max = self._specs_to_current(specs)

        frequency_max = self._specs_to_frequency(specs)



        return ProductCreate(

            manufacturer=self.manufacturer,

            part_number=part,

            description=description,

            category=category,

            subcategory=specs.get("type") or specs.get("rating"),

            family=rubin.get("similarParts", {}).get("familyId") if rubin else None,

            package=package or specs.get("package"),

            pins=pins or self._parse_int(specs.get("pin count")),

            voltage_min=voltage_min,

            voltage_max=voltage_max,

            current_max=current_max,

            frequency_max=frequency_max,

            application=applications_text,

            application_use_cases=use_cases,

            electrical_params=specs,

            datasheet_url=datasheet_url,

            reference_design_urls=reference_designs,

            eval_board_urls=eval_boards,

            application_note_urls=app_notes,

            spice_model_urls=spice_models,

            image_urls=self._extract_images(soup),

            related_products=related,

            raw_metadata={

                "source_url": url,

                "specs": specs,

                "json_ld": json_ld,

                "rubin": rubin,

            },

        )



    def _stub_results(self, query: str, limit: int) -> list[ProductCreate]:
        """Do not invent placeholder parts when live search fails."""
        logger.info("TI search returned no valid parts for %r", query)
        return []



    def _stub_product(self, part_number: str) -> ProductCreate:

        part = part_number.upper()

        return ProductCreate(

            manufacturer=self.manufacturer,

            part_number=part,

            description=f"TI {part} (stub — configure network access for live data)",

            category=CircuitCategory.UNKNOWN,

            datasheet_url=self.DATASHEET_PATTERN.format(part_lower=part.lower()),

            raw_metadata={"stub": True, "example_url": urljoin(self.base_url, part)},

        )



    @staticmethod

    def _encode_params(params: dict[str, str]) -> str:

        return "&".join(f"{quote(k)}={quote(v)}" for k, v in params.items())



    @staticmethod

    def _extract_part_number(href: str) -> str | None:

        match = re.search(r"/product/([A-Za-z0-9\-]+)", href)

        return match.group(1).upper() if match else None



    @staticmethod

    def _extract_description(soup: BeautifulSoup) -> str | None:

        meta = soup.find("meta", attrs={"name": "description"})

        if meta and meta.get("content"):

            return str(meta["content"])

        h1 = soup.find("h1")

        return h1.get_text(strip=True) if h1 else None



    @staticmethod

    def _parse_json_ld(soup: BeautifulSoup) -> dict[str, Any]:

        for script in soup.find_all("script", type="application/ld+json"):

            if not script.string:

                continue

            try:

                data = json.loads(script.string)

            except json.JSONDecodeError:

                continue

            if isinstance(data, dict) and data.get("@type") == "Product":

                return data

        return {}



    @staticmethod

    def _parse_rubin_blob(html: str) -> dict[str, Any]:

        match = re.search(r"const _rubin = (\{.*?\});\s*", html, re.DOTALL)

        if not match:

            return {}

        try:

            return json.loads(match.group(1))

        except json.JSONDecodeError:

            return {}



    @staticmethod

    def _extract_parametric_table(soup: BeautifulSoup) -> dict[str, str]:

        specs: dict[str, str] = {}

        for row in soup.find_all("ti-multicolumn-list-row"):

            cells = [

                cell.get_text(strip=True)

                for cell in row.find_all("ti-multicolumn-list-cell")

            ]

            if len(cells) >= 2 and cells[0]:

                specs[cells[0].lower()] = cells[1]

        if specs:

            return specs

        for row in soup.select("tr, .spec-row, [data-spec]"):

            cells = row.find_all(["td", "th", "span"])

            if len(cells) >= 2:

                key = cells[0].get_text(strip=True).lower()

                val = cells[1].get_text(strip=True)

                if key:

                    specs[key] = val

        return specs



    @staticmethod

    def _extract_package_table(soup: BeautifulSoup) -> tuple[str | None, int | None]:

        for table in soup.find_all("table"):

            header = " ".join(

                th.get_text(strip=True).lower() for th in table.find_all("th")

            )

            if "package" not in header or "pin" not in header:

                continue

            for row in table.find_all("tr")[1:]:

                cells = [c.get_text(strip=True) for c in row.find_all(["td", "th"])]

                if len(cells) >= 2:

                    package = cells[0]

                    pins = TIScraper._parse_int(cells[1])

                    if package:

                        return package, pins

        return None, None



    def _resolve_datasheet_url(self, soup: BeautifulSoup, part: str) -> str:

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            text = anchor.get_text(strip=True).lower()

            if "/lit/gpn/" in href.lower() and part.lower() in href.lower():

                return self._abs_url(href)

            if text in ("data sheet", "pdf", "datasheet") and "/lit/" in href:

                return self._abs_url(href)

        return self.GPN_DATASHEET_PATTERN.format(part_lower=part.lower())



    def _extract_reference_designs(self, soup: BeautifulSoup, part: str) -> list[str]:

        links: list[str] = []

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            text = anchor.get_text(strip=True).lower()

            if "reference-design" in href.lower() or "reference design" in text:

                abs_url = self._abs_url(href)

                if abs_url not in links:

                    links.append(abs_url)

        search_rd = (

            f"{self.TI_ORIGIN}/reference-designs/index.html#search?keyword={quote(part)}"

        )

        if search_rd not in links:

            links.append(search_rd)

        return links



    def _extract_eval_boards(self, soup: BeautifulSoup, part: str) -> list[str]:

        boards: list[str] = []

        part_upper = part.upper()

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            if not href.startswith("/tool/"):

                continue

            label = (anchor.get_text(strip=True) + href).upper()

            if part_upper in label or part_upper[:6] in label:

                abs_url = self._abs_url(href)

                if abs_url not in boards:

                    boards.append(abs_url)

        return boards



    def _extract_application_notes(self, soup: BeautifulSoup) -> list[str]:

        notes: list[str] = []

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            if not re.search(r"/lit/(pdf|html)/", href, re.I):

                continue

            if any(skip in href.lower() for skip in ("mpqf", "package", "symbol", "/gpn/")):

                continue

            text = anchor.get_text(strip=True).lower()

            if href.lower().endswith(".pdf") or text in ("pdf", "html", "application note"):

                abs_url = self._abs_url(href)

                if abs_url not in notes and "/lit/" in abs_url:

                    notes.append(abs_url)

        return notes[:20]



    @staticmethod

    def _extract_related_parts(rubin: dict[str, Any]) -> list[str]:

        related: list[str] = []

        similar = rubin.get("similarParts", {})

        for part in similar.get("gpns", []):

            if part and part not in related:

                related.append(str(part).upper())

        return related



    @staticmethod

    def _infer_use_cases(

        description: str,

        specs: dict[str, str],

        reference_designs: list[str],

    ) -> list[ApplicationUseCase]:

        text = description.lower()

        cases: list[ApplicationUseCase] = []

        keyword_map = {

            "low-noise ldo regulation": ["low-noise", "ldo", "rf"],

            "industrial power supply": ["industrial", "36v", "high voltage"],

            "automotive power": ["automotive", "-q1", "aec"],

            "precision analog front-end": ["precision", "psrr", "noise"],

            "adjustable voltage regulation": ["adjustable output", "adjustable"],

        }

        combined = text + " " + " ".join(f"{k} {v}".lower() for k, v in specs.items())

        for name, keywords in keyword_map.items():

            if any(kw in combined for kw in keywords):

                tags = ["industry_standard"]

                if reference_designs:

                    tags.append("reference_design_method")

                cases.append(

                    ApplicationUseCase(

                        name=name,

                        description=f"Derived from public TI product documentation for {description[:120]}",

                        methodology_tags=tags,

                        source="ti_product_page",

                    )

                )

        if not cases and description:

            cases.append(

                ApplicationUseCase(

                    name=classify_category(description).value,

                    description=description[:200],

                    methodology_tags=["manufacturer_datasheet"],

                    source="ti_product_page",

                )

            )

        return cases



    def _abs_url(self, href: str) -> str:

        if href.startswith("http"):

            return href

        if href.startswith("//"):

            return f"https:{href}"

        return urljoin(self.TI_ORIGIN, href)



    @staticmethod

    def _extract_links(soup: BeautifulSoup, keyword: str) -> list[str]:

        links: list[str] = []

        for anchor in soup.find_all("a", href=True):

            href = anchor["href"]

            text = anchor.get_text(strip=True).lower()

            if keyword in href.lower() or keyword in text:

                abs_url = href if href.startswith("http") else urljoin("https://www.ti.com", href)

                if abs_url not in links:

                    links.append(abs_url)

        return links



    @staticmethod

    def _extract_images(soup: BeautifulSoup) -> list[str]:

        images: list[str] = []

        for img in soup.find_all("img", src=True):

            src = img["src"]

            if any(k in src.lower() for k in ("diagram", "package", "block", "product")):

                images.append(src if src.startswith("http") else urljoin("https://www.ti.com", src))

        return images



    @staticmethod

    def _specs_to_voltage(specs: dict[str, str]) -> tuple[float | None, float | None]:

        for key in ("vin (max) (v)", "vin (min) (v)", "input voltage"):

            if key in specs:

                if "max" in key:

                    vmax = TIScraper._parse_voltage(specs[key])

                elif "min" in key:

                    vmin = TIScraper._parse_voltage(specs[key])

                else:

                    return (

                        TIScraper._parse_voltage(specs[key]),

                        TIScraper._parse_voltage(specs[key], index=1),

                    )

        return (

            TIScraper._parse_voltage(specs.get("vin (min) (v)")),

            TIScraper._parse_voltage(specs.get("vin (max) (v)")),

        )



    @staticmethod

    def _specs_to_current(specs: dict[str, str]) -> float | None:

        for key in ("iout (max) (a)", "output current"):

            if key in specs:

                return TIScraper._parse_current(specs[key])

        return None



    @staticmethod

    def _specs_to_frequency(specs: dict[str, str]) -> float | None:

        for key in ("switching frequency", "fsw"):

            if key in specs:

                return TIScraper._parse_frequency(specs[key])

        return None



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



    @staticmethod

    def _parse_current(value: str | None) -> float | None:

        if not value:

            return None

        match = re.search(r"([\d.]+)\s*(mA|A|µA|uA)", value, re.I)

        if not match:

            match = re.search(r"([\d.]+)", value)

            if match:

                return float(match.group(1))

            return None

        num, unit = float(match.group(1)), match.group(2).lower()

        if unit == "ma":

            return num / 1000

        if unit in ("µa", "ua"):

            return num / 1_000_000

        return num



    @staticmethod

    def _parse_frequency(value: str | None) -> float | None:

        if not value:

            return None

        match = re.search(r"([\d.]+)\s*(Hz|kHz|MHz|GHz)", value, re.I)

        if not match:

            return None

        num, unit = float(match.group(1)), match.group(2).lower()

        multipliers = {"hz": 1, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}

        return num * multipliers.get(unit, 1)

