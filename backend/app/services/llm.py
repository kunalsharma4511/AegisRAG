"""Groq + Gemini clients over plain HTTPS (httpx), with retries and provider fallback.

Free tiers rate-limit aggressively, so 429/5xx are retried with backoff, and the generator falls
back from Gemini to Groq's 70B model if Gemini keeps failing. Request bodies are never logged
(they contain user questions and document text).
"""
import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import settings
from app.services.gcp_auth import ServiceAccountTokens, TokenError

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 502, 503, 504}
CONFIG_STATUS = {401, 402, 403}


class LLMError(Exception):
    pass


class LLMConfigError(LLMError):
    """Credentials, billing or permission problem (HTTP 401/402/403). Retrying cannot help and an
    operator has to act, so it is logged at ERROR level (callers may still fall back)."""


class LLMClient(Protocol):
    async def complete(self, messages: list[dict], *, temperature: float = 0.0,
                       max_tokens: int = 512, json_mode: bool = False) -> str: ...


def _provider_error(r: httpx.Response) -> str:
    """Provider error text (e.g. 'model has been decommissioned'). Error bodies contain no user content."""
    try:
        err = r.json().get("error")
        msg = err.get("message") if isinstance(err, dict) else err
        return f": {str(msg)[:200]}" if msg else ""
    except Exception:  # noqa: BLE001
        return ""


async def _post(http: httpx.AsyncClient, url: str, headers: dict, body: dict, attempts: int | None = None) -> dict:
    attempts = attempts or settings.llm_retries + 1
    last = "unknown error"
    for i in range(attempts):
        try:
            r = await http.post(url, headers=headers, json=body)
        except httpx.TransportError as exc:
            last = f"network error: {type(exc).__name__}"
        else:
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}{_provider_error(r)}"
            if r.status_code in CONFIG_STATUS:
                raise LLMConfigError(last)
            if r.status_code not in RETRY_STATUS:
                raise LLMError(last)
            if i < attempts - 1:
                try:
                    wait = float(r.headers.get("retry-after", ""))
                except ValueError:
                    wait = None
                await asyncio.sleep(min(wait, settings.llm_retry_cap_seconds) if wait is not None else 0.5 * (2 ** i))
                continue
        if i < attempts - 1:
            await asyncio.sleep(0.5 * (2 ** i))
    raise LLMError(last)


class GroqLLM:
    def __init__(self, http: httpx.AsyncClient, model: str, api_key: str, reasoning_effort: str = ""):
        self.http, self.model, self.api_key = http, model, api_key
        self.reasoning_effort = reasoning_effort

    async def _call(self, body: dict) -> str:
        data = await _post(self.http, GROQ_URL, {"Authorization": f"Bearer {self.api_key}"}, body)
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError):
            raise LLMError("unexpected Groq response shape")
        if not text.strip():
            raise LLMError("empty completion (reasoning budget exhausted? try a lower GROQ_REASONING_EFFORT)")
        return text

    async def complete(self, messages, *, temperature=0.0, max_tokens=512, json_mode=False) -> str:
        if not self.api_key:
            raise LLMError("GROQ_API_KEY is not set")
        body = {"model": self.model, "messages": messages, "temperature": temperature,
                "max_tokens": max_tokens}
        if self.reasoning_effort:
            # reasoning models spend part of the token budget "thinking"; leave headroom for the answer
            body["reasoning_effort"] = self.reasoning_effort
            body["max_tokens"] = max_tokens + 1024
        if json_mode:
            body["response_format"] = {"type": "json_object"}
            try:
                return await self._call(body)
            except LLMError as exc:
                if "HTTP 400" not in str(exc):
                    raise
                log.warning("json_object mode rejected by %s (%s); retrying without it", self.model, exc)
                body.pop("response_format")
        return await self._call(body)


class GeminiLLM:
    """Gemini through the public API with an API key."""

    def __init__(self, http: httpx.AsyncClient, model: str, api_key: str, thinking: dict | None = None):
        self.http, self.model, self.api_key, self.thinking = http, model, api_key, thinking

    def _check(self) -> None:
        if not (self.api_key and self.model):
            raise LLMError("GEMINI_API_KEY / GEMINI_MODEL is not set")

    async def _request(self, body: dict) -> dict:
        return await _post(self.http, GEMINI_URL.format(model=self.model),
                           {"x-goog-api-key": self.api_key}, body)

    async def complete(self, messages, *, temperature=0.0, max_tokens=512, json_mode=False) -> str:
        self._check()
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages if m["role"] != "system"
        ]
        # Models that think count their reasoning tokens against maxOutputTokens: leave headroom so a
        # short answer is not cut off before it starts.
        cfg: dict = {"temperature": temperature,
                     "maxOutputTokens": max_tokens + settings.gemini_output_headroom}
        if self.thinking:
            cfg["thinkingConfig"] = self.thinking
        if json_mode:
            cfg["responseMimeType"] = "application/json"
        body: dict = {"contents": contents, "generationConfig": cfg}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        data = await self._request(body)
        candidates = data.get("candidates") or []
        if not candidates:
            raise LLMError("Gemini returned no candidates (possibly blocked)")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise LLMError("Gemini returned empty text (finishReason: %s)" % candidates[0].get("finishReason"))
        return text


