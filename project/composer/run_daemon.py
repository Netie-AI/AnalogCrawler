#!/usr/bin/env python3
"""24/7 continuous crawler daemon for the Analog Circuit Intelligence Database."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
import time
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from project.agents.crawler import CrawlerAgent, SCRAPER_REGISTRY
from project.agents.deduplicator import DeduplicatorAgent
from project.agents.graph_builder import GraphBuilderAgent
from project.composer.incremental_update import IncrementalUpdater
from project.composer.pipeline import run_ingest_batch
from project.config import AppConfig, configure_data_root, ensure_directories, load_config
from project.models.product import Product
from project.orchestration.dag import DAGRunner, load_dag_spec

DEFAULT_DATA_ROOT = Path(r"E:\Analog KG")


def setup_logging(log_dir: Path, level: str) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "daemon.log"
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = RotatingFileHandler(log_file, maxBytes=20_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)


def load_seed_queries(seed_file: Path) -> list[str]:
    if not seed_file.exists():
        return ["LM358", "TPS7A47", "TPS62130", "LDO", "ADC", "RS8522"]
    data = yaml.safe_load(seed_file.read_text(encoding="utf-8")) or {}
    ordered_keys = ("popular_parts", "prefixes", "categories")
    queries: list[str] = []
    for key in ordered_keys:
        queries.extend(data.get(key, []))
    seen: set[str] = set()
    unique: list[str] = []
    for q in queries:
        key = q.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(q.strip())
    return unique


async def hydrate_store_from_disk(builder: GraphBuilderAgent, products_path: Path) -> int:
    if not products_path.exists():
        return 0
    try:
        raw = json.loads(products_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        logging.warning("Could not parse existing products file: %s", products_path)
        return 0
    loaded = 0
    for item in raw:
        try:
            product = Product.model_validate(item)
            await builder.postgres.upsert_product(product)
            loaded += 1
        except Exception as exc:
            logging.debug("Skip corrupt product row: %s", exc)
    logging.info("Hydrated %d products from %s", loaded, products_path)
    return loaded


def append_kg_records(
    builder: GraphBuilderAgent,
    products: list[Product],
    kg_path: Path,
    seen_record_ids: set[str],
) -> int:
    records = builder.build_kg_training_records(products)
    new_records: list[dict] = []
    for record in records:
        rid = record.get("id") or f"{record.get('source')}:{record.get('target')}:{record.get('type')}"
        if rid in seen_record_ids:
            continue
        seen_record_ids.add(rid)
        new_records.append(record)
    if not new_records:
        return 0
    kg_path.parent.mkdir(parents=True, exist_ok=True)
    with kg_path.open("a", encoding="utf-8") as fh:
        for record in new_records:
            fh.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")
    return len(new_records)


def load_seen_kg_ids(kg_path: Path) -> set[str]:
    seen: set[str] = set()
    if not kg_path.exists():
        return seen
    with kg_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                rid = record.get("id") or (
                    f"{record.get('source')}:{record.get('target')}:{record.get('type')}"
                )
                if rid:
                    seen.add(rid)
            except json.JSONDecodeError:
                continue
    return seen


class DaemonController:
    def __init__(self) -> None:
        self.stop_requested = False

    def request_stop(self, *_args: object) -> None:
        self.stop_requested = True


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.open(encoding="utf-8") if line.strip())


def _count_images(images_dir: Path) -> int:
    if not images_dir.exists():
        return 0
    exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
    return sum(1 for p in images_dir.rglob("*") if p.is_file() and p.suffix.lower() in exts)


def _write_daemon_manifest(
    config: AppConfig,
    manifest_path: Path,
    cycle: int,
    cycle_ingested: int,
    total_ingested: int,
    cycle_scrape_errors: int,
    total_scrape_errors: int,
    crawler: CrawlerAgent,
    products_path: Path,
    kg_path: Path,
    *,
    running: bool,
) -> dict:
    existing: dict = {}
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    manifest = {
        "cycle": cycle,
        "updated_at": datetime.now(UTC).isoformat(),
        "cycle_ingested": cycle_ingested,
        "total_ingested_session": total_ingested,
        "cycle_scrape_errors": cycle_scrape_errors,
        "total_scrape_errors": total_scrape_errors,
        "dag_mode": config.orchestration.use_dag,
        "running": running,
        "data_root": str(config.data_dir),
        "products_file": str(products_path),
        "kg_training_file": str(kg_path),
        "image_count": _count_images(config.orchestration.images_dir),
        "vision_records": _count_jsonl(config.orchestration.training_dir / "vision_training.jsonl"),
        "scrape_manifest": crawler.manifest.stats,
        "dag_nodes": existing.get("dag_nodes", {}),
        "current_node": existing.get("current_node"),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _push_surveillance_overlay(cycle: int, cycle_ingested: int, total: int, manifest: dict) -> None:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from surveillance.push_client import push_status

        push_status(
            "analog",
            message=f"Cycle {cycle} +{cycle_ingested} products (session {total})",
            stats={
                "cycle": cycle,
                "cycle_ingested": cycle_ingested,
                "total_ingested_session": total,
                "image_count": manifest.get("image_count", 0),
                "vision_records": manifest.get("vision_records", 0),
            },
            tasks=[
                {"name": "scrape", "progress": min(1.0, cycle_ingested / 20)},
                {"name": "vision_scan", "progress": min(1.0, manifest.get("vision_records", 0) / 100)},
                {"name": "export_training", "progress": min(1.0, total / 500)},
            ],
        )
    except Exception:
        pass


async def run_daemon(
    config: AppConfig,
    manufacturers: list[str],
    queries: list[str],
    *,
    limit: int,
    batch_pause: float,
    cycle_pause: float,
    state_file: Path,
    products_path: Path,
    kg_path: Path,
    graph_path: Path,
) -> None:
    logger = logging.getLogger("acid.daemon")
    controller = DaemonController()
    if sys.platform == "win32":
        signal.signal(signal.SIGINT, controller.request_stop)
        signal.signal(signal.SIGTERM, controller.request_stop)
    else:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, controller.request_stop)

    crawler = CrawlerAgent(config)
    builder = GraphBuilderAgent(config)
    updater = IncrementalUpdater(state_file)
    seen_kg_ids = load_seen_kg_ids(kg_path)

    dag_runner: DAGRunner | None = None
    if config.orchestration.use_dag:
        dag_runner = DAGRunner(
            config,
            load_dag_spec(config.orchestration.dag_spec_path),
            builder=builder,
        )
        dag_runner.set_kg_export_path(kg_path)

    await builder.connect()
    await hydrate_store_from_disk(builder, products_path)

    cycle = 0
    total_ingested = 0
    total_scrape_errors = 0
    manifest_path = config.export_dir / "daemon_manifest.json"

    try:
        while not controller.stop_requested:
            cycle += 1
            cycle_start = time.monotonic()
            cycle_ingested = 0
            cycle_scrape_errors = 0
            logger.info("=== Cycle %d started (%d queries x %d manufacturers) ===", cycle, len(queries), len(manufacturers))

            for manufacturer in manufacturers:
                if controller.stop_requested:
                    break
                for query in queries:
                    if controller.stop_requested:
                        break
                    try:
                        batch = await run_ingest_batch(
                            config, query, manufacturer, limit,
                            dag_runner=dag_runner, crawler=crawler,
                        )
                        valid = batch.products
                        provider_used = batch.provider_used
                        cycle_scrape_errors += len(batch.scrape_errors)
                        total_scrape_errors += len(batch.scrape_errors)

                        to_ingest = [p for p in valid if updater.has_changed(p)]
                        if not to_ingest:
                            logger.debug("No changes: %s / %r", manufacturer, query)
                            await asyncio.sleep(batch_pause)
                            continue

                        if not dag_runner:
                            stored = await builder.ingest_products(to_ingest)
                        else:
                            stored = to_ingest

                        for product in stored:
                            updater.mark_updated(product)

                        cycle_ingested += len(stored)
                        total_ingested += len(stored)

                        count = await builder.postgres.export_json(str(products_path))
                        kg_added = append_kg_records(builder, stored, kg_path, seen_kg_ids)
                        updater.save()

                        graph = await builder.neo4j.export_graph_json()
                        graph_path.write_text(
                            json.dumps(graph, indent=2, default=str), encoding="utf-8"
                        )

                        logger.info(
                            "Batch %s/%r via %s: +%d products (total %d, +%d KG records, %d scrape errors)",
                            manufacturer,
                            query,
                            provider_used,
                            len(stored),
                            count,
                            kg_added,
                            len(batch.scrape_errors),
                        )

                        _write_daemon_manifest(
                            config, manifest_path, cycle, cycle_ingested, total_ingested,
                            cycle_scrape_errors, total_scrape_errors, crawler, products_path,
                            kg_path, running=True,
                        )
                    except Exception as exc:
                        logger.exception("Batch failed %s/%r: %s", manufacturer, query, exc)

                    await asyncio.sleep(batch_pause)

            crawler.save_manifest()

            manifest = _write_daemon_manifest(
                config, manifest_path, cycle, cycle_ingested, total_ingested,
                cycle_scrape_errors, total_scrape_errors, crawler, products_path,
                kg_path, running=not controller.stop_requested,
            )

            _push_surveillance_overlay(cycle, cycle_ingested, total_ingested, manifest)

            elapsed = time.monotonic() - cycle_start
            logger.info(
                "=== Cycle %d complete: +%d products in %.1fs. Sleeping %.0fs ===",
                cycle,
                cycle_ingested,
                elapsed,
                cycle_pause,
            )

            slept = 0.0
            while slept < cycle_pause and not controller.stop_requested:
                await asyncio.sleep(min(5.0, cycle_pause - slept))
                slept += 5.0
    finally:
        updater.save()
        if dag_runner:
            await dag_runner.close()
        await builder.close()
        logger.info("Daemon stopped. Session total ingested: %d", total_ingested)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ACID crawler 24/7.")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=DEFAULT_DATA_ROOT,
        help=r"Root storage path (default: E:\Analog KG)",
    )
    parser.add_argument(
        "-m",
        "--manufacturer",
        action="append",
        choices=list(SCRAPER_REGISTRY.keys()),
        help="Manufacturer scraper(s); default: all",
    )
    parser.add_argument("--limit", type=int, default=10, help="Max results per query batch")
    parser.add_argument(
        "--batch-pause",
        type=float,
        default=3.0,
        help="Seconds between query batches (rate limiting)",
    )
    parser.add_argument(
        "--cycle-pause",
        type=float,
        default=300.0,
        help="Seconds between full catalog cycles",
    )
    parser.add_argument(
        "--seed-file",
        type=Path,
        default=Path("project/seeds/query_catalog.yaml"),
    )
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    args = parser.parse_args()

    config = load_config(args.config)
    config = configure_data_root(config, args.data_root.resolve())
    ensure_directories(config)
    setup_logging(args.data_root / "logs", config.log_level)

    state_dir = args.data_root / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    products_path = config.export_dir / "products.json"
    kg_path = config.export_dir / "kg_training.jsonl"
    graph_path = config.export_dir / "graph_snapshot.json"

    manufacturers = args.manufacturer or list(SCRAPER_REGISTRY.keys())
    queries = load_seed_queries(args.seed_file.resolve())

    logging.info("ACID daemon starting")
    logging.info("Data root: %s", config.data_dir)
    logging.info("Manufacturers: %s", ", ".join(manufacturers))
    logging.info("Seed queries: %d", len(queries))
    logging.info("Exports: %s", config.export_dir)
    logging.info(
        "DAG mode: %s | search chain: %s",
        config.orchestration.use_dag,
        " → ".join(config.orchestration.search_providers),
    )

    asyncio.run(
        run_daemon(
            config,
            manufacturers,
            queries,
            limit=args.limit,
            batch_pause=args.batch_pause,
            cycle_pause=args.cycle_pause,
            state_file=state_dir / "incremental_state.json",
            products_path=products_path,
            kg_path=kg_path,
            graph_path=graph_path,
        )
    )


if __name__ == "__main__":
    main()
