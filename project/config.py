"""Configuration loader for the Analog Circuit Intelligence Database."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class RateLimitConfig(BaseModel):
    requests_per_second: float = 1.0
    burst: int = 5
    retry_attempts: int = 3
    retry_min_wait: float = 1.0
    retry_max_wait: float = 30.0


class StorageConfig(BaseModel):
    postgres_url: str = "postgresql+asyncpg://acid:acid@localhost:5432/acid"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "acid_password"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "analog_products"
    enable_postgres: bool = True
    enable_neo4j: bool = True
    enable_qdrant: bool = True


class ScraperConfig(BaseModel):
    user_agent: str = (
        "AnalogCircuitIntelligenceBot/0.1 (+https://github.com/example/acid; "
        "research/educational; respects robots.txt)"
    )
    respect_robots_txt: bool = True
    download_dir: Path = Field(default_factory=lambda: Path("data/downloads"))
    cache_dir: Path = Field(default_factory=lambda: Path("data/cache"))
    manifests_dir: Path = Field(default_factory=lambda: Path("data/manifests"))
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)


class APIConfig(BaseModel):
    github_token: str | None = None
    uspto_api_key: str | None = None
    reddit_client_id: str | None = None
    reddit_client_secret: str | None = None
    openai_api_key: str | None = None


class OrchestrationConfig(BaseModel):
    """Local DAG orchestration — free API fallback chains."""

    search_providers: list[str] = Field(
        default_factory=lambda: [
            "manufacturer",
            "duckduckgo",
            "searxng",
            "github",
            "openalex",
            "arxiv",
            "patents",
        ]
    )
    llm_providers: list[str] = Field(
        default_factory=lambda: ["groq", "openrouter", "heuristic"]
    )
    searxng_instances: list[str] = Field(
        default_factory=lambda: [
            "https://searx.be",
            "https://search.sapti.me",
            "https://searx.tiekoetter.com",
        ]
    )
    groq_api_key: str | None = None
    openrouter_api_key: str | None = None
    groq_model: str = "llama-3.1-8b-instant"
    openrouter_model: str = "google/gemma-2-9b-it:free"
    dag_spec_path: Path = Field(default_factory=lambda: Path("project/orchestration/dag.yaml"))
    use_dag: bool = True
    images_dir: Path = Field(default_factory=lambda: Path("data/images"))
    training_dir: Path = Field(default_factory=lambda: Path("data/training"))
    vision_prompts_path: Path = Field(
        default_factory=lambda: Path("project/prompts/vision_training.yaml")
    )
    collect_images: bool = True
    vision_ocr_enabled: bool = True
    openset_enabled: bool = True
    organize_research: bool = True


class AppConfig(BaseModel):
    scraper: ScraperConfig = Field(default_factory=ScraperConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    api: APIConfig = Field(default_factory=APIConfig)
    orchestration: OrchestrationConfig = Field(default_factory=OrchestrationConfig)
    log_level: str = "INFO"
    data_dir: Path = Field(default_factory=lambda: Path("data"))
    export_dir: Path = Field(default_factory=lambda: Path("data/exports"))


def configure_data_root(config: AppConfig, data_root: Path) -> AppConfig:
    """Centralize all storage paths under a single data root."""
    config.data_dir = data_root
    config.export_dir = data_root / "exports"
    config.scraper.download_dir = data_root / "downloads"
    config.scraper.cache_dir = data_root / "cache"
    config.scraper.manifests_dir = data_root / "manifests"
    config.orchestration.images_dir = data_root / "images"
    config.orchestration.training_dir = data_root / "training"
    return config


def _apply_env_overrides(config: AppConfig) -> AppConfig:
    """Apply environment variable overrides to configuration."""
    if ua := os.getenv("ACID_USER_AGENT"):
        config.scraper.user_agent = ua
    if d := os.getenv("ACID_DOWNLOAD_DIR"):
        config.scraper.download_dir = Path(d)
    if d := os.getenv("ACID_DATA_DIR"):
        config.data_dir = Path(d)
    if d := os.getenv("ACID_EXPORT_DIR"):
        config.export_dir = Path(d)
    elif d := os.getenv("ACID_DATA_DIR"):
        config.export_dir = Path(d) / "exports"
    if d := os.getenv("ACID_MANIFESTS_DIR"):
        config.scraper.manifests_dir = Path(d)
    elif d := os.getenv("ACID_DATA_DIR"):
        config.scraper.manifests_dir = Path(d) / "manifests"
    if url := os.getenv("DATABASE_URL"):
        config.storage.postgres_url = url
    if uri := os.getenv("NEO4J_URI"):
        config.storage.neo4j_uri = uri
    if user := os.getenv("NEO4J_USER"):
        config.storage.neo4j_user = user
    if pwd := os.getenv("NEO4J_PASSWORD"):
        config.storage.neo4j_password = pwd
    if url := os.getenv("QDRANT_URL"):
        config.storage.qdrant_url = url
    config.api.github_token = os.getenv("GITHUB_TOKEN") or config.api.github_token
    config.api.uspto_api_key = os.getenv("USPTO_API_KEY") or config.api.uspto_api_key
    config.api.reddit_client_id = os.getenv("REDDIT_CLIENT_ID") or config.api.reddit_client_id
    config.api.reddit_client_secret = (
        os.getenv("REDDIT_CLIENT_SECRET") or config.api.reddit_client_secret
    )
    config.api.openai_api_key = os.getenv("OPENAI_API_KEY") or config.api.openai_api_key

    if providers := os.getenv("ACID_SEARCH_PROVIDERS"):
        config.orchestration.search_providers = [p.strip() for p in providers.split(",") if p.strip()]
    if llm := os.getenv("ACID_LLM_PROVIDERS"):
        config.orchestration.llm_providers = [p.strip() for p in llm.split(",") if p.strip()]
    if instances := os.getenv("ACID_SEARXNG_INSTANCES"):
        config.orchestration.searxng_instances = [u.strip() for u in instances.split(",") if u.strip()]
    config.orchestration.groq_api_key = os.getenv("GROQ_API_KEY") or os.getenv("ACID_GROQ_API_KEY")
    config.orchestration.openrouter_api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv(
        "ACID_OPENROUTER_API_KEY"
    )
    if model := os.getenv("ACID_GROQ_MODEL"):
        config.orchestration.groq_model = model
    if model := os.getenv("ACID_OPENROUTER_MODEL"):
        config.orchestration.openrouter_model = model
    if dag := os.getenv("ACID_DAG_SPEC"):
        config.orchestration.dag_spec_path = Path(dag)
    if val := os.getenv("ACID_USE_DAG"):
        config.orchestration.use_dag = val.lower() in ("1", "true", "yes")
    if d := os.getenv("ACID_IMAGES_DIR"):
        config.orchestration.images_dir = Path(d)
    if d := os.getenv("ACID_TRAINING_DIR"):
        config.orchestration.training_dir = Path(d)
    if val := os.getenv("ACID_COLLECT_IMAGES"):
        config.orchestration.collect_images = val.lower() in ("1", "true", "yes")
    if val := os.getenv("ACID_VISION_OCR"):
        config.orchestration.vision_ocr_enabled = val.lower() in ("1", "true", "yes")

    if level := os.getenv("LOG_LEVEL"):
        config.log_level = level
    for flag, attr in (
        ("ENABLE_POSTGRES", "enable_postgres"),
        ("ENABLE_NEO4J", "enable_neo4j"),
        ("ENABLE_QDRANT", "enable_qdrant"),
    ):
        val = os.getenv(flag)
        if val is not None:
            setattr(config.storage, attr, val.lower() in ("1", "true", "yes"))
    return config


def load_config(config_path: Path | str | None = None) -> AppConfig:
    """Load application configuration from YAML, env.local, and environment."""
    env_local = Path("env.local")
    if env_local.exists():
        load_dotenv(env_local)
    load_dotenv()
    path = Path(config_path) if config_path else Path("config.yaml")
    data: dict[str, Any] = {}
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    config = AppConfig.model_validate(data)
    return _apply_env_overrides(config)


def ensure_directories(config: AppConfig) -> None:
    """Create required data directories."""
    for directory in (
        config.data_dir,
        config.export_dir,
        config.scraper.download_dir,
        config.scraper.cache_dir,
        config.scraper.manifests_dir,
        config.orchestration.images_dir,
        config.orchestration.training_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
