"""Qdrant vector storage for semantic search / RAG."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from project.config import AppConfig
from project.models.product import Product, ProductSearchResult

logger = logging.getLogger(__name__)


class QdrantStore:
    """Vector database adapter with in-memory fallback."""

    VECTOR_SIZE = 384

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._client = None
        self._fallback_vectors: dict[str, dict[str, Any]] = {}
        self._using_fallback = False

    async def connect(self) -> None:
        if not self.config.storage.enable_qdrant:
            logger.info("Qdrant disabled; using in-memory vector fallback")
            self._using_fallback = True
            return

        try:
            from qdrant_client import AsyncQdrantClient
            from qdrant_client.models import Distance, VectorParams

            self._client = AsyncQdrantClient(url=self.config.storage.qdrant_url)
            collections = await self._client.get_collections()
            names = [c.name for c in collections.collections]
            if self.config.storage.qdrant_collection not in names:
                await self._client.create_collection(
                    collection_name=self.config.storage.qdrant_collection,
                    vectors_config=VectorParams(
                        size=self.VECTOR_SIZE,
                        distance=Distance.COSINE,
                    ),
                )
            logger.info("Connected to Qdrant")
        except Exception as exc:
            logger.warning("Qdrant unavailable (%s); using in-memory fallback", exc)
            self._using_fallback = True

    async def close(self) -> None:
        if self._client:
            await self._client.close()

    async def upsert_product_vector(self, product: Product) -> str:
        """Embed and store product for semantic search."""
        vector = self._embed_product(product)
        point_id = str(product.product_id)
        payload = {
            "manufacturer": product.manufacturer,
            "part_number": product.part_number,
            "category": product.category.value,
            "description": product.description,
        }

        if self._using_fallback:
            self._fallback_vectors[point_id] = {"vector": vector, "payload": payload}
            return point_id

        from qdrant_client.models import PointStruct

        await self._client.upsert(
            collection_name=self.config.storage.qdrant_collection,
            points=[
                PointStruct(id=point_id, vector=vector, payload=payload),
            ],
        )
        return point_id

    async def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Semantic search over stored products."""
        query_vector = self._embed_text(query)

        if self._using_fallback:
            results = []
            for pid, item in self._fallback_vectors.items():
                score = self._cosine_similarity(query_vector, item["vector"])
                results.append({"id": pid, "score": score, "payload": item["payload"]})
            results.sort(key=lambda x: x["score"], reverse=True)
            return results[:limit]

        from qdrant_client.models import SearchRequest

        hits = await self._client.search(
            collection_name=self.config.storage.qdrant_collection,
            query_vector=query_vector,
            limit=limit,
        )
        return [
            {"id": hit.id, "score": hit.score, "payload": hit.payload}
            for hit in hits
        ]

    def _embed_product(self, product: Product) -> list[float]:
        text = " ".join(
            filter(
                None,
                [
                    product.manufacturer,
                    product.part_number,
                    product.description,
                    product.category.value,
                    product.application,
                ],
            )
        )
        return self._embed_text(text)

    def _embed_text(self, text: str) -> list[float]:
        """
        Deterministic hash-based embedding for offline use.

        Replace with sentence-transformers or API embeddings in production.
        """
        digest = hashlib.sha384(text.lower().encode("utf-8")).digest()
        values = []
        for i in range(self.VECTOR_SIZE):
            byte = digest[i % len(digest)]
            values.append((byte / 255.0) * 2 - 1)
        return values

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(x * x for x in b) ** 0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)
