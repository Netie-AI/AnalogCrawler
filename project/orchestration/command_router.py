"""Structured search commands — LLM/heuristic planner for precise scraping."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from project.orchestration.context import DAGContext
from project.orchestration.providers.base import SearchHit, SearchResult
from project.orchestration.providers.registry import FallbackSearchChain
from project.scrapers.part_number import looks_like_ic_part

logger = logging.getLogger(__name__)

ALLOWED_ACTIONS = frozenset({"search", "crawl_part", "skip"})
ALLOWED_PROVIDERS = frozenset(
    {"manufacturer", "duckduckgo", "searxng", "github", "openalex", "arxiv", "patents"}
)

SYSTEM_PROMPT = """You are a search orchestrator for analog IC data collection.
Reply with ONLY a JSON array (max 3 items). Each item must be:
{"action":"search","provider":"duckduckgo|searxng|github|manufacturer","query":"precise query"}
Rules:
- Prefer exact part numbers (TPS62130, LM358) over vague categories.
- For category queries, search: "<category> site:ti.com datasheet filetype:pdf"
- Never invent part numbers. Never use stub or placeholder parts.
- If unsure, search GitHub for open reference designs instead.
"""


CATEGORY_ANCHOR_PARTS: dict[str, str] = {
    "afe": "ADS1256",
    "adc": "ADS1115",
    "dac": "DAC8552",
    "ldo": "TPS7A47",
    "opamp": "LM358",
    "comparator": "LM393",
    "buck converter": "TPS62130",
    "boost converter": "TPS61023",
    "rf front end": "LMH6881",
    "touch controller": "FDC2214",
    "battery charger": "BQ25895",
    "audio codec": "PCM5102",
    "motor driver": "DRV8833",
    "voltage reference": "REF5025",
    "current sense": "INA219",
}


def _heuristic_commands(query: str, manufacturer: str | None) -> list[dict[str, str]]:
    q = query.strip()
    lower = q.lower()
    upper = q.upper()
    commands: list[dict[str, str]] = []

    anchor = CATEGORY_ANCHOR_PARTS.get(lower)
    if anchor:
        commands.append({"action": "search", "provider": "manufacturer", "query": anchor})
        commands.append(
            {
                "action": "search",
                "provider": "duckduckgo",
                "query": f"{anchor} {q} datasheet",
            }
        )

    if looks_like_ic_part(upper, q):
        commands.append({"action": "search", "provider": "manufacturer", "query": upper})
        commands.append(
            {
                "action": "search",
                "provider": "duckduckgo",
                "query": f"{upper} datasheet {manufacturer or 'TI'}",
            }
        )
        return commands

    mfr = manufacturer or "TI"
    commands.append(
        {
            "action": "search",
            "provider": "duckduckgo",
            "query": f"{q} {mfr} part number datasheet",
        }
    )
    commands.append(
        {
            "action": "search",
            "provider": "searxng",
            "query": f"{q} analog IC site:ti.com OR site:analog.com",
        }
    )
    commands.append(
        {
            "action": "search",
            "provider": "github",
            "query": f"{q} analog reference design",
        }
    )
    return commands


def _parse_llm_commands(raw: str) -> list[dict[str, str]]:
    text = raw.strip()
    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    commands: list[dict[str, str]] = []
    for item in data[:3]:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action", "search")).lower()
        provider = str(item.get("provider", "duckduckgo")).lower()
        query = str(item.get("query", "")).strip()
        if action not in ALLOWED_ACTIONS or provider not in ALLOWED_PROVIDERS or not query:
            continue
        commands.append({"action": action, "provider": provider, "query": query})
    return commands


async def _llm_commands(ctx: DAGContext) -> list[dict[str, str]]:
    if ctx.llm_chain is None:
        return []
    groq = getattr(ctx.llm_chain, "_providers", None)
    if not groq:
        return []
    provider = None
    for candidate in groq:
        if getattr(candidate, "name", "") == "groq":
            provider = candidate
            break
    if provider is None:
        return []
    key = ctx.config.orchestration.groq_api_key
    if not key:
        return []
    user = (
        f"Original query: {ctx.query!r}\n"
        f"Manufacturer: {ctx.manufacturer or 'any'}\n"
        "Previous search returned no valid part numbers. Plan better searches."
    )
    try:
        import httpx

        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": ctx.config.orchestration.groq_model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user},
                    ],
                    "temperature": 0,
                },
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return _parse_llm_commands(content)
    except Exception as exc:
        logger.info("Command router LLM unavailable: %s", exc)
        return []


def _quality_hits(hits: list[SearchHit], query: str | None = None) -> list[SearchHit]:
    good: list[SearchHit] = []
    for hit in hits:
        if hit.part_number and looks_like_ic_part(hit.part_number, query):
            good.append(hit)
        elif hit.url and hit.title and not hit.part_number:
            good.append(hit)
    return good


async def execute_search_plan(
    ctx: DAGContext,
    chain: FallbackSearchChain,
    *,
    existing_hits: list[SearchHit] | None = None,
) -> tuple[list[SearchHit], list[SearchResult]]:
    """Run heuristic/LLM search commands until we have usable hits."""
    from project.orchestration.providers.base import SearchResult

    merged = list(existing_hits or [])
    attempts: list[SearchResult] = []
    seen: set[str] = set()
    for hit in merged:
        seen.add(hit.url or hit.title or hit.part_number)

    commands = await _llm_commands(ctx)
    if not commands:
        commands = _heuristic_commands(ctx.query, ctx.manufacturer)

    for cmd in commands:
        if cmd["action"] != "search":
            continue
        provider_name = cmd["provider"]
        query = cmd["query"]
        provider = next((p for p in chain._providers if p.name == provider_name), None)
        if provider is None:
            continue
        result = await provider.search(query, manufacturer=ctx.manufacturer, limit=ctx.limit)
        attempts.append(result)
        if not result.success:
            continue
        for hit in result.hits:
            key = hit.url or hit.title or hit.part_number
            if key in seen:
                continue
            seen.add(key)
            merged.append(hit)
        if _quality_hits(merged, ctx.query):
            logger.info("Command router recovered search for %r via %s", ctx.query, provider_name)
            break

    return merged[: ctx.limit], attempts
