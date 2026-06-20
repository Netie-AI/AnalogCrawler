"""PDF parser extracting text, tables, and metadata from public datasheets."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class PDFParseResult:
    """Structured output from PDF parsing."""

    file_path: Path
    page_count: int = 0
    text: str = ""
    pages: list[str] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    title: str | None = None
    author: str | None = None


class PDFParser:
    """Parse PDF datasheets using pdfplumber with PyMuPDF fallback."""

    def parse(self, file_path: Path | str) -> PDFParseResult:
        """Extract text, tables, and metadata from a PDF file."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF not found: {path}")

        result = PDFParseResult(file_path=path)
        result.metadata = self._extract_metadata_fitz(path)
        result.title = result.metadata.get("title")
        result.author = result.metadata.get("author")

        try:
            self._parse_with_pdfplumber(path, result)
        except Exception as exc:
            logger.warning("pdfplumber failed for %s: %s; trying fitz", path, exc)
            self._parse_with_fitz(path, result)

        result.text = "\n\n".join(result.pages)
        return result

    @staticmethod
    def _parse_with_pdfplumber(path: Path, result: PDFParseResult) -> None:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            result.page_count = len(pdf.pages)
            for page in pdf.pages:
                text = page.extract_text() or ""
                result.pages.append(text)
                tables = page.extract_tables() or []
                for table in tables:
                    cleaned = [[cell or "" for cell in row] for row in table]
                    result.tables.append(cleaned)

    @staticmethod
    def _parse_with_fitz(path: Path, result: PDFParseResult) -> None:
        import fitz

        doc = fitz.open(path)
        result.page_count = doc.page_count
        for page in doc:
            result.pages.append(page.get_text())
        doc.close()

    @staticmethod
    def _extract_metadata_fitz(path: Path) -> dict[str, Any]:
        try:
            import fitz

            doc = fitz.open(path)
            meta = doc.metadata or {}
            doc.close()
            return dict(meta)
        except Exception:
            return {}

    def extract_specs(self, parse_result: PDFParseResult) -> dict[str, str]:
        """Heuristically extract electrical specs from parsed PDF text."""
        specs: dict[str, str] = {}
        patterns = {
            "supply_voltage": r"(?:supply|input)\s+voltage[:\s]+([^\n]+)",
            "output_current": r"output\s+current[:\s]+([^\n]+)",
            "package": r"(?:package|ordering)[:\s]+([^\n]+)",
            "pin_count": r"(\d+)\s*(?:-pin|pin\s+package|pins)",
            "frequency": r"(?:switching|operating)\s+frequency[:\s]+([^\n]+)",
        }
        text = parse_result.text.lower()
        for key, pattern in patterns.items():
            match = re.search(pattern, text, re.I)
            if match:
                specs[key] = match.group(1).strip()
        return specs

    def extract_pin_table(self, parse_result: PDFParseResult) -> list[dict[str, str]]:
        """Extract pinout rows from table data."""
        pins: list[dict[str, str]] = []
        for table in parse_result.tables:
            if not table or len(table[0]) < 2:
                continue
            header = [c.lower() for c in table[0]]
            if not any("pin" in h for h in header):
                continue
            for row in table[1:]:
                if len(row) >= 2:
                    pins.append({"number": row[0], "name": row[1], "function": row[2] if len(row) > 2 else ""})
        return pins
