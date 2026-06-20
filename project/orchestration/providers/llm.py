"""LLM extraction providers with free-tier fallback chain."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod

import httpx

from project.config import AppConfig

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @abstractmethod
    async def extract_product_fields(self, text: str, part_number: str) -> dict | None:
        """Extract structured fields from text; return None on failure."""


class GroqLLMProvider(LLMProvider):
    name = "groq"

    async def extract_product_fields(self, text: str, part_number: str) -> dict | None:
        key = self.config.orchestration.groq_api_key
        if not key:
            return None
        prompt = (
            f"Extract JSON for IC part {part_number}: "
            '{"category","voltage","current","package","pins","applications"}. '
            f"Text:\n{text[:4000]}"
        )
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": self.config.orchestration.groq_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0,
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception as exc:
            logger.warning("Groq extraction failed: %s", exc)
            return None


class OpenRouterLLMProvider(LLMProvider):
    name = "openrouter"

    async def extract_product_fields(self, text: str, part_number: str) -> dict | None:
        key = self.config.orchestration.openrouter_api_key
        if not key:
            return None
        prompt = (
            f"Extract JSON for IC {part_number}: category, voltage, current, package, pins, applications.\n"
            f"{text[:4000]}"
        )
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                response = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "HTTP-Referer": "https://analog-kg.local",
                    },
                    json={
                        "model": self.config.orchestration.openrouter_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0,
                    },
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                start = content.find("{")
                end = content.rfind("}") + 1
                if start >= 0 and end > start:
                    return json.loads(content[start:end])
        except Exception as exc:
            logger.warning("OpenRouter extraction failed: %s", exc)
            return None


class HeuristicLLMProvider(LLMProvider):
    """Rule-based extraction — always available, no API."""

    name = "heuristic"

    async def extract_product_fields(self, text: str, part_number: str) -> dict | None:
        import re

        result: dict = {"part_number": part_number.upper()}
        lower = text.lower()
        categories = {
            "ldo": "LDO",
            "buck": "Buck",
            "boost": "Boost",
            "adc": "ADC",
            "dac": "DAC",
            "op amp": "OpAmp",
            "comparator": "Comparator",
        }
        for kw, cat in categories.items():
            if kw in lower:
                result["category"] = cat
                break
        vin = re.search(r"v(?:in|input)[:\s]*([\d.]+)\s*v", lower)
        if vin:
            result["voltage"] = vin.group(1)
        pkg = re.search(r"(qfn|son|soic|sot-?\d+|dfn|tssop|msop|dip-\d+)", lower)
        if pkg:
            result["package"] = pkg.group(1).upper()
        return result


LLM_PROVIDER_CLASSES: dict[str, type[LLMProvider]] = {
    "groq": GroqLLMProvider,
    "openrouter": OpenRouterLLMProvider,
    "heuristic": HeuristicLLMProvider,
}


class FallbackLLMChain:
    """Try LLM providers in order; heuristic always succeeds as last resort."""

    def __init__(self, config: AppConfig) -> None:
        self._providers = [
            LLM_PROVIDER_CLASSES[n](config)
            for n in config.orchestration.llm_providers
            if n in LLM_PROVIDER_CLASSES
        ]

    async def extract(self, text: str, part_number: str) -> tuple[dict, str]:
        for provider in self._providers:
            result = await provider.extract_product_fields(text, part_number)
            if result:
                return result, provider.name
        return {"part_number": part_number.upper()}, "none"
