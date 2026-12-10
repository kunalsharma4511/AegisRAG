"""Local cross-encoder reranking with FlashRank (no API cost). Blocking: call via run_blocking."""
import threading

from app.core.config import settings


def rerank_text(chunk: dict) -> str:
    prefix = " > ".join(chunk.get("heading_path") or [])
    return f"{prefix}\n{chunk['text']}" if prefix else chunk["text"]


class Reranker:
    def __init__(self) -> None:
        self._ranker = None
        self._lock = threading.Lock()

    def warm(self) -> None:
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self._ranker is None:
                from flashrank import Ranker
                self._ranker = Ranker(model_name=settings.rerank_model, cache_dir=settings.rerank_cache_dir)

    def rerank(self, query: str, chunks: list[dict], top_n: int) -> list[dict]:
        if not chunks:
            return []
        self._load()
        from flashrank import RerankRequest
        passages = [{"id": i, "text": rerank_text(c)} for i, c in enumerate(chunks)]
        results = self._ranker.rerank(RerankRequest(query=query, passages=passages))
        out = []
        for r in results[:top_n]:
            c = dict(chunks[int(r["id"])])
            c["rerank_score"] = float(r["score"])
            out.append(c)
        return out
