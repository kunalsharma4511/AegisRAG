"""Qdrant hybrid collection + RBAC-filtered retrieval.

RBAC is enforced INSIDE the Qdrant query: the same `must` filter is attached to both
prefetch branches (dense, sparse) and to the fused outer query, so no chunk the caller
may not read is ever returned to application code, a reranker, or an LLM.
"""
import logging
from typing import Iterable

from qdrant_client import AsyncQdrantClient, models as qm

from app.core.config import settings
from app.core.roles import valid_roles

log = logging.getLogger(__name__)

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"

PAYLOAD_INDEXES: dict[str, qm.PayloadSchemaType] = {
    "allowed_roles": qm.PayloadSchemaType.KEYWORD,
    "doc_id": qm.PayloadSchemaType.KEYWORD,
    "department": qm.PayloadSchemaType.KEYWORD,
    "filename": qm.PayloadSchemaType.KEYWORD,
    "run_id": qm.PayloadSchemaType.KEYWORD,
    "page_number": qm.PayloadSchemaType.INTEGER,
    "created_at": qm.PayloadSchemaType.DATETIME,
}


class NoAccessError(Exception):
    """Caller has no valid roles, so nothing may be retrieved."""


def build_rbac_filter(user_roles: Iterable[str]) -> qm.Filter:
    roles = valid_roles(user_roles)
    if not roles:
        raise NoAccessError("user has no valid roles")
    return qm.Filter(
        must=[qm.FieldCondition(key="allowed_roles", match=qm.MatchAny(any=roles))]
    )


class QdrantStore:
    def __init__(self, client: AsyncQdrantClient | None = None, collection: str | None = None):
        self.client = client or AsyncQdrantClient(
            url=settings.qdrant_url, api_key=settings.qdrant_api_key or None
        )
        self.collection = collection or settings.qdrant_collection

    async def ensure_collection(self) -> None:
        """Idempotent: safe to call from every API replica at startup."""
        if not await self.client.collection_exists(self.collection):
            try:
                await self.client.create_collection(
                    collection_name=self.collection,
                    vectors_config={
                        DENSE_VECTOR: qm.VectorParams(
                            size=settings.dense_dim, distance=qm.Distance.COSINE
                        )
                    },
                    sparse_vectors_config={
                        # IDF modifier lets Qdrant apply BM25-style IDF server-side
                        SPARSE_VECTOR: qm.SparseVectorParams(modifier=qm.Modifier.IDF)
                    },
                )
            except Exception:  # another replica may have created it first
                if not await self.client.collection_exists(self.collection):
                    raise
        for field, schema in PAYLOAD_INDEXES.items():
            await self.client.create_payload_index(
                collection_name=self.collection, field_name=field, field_schema=schema
            )

    async def ensure_collection_exists(self) -> None:
        """Cheap check used before writes: recreate the collection if it vanished (e.g. Qdrant reset)."""
        if not await self.client.collection_exists(self.collection):
            await self.ensure_collection()

    async def hybrid_search(
        self,
        dense_vector: list[float],
        sparse_indices: list[int],
        sparse_values: list[float],
        user_roles: Iterable[str],
        limit: int = 20,
        prefetch_limit: int | None = None,
    ) -> list[qm.ScoredPoint]:
        """Dense + sparse prefetch, fused with RRF, all restricted by the caller's roles."""
        try:
            rbac = build_rbac_filter(user_roles)
        except NoAccessError:
            log.warning("hybrid_search denied: caller has no valid roles")
            return []

        pf_limit = prefetch_limit or limit * 2
        prefetch = [qm.Prefetch(query=dense_vector, using=DENSE_VECTOR, filter=rbac, limit=pf_limit)]
        if sparse_indices:  # an all-stopword query has no sparse terms; Qdrant rejects empty sparse vectors
            prefetch.append(qm.Prefetch(
                query=qm.SparseVector(indices=sparse_indices, values=sparse_values),
                using=SPARSE_VECTOR, filter=rbac, limit=pf_limit,
            ))
        result = await self.client.query_points(
            collection_name=self.collection,
            prefetch=prefetch,
            query=qm.FusionQuery(fusion=qm.Fusion.RRF),
            query_filter=rbac,  # belt and braces on the fused stage
            limit=limit,
            with_payload=True,
        )
        return result.points

    @staticmethod
    def _cond(key: str, value: str) -> qm.FieldCondition:
        return qm.FieldCondition(key=key, match=qm.MatchValue(value=value))

    async def upsert_points(self, points: list[qm.PointStruct], batch_size: int = 64) -> None:
        for i in range(0, len(points), batch_size):
            await self.client.upsert(
                collection_name=self.collection, points=points[i : i + batch_size], wait=True
            )

    async def set_allowed_roles(self, doc_id: str, roles: Iterable[str]) -> None:
        """Change who may read a document without re-embedding it."""
        await self.client.set_payload(
            collection_name=self.collection,
            payload={"allowed_roles": list(roles)},
            points=qm.Filter(must=[self._cond("doc_id", doc_id)]),
            wait=True,
        )

    async def delete_by_doc_id(self, doc_id: str) -> None:
        await self.client.delete(
            collection_name=self.collection,
            points_selector=qm.FilterSelector(filter=qm.Filter(must=[self._cond("doc_id", doc_id)])),
            wait=True,
        )

    async def delete_other_runs(self, doc_id: str, keep_run_id: str) -> None:
        """After a successful re-ingest: drop the previous version's points."""
        await self.client.delete(
            collection_name=self.collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(
                    must=[self._cond("doc_id", doc_id)],
                    must_not=[self._cond("run_id", keep_run_id)],
                )
            ),
            wait=True,
        )

    async def delete_run(self, doc_id: str, run_id: str) -> None:
        """Roll back one ingestion run (failure or superseded by a newer upload)."""
        await self.client.delete(
            collection_name=self.collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(must=[self._cond("doc_id", doc_id), self._cond("run_id", run_id)])
            ),
            wait=True,
        )

    async def count_by_doc_id(self, doc_id: str) -> int:
        res = await self.client.count(
            collection_name=self.collection,
            count_filter=qm.Filter(
                must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))]
            ),
            exact=True,
        )
        return res.count
