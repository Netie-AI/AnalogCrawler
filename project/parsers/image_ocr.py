"""OCR for block diagrams and package drawings in public datasheets."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class OCRResult:
    """OCR extraction result."""

    file_path: Path
    text: str = ""
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ImageOCR:
    """
    Extract text from schematic/diagram images using pytesseract when available.

    Gracefully degrades when Tesseract is not installed.
    """

    def extract_text(self, image_path: Path | str) -> OCRResult:
        path = Path(image_path)
        if not path.exists():
            raise FileNotFoundError(f"Image not found: {path}")

        result = OCRResult(file_path=path)
        try:
            import pytesseract
            from PIL import Image

            img = Image.open(path)
            data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
            texts = [t for t in data.get("text", []) if t.strip()]
            confidences = [
                float(c) for c in data.get("conf", []) if str(c).lstrip("-").isdigit() and float(c) >= 0
            ]
            result.text = " ".join(texts)
            result.confidence = sum(confidences) / len(confidences) if confidences else None
            result.metadata["engine"] = "pytesseract"
        except ImportError:
            logger.info("pytesseract/PIL not available; OCR skipped for %s", path)
            result.metadata["engine"] = "none"
            result.metadata["note"] = "Install pytesseract and Tesseract OCR for image text extraction"
        except Exception as exc:
            logger.warning("OCR failed for %s: %s", path, exc)
            result.metadata["error"] = str(exc)
        return result

    def extract_from_pdf_page(self, pdf_path: Path | str, page_index: int = 0) -> OCRResult:
        """Render a PDF page to image and run OCR."""
        path = Path(pdf_path)
        try:
            import fitz
            from PIL import Image

            doc = fitz.open(path)
            page = doc[page_index]
            pix = page.get_pixmap(dpi=200)
            img_path = path.with_suffix(f".page{page_index}.png")
            pix.save(str(img_path))
            doc.close()
            result = self.extract_text(img_path)
            result.metadata["source_pdf"] = str(path)
            result.metadata["page_index"] = page_index
            return result
        except Exception as exc:
            logger.warning("PDF page OCR failed: %s", exc)
            return OCRResult(
                file_path=path,
                metadata={"error": str(exc), "page_index": page_index},
            )
