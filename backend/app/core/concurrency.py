"""Bounded thread pool for blocking model inference (guard, embeddings, rerank, Presidio).

Without a bound, 5+ simultaneous chats would each spawn CPU-heavy work and starve each other
(and the event loop). Requests queue here instead.
"""
import asyncio
import functools
from concurrent.futures import ThreadPoolExecutor

from app.core.config import settings

_executor = ThreadPoolExecutor(max_workers=settings.inference_workers, thread_name_prefix="infer")


async def run_blocking(fn, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, functools.partial(fn, *args, **kwargs))
