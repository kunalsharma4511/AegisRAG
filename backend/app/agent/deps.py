from dataclasses import dataclass
from typing import Any

from app.core.config import settings
from app.guardrails.llm_guard_scanner import InputGuard
from app.guardrails.presidio_service import PresidioService
from app.services.cache import RateLimiter, SemanticCache
from app.services.chat_history import ChatHistory
from app.services.embeddings import Embedder
from app.services.llm import LLMSuite
from app.services.qdrant_store import QdrantStore
from app.services.reranker import Reranker


@dataclass
class Deps:
    settings: Any
    store: QdrantStore
    embedder: Embedder
    presidio: PresidioService
    guard: InputGuard
    reranker: Reranker
    llms: LLMSuite
    cache: SemanticCache | None = None      # None disables the semantic cache
    history: ChatHistory | None = None
    limiter: RateLimiter | None = None            # chat requests per user
    login_limiter: RateLimiter | None = None      # login attempts per email / IP


def build_deps(*, redis, store, embedder, presidio, guard, reranker, llms) -> Deps:
    cache = None
    if settings.semantic_cache_enabled:
        cache = SemanticCache(redis, settings.semantic_cache_threshold,
                              settings.semantic_cache_ttl_seconds, settings.semantic_cache_max_entries)
    return Deps(
        settings=settings, store=store, embedder=embedder, presidio=presidio, guard=guard,
        reranker=reranker, llms=llms, cache=cache,
        history=ChatHistory(settings.history_messages),
        limiter=RateLimiter(redis, settings.rate_limit_per_minute),
        login_limiter=RateLimiter(redis, settings.login_attempts_per_minute),
    )
