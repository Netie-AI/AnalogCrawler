"""Extract images/figures from public datasheet PDFs."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ExtractedFigure:
    file_path: Path
    page_index: int
    image_index: int
    width: int
    height: int
    source_pdf: Path
    metadata: dict[str, Any] = field(default_factory=dict)


class PDFImageExtractor:
    """Extract embedded images from PDF pages using PyMuPDF."""

    MIN_WIDTH = 80
    MIN_HEIGHT = 80

    def extract(
        self,
        pdf_path: Path | str,
        output_dir: Path,
        *,
        part_number: str,
        max_pages: int = 30,
    ) -> list[ExtractedFigure]:
        path = Path(pdf_path)
        if not path.exists():
            return []

        output_dir.mkdir(parents=True, exist_ok=True)
        figures: list[ExtractedFigure] = []

        try:
            import fitz
        except ImportError:
            logger.warning("PyMuPDF not available for image extraction")
            return []

        try:
            doc = fitz.open(path)
            for page_idx in range(min(doc.page_count, max_pages)):
                page = doc[page_idx]
                for img_idx, img in enumerate(page.get_images(full=True)):
                    xref = img[0]
                    try:
                        pix = fitz.Pixmap(doc, xref)
                        if pix.width < self.MIN_WIDTH or pix.height < self.MIN_HEIGHT:
                            continue
                        if pix.n >= 5:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        digest = hashlib.md5(pix.tobytes()).hexdigest()[:10]
                        fname = f"{part_number.upper()}_p{page_idx}_i{img_idx}_{digest}.png"
                        dest = output_dir / fname
                        pix.save(str(dest))
                        figures.append(
                            ExtractedFigure(
                                file_path=dest,
                                page_index=page_idx,
                                image_index=img_idx,
                                width=pix.width,
                                height=pix.height,
                                source_pdf=path,
                                metadata={"xref": xref},
                            )
                        )
                    except Exception as exc:
                        logger.debug("Skip image xref %s: %s", xref, exc)

                # Also render full page for schematic pages (high DPI)
                text = page.get_text().lower()
                if any(kw in text for kw in ("typical application", "pin configuration", "block diagram", "schematic")):
                    pix = page.get_pixmap(dpi=200)
                    digest = hashlib.md5(pix.tobytes()).hexdigest()[:10]
                    fname = f"{part_number.upper()}_page{page_idx}_{digest}.png"
                    dest = output_dir / fname
                    pix.save(str(dest))
                    figures.append(
                        ExtractedFigure(
                            file_path=dest,
                            page_index=page_idx,
                            image_index=-1,
                            width=pix.width,
                            height=pix.height,
                            source_pdf=path,
                            metadata={"rendered_page": True},
                        )
                    )
            doc.close()
        except Exception as exc:
            logger.warning("PDF image extraction failed for %s: %s", path, exc)

        return figures
