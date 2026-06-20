"""Circuit vision: OCR, image classification, connection extraction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml

from project.models.design_rules import extract_design_rules
from project.models.product import CircuitCategory, classify_category
from project.models.training import CircuitConnection, ImageAssetType, VisionTrainingRecord
from project.parsers.image_ocr import ImageOCR

logger = logging.getLogger(__name__)

COMPONENT_REF = re.compile(r"\b([URCLDQTJ]\d+[A-Z]?)\b", re.I)
NET_NAME = re.compile(
    r"\b(VIN|VOUT|VCC|VEE|GND|AGND|DGND|FB|EN|PG|SW|BST|LX|AVDD|DVDD|IOVDD|"
    r"SDA|SCL|SCLK|MISO|MOSI|CLK|RESET|NRST|IN\+|IN-|OUT\+|OUT-|[A-Z]{2,8})\b"
)
PIN_REF = re.compile(r"\b([URCLD]\w+)\.(\d+)\b", re.I)


class CircuitVisionPipeline:
    """
    Scan images with OCR, classify type, extract connections and design rules.
    Supports iterative refinement prompts for fine-tuning workflows.
    """

    IMAGE_TYPE_KEYWORDS: dict[ImageAssetType, list[str]] = {
        ImageAssetType.BLOCK_DIAGRAM: ["block diagram", "functional block", "system diagram"],
        ImageAssetType.PINOUT: ["pin configuration", "pinout", "pin assignments", "pin functions"],
        ImageAssetType.TYPICAL_APPLICATION: ["typical application", "application circuit", "typical operating"],
        ImageAssetType.EVAL_SCHEMATIC: ["evaluation", "evm", "eval board", "reference schematic"],
        ImageAssetType.PCB_LAYOUT: ["pcb layout", "board layout", "top layer", "bottom layer"],
        ImageAssetType.FOOTPRINT: ["land pattern", "footprint", "recommended pad", "solder paste"],
        ImageAssetType.PACKAGE_DRAWING: ["package outline", "mechanical drawing", "dimension"],
        ImageAssetType.TIMING_DIAGRAM: ["timing diagram", "switching waveform", "timing chart"],
    }

    def __init__(self, prompts_path: Path | str | None = None) -> None:
        self.ocr = ImageOCR()
        self.prompts = self._load_prompts(prompts_path or Path("project/prompts/vision_training.yaml"))
        self.min_confidence = float(
            self.prompts.get("iteration", {}).get("min_confidence_to_accept", 0.85)
        )

    @staticmethod
    def _load_prompts(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def classify_image_type(self, ocr_text: str, filename: str = "") -> tuple[ImageAssetType, float]:
        combined = (ocr_text + " " + filename).lower()
        best_type = ImageAssetType.UNKNOWN
        best_score = 0.0
        for img_type, keywords in self.IMAGE_TYPE_KEYWORDS.items():
            hits = sum(1 for kw in keywords if kw in combined)
            score = hits / max(len(keywords), 1)
            if score > best_score:
                best_score = score
                best_type = img_type
        return best_type, min(best_score + 0.2, 1.0) if best_type != ImageAssetType.UNKNOWN else 0.3

    def extract_connections(self, ocr_text: str) -> tuple[list[CircuitConnection], list[str], list[str]]:
        components = list(dict.fromkeys(m.group(1).upper() for m in COMPONENT_REF.finditer(ocr_text)))
        nets = list(dict.fromkeys(m.group(1).upper() for m in NET_NAME.finditer(ocr_text)))
        connections: list[CircuitConnection] = []

        for pin_match in PIN_REF.finditer(ocr_text):
            ref, pin = pin_match.group(1).upper(), pin_match.group(2)
            for net in nets[:20]:
                if net in ocr_text[max(0, pin_match.start() - 40) : pin_match.end() + 40]:
                    connections.append(
                        CircuitConnection(
                            net=net,
                            from_ref=f"{ref}.{pin}",
                            component_refs=[ref],
                            confidence=0.6,
                        )
                    )

        if not connections and nets and components:
            for net in nets[:10]:
                connections.append(
                    CircuitConnection(
                        net=net,
                        component_refs=components[:5],
                        confidence=0.4,
                    )
                )

        return connections, components, nets

    def build_training_record(
        self,
        image_path: Path,
        *,
        part_number: str,
        manufacturer: str,
        category: str | CircuitCategory = CircuitCategory.UNKNOWN,
        package: str | None = None,
        footprint: str | None = None,
        image_url: str | None = None,
        extra_text: str = "",
    ) -> VisionTrainingRecord:
        ocr_result = self.ocr.extract_text(image_path)
        combined_text = ocr_result.text + " " + extra_text

        img_type, type_conf = self.classify_image_type(combined_text, image_path.name)
        connections, components, nets = self.extract_connections(combined_text)
        rules, spacing, crosstalk, fp_notes = extract_design_rules(combined_text)

        cat = category.value if isinstance(category, CircuitCategory) else str(category)
        if cat == "Unknown" and combined_text:
            cat = classify_category(combined_text).value

        ocr_conf = (ocr_result.confidence or 0) / 100.0 if ocr_result.confidence and ocr_result.confidence > 1 else (ocr_result.confidence or 0.5)

        prompts_block = self.prompts.get("prompts", {})
        record = VisionTrainingRecord(
            image_path=str(image_path.resolve()),
            image_url=image_url,
            image_type=img_type,
            part_number=part_number.upper(),
            manufacturer=manufacturer,
            category=cat,
            package=package,
            footprint=footprint or package,
            ocr_text=ocr_result.text,
            ocr_confidence=ocr_conf,
            ocr_engine=ocr_result.metadata.get("engine"),
            connections=connections,
            components_detected=components,
            nets_detected=nets,
            design_rules=rules,
            spacing_notes=spacing,
            crosstalk_notes=crosstalk,
            footprint_notes=fp_notes,
            classification_confidence=type_conf,
            is_unknown_openset=cat == "Unknown" or img_type == ImageAssetType.UNKNOWN,
            prompts={
                "ocr_refine": prompts_block.get("ocr_refine", ""),
                "circuit_identify": prompts_block.get("circuit_identify", ""),
                "connection_extract": prompts_block.get("connection_extract", ""),
                "design_rules_extract": prompts_block.get("design_rules_extract", ""),
                "footprint_accumulate": prompts_block.get("footprint_accumulate", ""),
            },
            metadata={
                "ocr_passes_needed": self._estimate_ocr_passes(ocr_conf),
                "target_accuracy": self.prompts.get("target_ocr_accuracy", 1.0),
            },
        )
        return record

    def _estimate_ocr_passes(self, confidence: float) -> int:
        max_passes = int(self.prompts.get("iteration", {}).get("max_ocr_passes", 3))
        if confidence >= self.min_confidence:
            return 1
        return min(max_passes, max(2, int((1.0 - confidence) * max_passes) + 1))

    async def refine_with_llm(
        self,
        record: VisionTrainingRecord,
        llm_chain: Any,
    ) -> VisionTrainingRecord:
        """Optional LLM pass to improve classification/connections when confidence is low."""
        if record.classification_confidence >= self.min_confidence and (record.ocr_confidence or 0) >= self.min_confidence:
            return record

        prompt = record.prompts.get("circuit_identify", "") + f"\nOCR:\n{record.ocr_text[:2000]}"
        try:
            fields, provider = await llm_chain.extract(prompt, record.part_number)
            if fields.get("category"):
                record.category = str(fields["category"])
                record.classification_confidence = min(record.classification_confidence + 0.15, 0.95)
            record.is_unknown_openset = record.category == "Unknown"
            record.metadata["llm_refine_provider"] = provider
        except Exception as exc:
            logger.debug("LLM vision refine skipped: %s", exc)
        return record
