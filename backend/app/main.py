import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.agent.deps import build_deps
from app.agent.graph import build_graph
from app.api.routes import auth, chat, documents, health
from app.core import observability
from app.core.concurrency import run_blocking
from app.core.config import settings
from app.db.session import engine
from app.guardrails.llm_guard_scanner import InputGuard
from app.guardrails.presidio_service import get_presidio
from app.services.embeddings import get_embedder
from app.services.llm import build_llms
from app.services.qdrant_store import QdrantStore
from app.services.reconcile import find_orphans, reconcile_registry
from app.services.reranker import Reranker

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


async def _retention_loop(history, days: int) -> None:
    """Delete chat sessions idle for `days` (daily). Idempotent, so every API replica may run it."""
    while True:
        try:
            n = await history.purge_older_than(days)
            if n:
                log.info("chat retention: deleted %d session(s) idle for more than %d days", n, days)
        except Exception:  # noqa: BLE001
            log.warning("chat retention run failed", exc_info=True)
        await asyncio.sleep(24 * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = QdrantStore()
    await store.ensure_collection()                       # fail fast if Qdrant is unreachable
    app.state.qdrant = store
    app.state.arq = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    http = httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=10.0))

    # Load every model once, up front, so the first chat is not the slow one.
    embedder, presidio, guard, reranker = get_embedder(), get_presidio(), InputGuard(), Reranker()
    for warm in (embedder.warm, presidio.warm, guard.warm, reranker.warm):
        await run_blocking(warm)

    app.state.deps = build_deps(redis=app.state.redis, store=store, embedder=embedder, presidio=presidio,
                                guard=guard, reranker=reranker, llms=build_llms(http))
    app.state.graph = build_graph(app.state.deps)
    observability.init_observability()

    try:
        await reconcile_registry(store)
        orphans, _ = await find_orphans(store)
        if orphans:
            log.warning("%d orphan document id(s) with %d point(s) in Qdrant are NOT in the registry and "
                        "are still searchable. Inspect: python -m scripts.purge_orphans",
                        len(orphans), sum(orphans.values()))
    except Exception:  # noqa: BLE001
        log.warning("registry reconcile failed", exc_info=True)

    retention = (asyncio.create_task(_retention_loop(app.state.deps.history, settings.chat_retention_days))
                 if settings.chat_retention_days > 0 else None)

    yield

    if retention:
        retention.cancel()
    observability.flush()
    await http.aclose()
    await app.state.redis.aclose()
    await app.state.arq.aclose()
    await store.client.close()
    await engine.dispose()


app = FastAPI(title="Enterprise Agentic RAG", version="0.5.0", lifespan=lifespan)


@app.exception_handler(PoolTimeoutError)
async def database_busy(request, exc):
    log.error("database connection pool exhausted: %s", exc)
    return JSONResponse({"detail": "The server is busy, please retry in a moment."},
                        status_code=503, headers={"Retry-After": "5"})

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(chat.router)
