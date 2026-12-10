"""Local embeddings: bge-small (dense, via sentence-transformers) + BM25 (sparse, via FastEmbed).

Blocking CPU code: call from threads (`asyncio.to_thread`). Models load lazily, once per process.
Documents and queries MUST use the same models; bge needs its instruction prefix on queries only.
"""
import threading
from functools import lru_cache

from app.core.config import settings

BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder:
    def __init__(self) -> None:
        self._dense = None
        self._sparse = None
        self._lock = threading.Lock()

    def warm(self) -> None:
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self._dense is None:
                from fastembed import SparseTextEmbedding
                from sentence_transformers import SentenceTransformer

                self._dense = SentenceTransformer(settings.dense_model)
                self._sparse = SparseTextEmbedding(model_name=settings.sparse_model)

    # -- tokens (used by the chunker so chunks respect the model's 512-token limit) --------------
    def count_tokens(self, text: str) -> int:
        self._load()
        return len(self._dense.tokenizer.encode(text, add_special_tokens=False))

    # -- dense ----------------------------------------------------------------------------------
    def dense_docs(self, texts: list[str]) -> list[list[float]]:
        self._load()
        vecs = self._dense.encode(
            texts, batch_size=settings.embed_batch_size,
            normalize_embeddings=True, show_progress_bar=False,
        )
        return vecs.tolist()

    def dense_query(self, text: str) -> list[float]:
        self._load()
        return self._dense.encode(BGE_QUERY_PREFIX + text, normalize_embeddings=True).tolist()

    # -- sparse ---------------------------------------------------------------------------------
    def sparse_docs(self, texts: list[str]) -> list[tuple[list[int], list[float]]]:
        self._load()
        return [(e.indices.tolist(), e.values.tolist()) for e in self._sparse.embed(texts)]

    def sparse_query(self, text: str) -> tuple[list[int], list[float]]:
        self._load()
        e = next(iter(self._sparse.query_embed(text)))
        return e.indices.tolist(), e.values.tolist()


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    return Embedder()
