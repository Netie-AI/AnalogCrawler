"""Neo4j graph storage for product relationships."""

from __future__ import annotations

import logging
from typing import Any

from project.config import AppConfig
from project.models.product import Product

logger = logging.getLogger(__name__)


class Neo4jStore:
    """Knowledge graph storage with in-memory fallback."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._driver = None
        self._fallback_graph: dict[str, Any] = {"nodes": [], "edges": []}
        self._using_fallback = False

    async def connect(self) -> None:
        if not self.config.storage.enable_neo4j:
            logger.info("Neo4j disabled; using in-memory graph fallback")
            self._using_fallback = True
            return

        try:
            from neo4j import AsyncGraphDatabase

            self._driver = AsyncGraphDatabase.driver(
                self.config.storage.neo4j_uri,
                auth=(self.config.storage.neo4j_user, self.config.storage.neo4j_password),
            )
            await self._driver.verify_connectivity()
            logger.info("Connected to Neo4j")
        except Exception as exc:
            logger.warning("Neo4j unavailable (%s); using in-memory fallback", exc)
            self._using_fallback = True

    async def close(self) -> None:
        if self._driver:
            await self._driver.close()

    async def upsert_product_node(self, product: Product) -> None:
        """Create or update a Product node."""
        if self._using_fallback:
            self._upsert_fallback_node(product)
            return

        query = """
        MERGE (p:Product {product_id: $product_id})
        SET p.manufacturer = $manufacturer,
            p.part_number = $part_number,
            p.category = $category,
            p.description = $description,
            p.updated_at = datetime()
        """
        async with self._driver.session() as session:
            await session.run(
                query,
                product_id=str(product.product_id),
                manufacturer=product.manufacturer,
                part_number=product.part_number,
                category=product.category.value,
                description=product.description,
            )

    async def link_related_products(
        self, product: Product, related: list[str]
    ) -> None:
        """Create RELATED_TO edges between products."""
        if self._using_fallback:
            for rel in related:
                self._fallback_graph["edges"].append(
                    {
                        "from": product.part_number,
                        "to": rel,
                        "type": "RELATED_TO",
                    }
                )
            return

        query = """
        MATCH (p:Product {product_id: $product_id})
        MERGE (r:Product {part_number: $related_part})
        MERGE (p)-[:RELATED_TO]->(r)
        """
        async with self._driver.session() as session:
            for rel in related:
                await session.run(
                    query,
                    product_id=str(product.product_id),
                    related_part=rel,
                )

    async def link_external_resource(
        self, product: Product, resource_type: str, url: str, title: str | None = None
    ) -> None:
        """Link patents, GitHub repos, forum threads, etc."""
        if self._using_fallback:
            self._fallback_graph["edges"].append(
                {
                    "from": product.part_number,
                    "to": url,
                    "type": resource_type,
                    "title": title,
                }
            )
            return

        query = """
        MATCH (p:Product {product_id: $product_id})
        MERGE (e:ExternalResource {url: $url})
        SET e.type = $resource_type, e.title = $title
        MERGE (p)-[:HAS_RESOURCE]->(e)
        """
        async with self._driver.session() as session:
            await session.run(
                query,
                product_id=str(product.product_id),
                url=url,
                resource_type=resource_type,
                title=title,
            )

    async def export_graph_json(self) -> dict[str, Any]:
        """Export graph for debugging."""
        if self._using_fallback:
            return self._fallback_graph

        query = """
        MATCH (n)-[r]->(m)
        RETURN labels(n) AS from_labels, properties(n) AS from_props,
               type(r) AS rel, properties(m) AS to_props, labels(m) AS to_labels
        LIMIT 500
        """
        edges = []
        async with self._driver.session() as session:
            result = await session.run(query)
            async for record in result:
                edges.append(
                    {
                        "from": record["from_props"],
                        "rel": record["rel"],
                        "to": record["to_props"],
                    }
                )
        return {"edges": edges}

    def _upsert_fallback_node(self, product: Product) -> None:
        node = {
            "product_id": str(product.product_id),
            "manufacturer": product.manufacturer,
            "part_number": product.part_number,
            "category": product.category.value,
        }
        existing = {
            n["part_number"]
            for n in self._fallback_graph["nodes"]
            if n.get("part_number")
        }
        if product.part_number not in existing:
            self._fallback_graph["nodes"].append(node)
