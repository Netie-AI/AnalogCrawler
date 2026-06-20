"""Deep-scrape public GitHub repos for analog IC references, PDFs, and netlists."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from project.config import AppConfig
from project.models.product import ExternalReference, ProductCreate, classify_category
from project.scrapers.base import RateLimiter
from project.scrapers.part_number import extract_part_numbers, looks_like_ic_part

logger = logging.getLogger(__name__)

SCHEMATIC_EXTS = {".sch", ".kicad_sch", ".asc", ".cir", ".sp", ".spi", ".net"}
DOC_EXTS = {".pdf", ".md", ".txt", ".html", ".csv", ".json", ".yaml", ".yml"}
MAX_FILES = 80
MAX_BYTES = 512_000


class GitHubRepoScraper:
    """Scan public repo trees via GitHub API — no clone required."""

    API = "https://api.github.com"

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._limiter = RateLimiter(0.4, burst=2)
        headers = {
            "User-Agent": config.scraper.user_agent,
            "Accept": "application/vnd.github+json",
        }
        if config.api.github_token:
            headers["Authorization"] = f"Bearer {config.api.github_token}"
        self._client = httpx.AsyncClient(headers=headers, timeout=30.0, follow_redirects=True)

    async def close(self) -> None:
        await self._client.aclose()

    async def scrape_repo_url(
        self,
        repo_url: str,
        *,
        category_hint: str | None = None,
        limit_parts: int = 5,
    ) -> dict[str, Any]:
        """Return part candidates, file refs, and raw text snippets from a repo."""
        owner, repo = self._parse_repo_url(repo_url)
        if not owner:
            return {"parts": [], "files": [], "repos": []}

        tree = await self._list_tree(owner, repo)
        text_blob = " ".join(
            f["path"] for f in tree if f.get("path")
        )
        parts = extract_part_numbers(f"{owner}/{repo} {text_blob}", limit=limit_parts)

        files: list[dict[str, str]] = []
        download_dir = self.config.scraper.download_dir / "github" / f"{owner}_{repo}"
        for entry in tree[:MAX_FILES]:
            path = entry.get("path", "")
            ext = Path(path).suffix.lower()
            if ext not in SCHEMATIC_EXTS | DOC_EXTS:
                continue
            url = entry.get("url") or f"https://github.com/{owner}/{repo}/blob/main/{path}"
            files.append({"path": path, "url": url, "type": ext.lstrip(".")})
            if ext == ".pdf" and len(files) <= 5:
                await self._maybe_download_raw(owner, repo, path, download_dir)

        products: list[ProductCreate] = []
        for part in parts:
            products.append(
                ProductCreate(
                    manufacturer="GitHub",
                    part_number=part,
                    description=f"{part} referenced in {owner}/{repo}",
                    category=classify_category(category_hint or text_blob),
                    raw_metadata={
                        "github_repo": f"{owner}/{repo}",
                        "github_url": repo_url,
                        "source": "github_repo_scrape",
                    },
                    github_repos=[
                        ExternalReference(
                            source="GitHub",
                            url=repo_url,
                            title=f"{owner}/{repo}",
                            metadata={"scraped_files": len(files), "parts_found": parts},
                        )
                    ],
                )
            )

        return {
            "parts": parts,
            "files": files,
            "products": products,
            "repo": f"{owner}/{repo}",
        }

    async def scrape_search_hits(
        self,
        hits: list[Any],
        *,
        category_hint: str | None = None,
        limit_repos: int = 3,
    ) -> list[ProductCreate]:
        products: list[ProductCreate] = []
        seen_repos: set[str] = set()
        for hit in hits:
            if hit.source != "github" and "github.com" not in (hit.url or ""):
                continue
            repo_url = self._repo_root(hit.url)
            if not repo_url or repo_url in seen_repos:
                continue
            seen_repos.add(repo_url)
            try:
                result = await self.scrape_repo_url(
                    repo_url, category_hint=category_hint, limit_parts=3
                )
                products.extend(result.get("products", []))
            except Exception as exc:
                logger.warning("GitHub repo scrape failed %s: %s", repo_url, exc)
            if len(seen_repos) >= limit_repos:
                break
        return products

    def _parse_repo_url(self, url: str) -> tuple[str, str]:
        parsed = urlparse(url)
        if "github.com" not in parsed.netloc:
            return "", ""
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) < 2:
            return "", ""
        return parts[0], parts[1]

    def _repo_root(self, url: str) -> str:
        owner, repo = self._parse_repo_url(url)
        return f"https://github.com/{owner}/{repo}" if owner and repo else ""

    async def _list_tree(self, owner: str, repo: str) -> list[dict]:
        await self._limiter.acquire()
        response = await self._client.get(
            f"{self.API}/repos/{owner}/{repo}/git/trees/main",
            params={"recursive": "1"},
        )
        if response.status_code == 404:
            response = await self._client.get(
                f"{self.API}/repos/{owner}/{repo}/git/trees/master",
                params={"recursive": "1"},
            )
        if response.status_code != 200:
            return []
        data = response.json()
        return [
            {"path": t.get("path", ""), "type": t.get("type"), "url": t.get("url")}
            for t in data.get("tree", [])
            if t.get("type") == "blob"
        ]

    async def _maybe_download_raw(
        self, owner: str, repo: str, path: str, dest_dir: Path
    ) -> Path | None:
        await self._limiter.acquire()
        raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/main/{path}"
        try:
            response = await self._client.get(raw_url)
            if response.status_code == 404:
                raw_url = raw_url.replace("/main/", "/master/")
                response = await self._client.get(raw_url)
            if response.status_code != 200 or len(response.content) > MAX_BYTES:
                return None
            dest_dir.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^\w\-.]", "_", Path(path).name)
            dest = dest_dir / safe
            dest.write_bytes(response.content)
            return dest
        except Exception as exc:
            logger.debug("GitHub raw download skip %s: %s", path, exc)
            return None