class VertexLLM(GeminiLLM):
    """Gemini through Vertex AI with a service account (billed to the Google Cloud project, so Cloud
    credits apply). Same request/response format as the Gemini API; different URL and authentication."""

    def __init__(self, http: httpx.AsyncClient, model: str, tokens: ServiceAccountTokens, project: str,
                 location: str = "global", thinking: dict | None = None):
        super().__init__(http, model, api_key="", thinking=thinking)
        self.tokens, self.project, self.location = tokens, project, location

    def _check(self) -> None:
        if not (self.model and self.project):
            raise LLMError("Vertex AI needs GEMINI_MODEL and a project (VERTEX_PROJECT or the JSON's project_id)")

    def url(self) -> str:
        host = "aiplatform.googleapis.com" if self.location == "global" else f"{self.location}-aiplatform.googleapis.com"
        return (f"https://{host}/v1/projects/{self.project}/locations/{self.location}"
                f"/publishers/google/models/{self.model}:generateContent")

    async def _request(self, body: dict) -> dict:
        try:
            token = await self.tokens.get()
        except TokenError as exc:
            raise LLMConfigError(str(exc)) from exc
        return await _post(self.http, self.url(), {"authorization": f"Bearer {token}"}, body)


class FallbackLLM:
    def __init__(self, primary: LLMClient, fallback: LLMClient, name: str = ""):
        self.primary, self.fallback, self.name = primary, fallback, name

    async def complete(self, messages, **kw) -> str:
        try:
            return await self.primary.complete(messages, **kw)
        except LLMError as exc:
            log.log(logging.ERROR if isinstance(exc, LLMConfigError) else logging.WARNING,
                    "%s: %s failed (%s); falling back to %s",
                    self.name or "llm", _label(self.primary), exc, _label(self.fallback))
            return await self.fallback.complete(messages, **kw)


@dataclass
class LLMSuite:
    fast: LLMClient        # routing and query rewriting
    generator: LLMClient   # final grounded answer
    grader: LLMClient | None = None   # relevance grading; defaults to `fast`

    def __post_init__(self) -> None:
        if self.grader is None:
            self.grader = self.fast


def _label(client) -> str:
    if isinstance(client, FallbackLLM):
        return f"{_label(client.primary)} (fallback {_label(client.fallback)})"
    if isinstance(client, VertexLLM):
        return f"vertex:{client.model}"
    if isinstance(client, GeminiLLM):
        return f"gemini:{client.model}"
    if isinstance(client, GroqLLM):
        return f"groq:{client.model}"
    return type(client).__name__


def describe_llms(suite: LLMSuite) -> str:
    return f"fast={_label(suite.fast)} | grader={_label(suite.grader)} | generator={_label(suite.generator)}"


def build_llms(http: httpx.AsyncClient) -> LLMSuite:
    """Pick a provider PER ROLE (fast steps, grading, final answer). A Gemini primary falls back to
    the matching Groq model when Groq is configured, so one provider's rate limit does not take
    the whole pipeline down."""
    effort = settings.groq_reasoning_effort
    groq_fast = GroqLLM(http, settings.groq_fast_model, settings.groq_api_key, effort)
    groq_synth = GroqLLM(http, settings.groq_synth_model, settings.groq_api_key, effort)
    groq_grader: LLMClient = groq_fast
    if settings.groq_grader_model and settings.groq_grader_model != settings.groq_fast_model:
        groq_grader = GroqLLM(http, settings.groq_grader_model, settings.groq_api_key, effort)
    if not settings.groq_api_key:
        log.warning("GROQ_API_KEY is not set: Groq is unavailable (fine if every role uses Gemini)")

    gemini_ready = bool(settings.gemini_api_key and settings.gemini_model)
    thinking = None
    if settings.gemini_thinking_level:
        thinking = {"thinkingLevel": settings.gemini_thinking_level}
    elif settings.gemini_thinking_budget >= 0:
        thinking = {"thinkingBudget": settings.gemini_thinking_budget}
    fast_model = settings.gemini_fast_model or settings.gemini_model

    providers = {settings.fast_provider, settings.grader_provider or settings.fast_provider,
                 settings.generator_provider}
    tokens, vertex_project = None, ""
    if "vertex" in providers:
        try:
            tokens = ServiceAccountTokens.from_file(http, settings.vertex_credentials_file)
            vertex_project = settings.vertex_project or tokens.project_id or ""
        except (OSError, ValueError, KeyError) as exc:
            log.error("Vertex AI credentials unusable (VERTEX_CREDENTIALS_FILE=%r): %s",
                      settings.vertex_credentials_file, exc)

    def pick(role: str, provider: str, gemini_model: str, groq_client: LLMClient, think: dict | None) -> LLMClient:
        if provider == "vertex" and tokens is not None and vertex_project and gemini_model:
            primary: LLMClient = VertexLLM(http, gemini_model, tokens, vertex_project, settings.vertex_location, think)
        elif provider == "gemini" and gemini_ready:
            primary = GeminiLLM(http, gemini_model, settings.gemini_api_key, think)
        else:
            if provider in ("gemini", "vertex"):
                log.warning("%s provider is %s but it is not configured (key/credentials/model); using Groq",
                            role, provider)
            return groq_client
        return FallbackLLM(primary, groq_client, role) if settings.groq_api_key else primary

    fast = pick("fast", settings.fast_provider, fast_model, groq_fast, thinking)
    grader = pick("grader", settings.grader_provider or settings.fast_provider, fast_model, groq_grader, thinking)
    generator = pick("generator", settings.generator_provider, settings.gemini_model, groq_synth, None)
    suite = LLMSuite(fast=fast, generator=generator, grader=grader)
    log.info("LLM routing: %s", describe_llms(suite))      # misconfiguration must be visible at startup
    return suite