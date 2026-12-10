"""arq worker.   Run:  arq app.ingestion.worker.WorkerSettings

Separate process/container from the API: it holds the heavy models (Docling, bge, FastEmbed, spaCy).
"""
import logging

from arq.connections import RedisSettings

from app.core.config import settings
from app.db.session import engine
from app.guardrails.presidio_service import get_presidio
from app.ingestion.parsers.docling_parser import get_converter
from app.ingestion.pipeline import IngestServices, ingest_document
from app.services.embeddings import get_embedder
from app.services.qdrant_store import QdrantStore

log = logging.getLogger(__name__)


async def startup(ctx: dict) -> None:
    logging.basicConfig(level=logging.INFO)
    embedder, scanner, store = get_embedder(), get_presidio(), QdrantStore()
    embedder.warm()
    scanner.warm()
    get_converter()
    await store.ensure_collection()
    ctx["services"] = IngestServices(store=store, embedder=embedder, scanner=scanner)
    log.info("ingestion worker ready")


async def shutdown(ctx: dict) -> None:
    await ctx["services"].store.client.close()
    await engine.dispose()


class WorkerSettings:
    functions = [ingest_document]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = settings.ingest_concurrency
    job_timeout = 1800
    max_tries = 30       # only used when a job waits for the per-document lock (Retry); failures are
                         # recorded on the document by the job itself and are not retried
    keep_result = 0
