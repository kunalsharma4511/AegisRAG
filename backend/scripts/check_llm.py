"""Probe every LLM the app is configured to use, one by one (primaries AND fallbacks), without
the silent fallback that hides failures in normal operation. Prints no secrets.

    python -m scripts.check_llm
    docker compose exec api python -m scripts.check_llm
Exit code 1 if any PRIMARY model fails.
"""
import asyncio
import sys
import time

import httpx

from app.services.llm import FallbackLLM, LLMError, _label, build_llms, describe_llms


async def probe(label: str, client) -> bool:
    t0 = time.perf_counter()
    try:
        out = await client.complete([{"role": "user", "content": "Reply with the single word OK."}],
                                    max_tokens=20)
        print(f"  OK    {label}  ({time.perf_counter() - t0:.1f}s)  -> {out.strip()[:30]!r}")
        return True
    except LLMError as exc:
        print(f"  FAIL  {label}: {exc}")
        return False


async def main() -> int:
    failed = False
    async with httpx.AsyncClient(timeout=60) as http:
        suite = build_llms(http)
        print("routing:", describe_llms(suite), "\n")
        for role, client in (("fast", suite.fast), ("grader", suite.grader), ("generator", suite.generator)):
            print(role)
            if isinstance(client, FallbackLLM):
                failed |= not await probe(_label(client.primary), client.primary)
                await probe(_label(client.fallback) + "  (fallback)", client.fallback)
            else:
                failed |= not await probe(_label(client), client)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
