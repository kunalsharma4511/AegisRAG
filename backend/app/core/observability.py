"""Optional Langfuse tracing. Everything here is best-effort: tracing must never break a request.

Node-level spans (latency, inputs/outputs) come from the LangGraph callback handler. Guardrail
blocks are additionally written to the Postgres audit_log, independent of Langfuse.
"""
import logging
import os

from app.core.config import settings

log = logging.getLogger(__name__)
_enabled = False


def init_observability() -> bool:
    global _enabled
    if settings.observability_backend != "langfuse":
        return False
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        log.warning("OBSERVABILITY_BACKEND=langfuse but keys are missing; tracing disabled")
        return False
    # the Langfuse SDK reads its configuration from the environment
    os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.langfuse_public_key)
    os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.langfuse_secret_key)
    os.environ.setdefault("LANGFUSE_HOST", settings.langfuse_host)
    _enabled = True
    return True


def get_callbacks() -> list:
    if not _enabled:
        return []
    try:
        try:
            from langfuse.langchain import CallbackHandler      # langfuse >= 3
        except ImportError:
            from langfuse.callback import CallbackHandler       # langfuse 2.x
        return [CallbackHandler()]
    except Exception:  # noqa: BLE001
        log.warning("Langfuse callback unavailable; continuing without tracing")
        return []


def flush() -> None:
    if not _enabled:
        return
    try:
        from langfuse import get_client
        get_client().flush()
    except Exception:  # noqa: BLE001
        pass
