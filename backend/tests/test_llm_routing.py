import json

import httpx
import pytest

from app.core.config import settings
from app.services.gcp_auth import ServiceAccountTokens
from app.services.llm import (FallbackLLM, GeminiLLM, GroqLLM, LLMConfigError, LLMError, VertexLLM,
                              build_llms, describe_llms)


def _set(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setattr(settings, k, v)


def test_gemini_for_every_role_with_groq_as_fallback(monkeypatch):
    _set(monkeypatch, gemini_api_key="k", gemini_model="gem-big", gemini_fast_model="gem-small",
         groq_api_key="g", fast_provider="gemini", grader_provider="", generator_provider="gemini",
         gemini_thinking_level="", gemini_thinking_budget=-1)
    s = build_llms(None)
    for client, model in ((s.fast, "gem-small"), (s.grader, "gem-small"), (s.generator, "gem-big")):
        assert isinstance(client, FallbackLLM) and isinstance(client.primary, GeminiLLM)
        assert client.primary.model == model and isinstance(client.fallback, GroqLLM)


def test_thinking_setting_applies_to_quick_steps_only(monkeypatch):
    _set(monkeypatch, gemini_api_key="k", gemini_model="gem-big", gemini_fast_model="gem-small",
         groq_api_key="g", fast_provider="gemini", generator_provider="gemini",
         gemini_thinking_level="minimal")
    s = build_llms(None)
    assert s.fast.primary.thinking == {"thinkingLevel": "minimal"}
    assert s.generator.primary.thinking is None


def test_groq_is_the_default_and_the_fallback_when_gemini_is_not_configured(monkeypatch):
    _set(monkeypatch, gemini_api_key="", gemini_model="", groq_api_key="g",
         fast_provider="gemini", generator_provider="gemini")
    s = build_llms(None)
    assert isinstance(s.fast, GroqLLM) and isinstance(s.generator, GroqLLM)
    _set(monkeypatch, fast_provider="groq", generator_provider="groq")
    assert isinstance(build_llms(None).fast, GroqLLM)


async def test_gemini_request_shape(monkeypatch):
    _set(monkeypatch, gemini_output_headroom=500)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"], seen["url"] = json.loads(request.content), str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "thinking...", "thought": True}, {"text": '{"a": 1}'}]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        llm = GeminiLLM(http, "gem-small", "secret", thinking={"thinkingLevel": "minimal"})
        out = await llm.complete([{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
                                 max_tokens=100, json_mode=True)
    cfg = seen["body"]["generationConfig"]
    assert out == '{"a": 1}'                                   # thought parts are not returned
    assert cfg["maxOutputTokens"] == 600 and cfg["responseMimeType"] == "application/json"
    assert cfg["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"
    assert seen["key"] == "secret" and "gem-small:generateContent" in seen["url"]


async def test_rate_limit_is_retried_after_retry_after(monkeypatch):
    _set(monkeypatch, llm_retries=2)
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "slow down"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await GroqLLM(http, "m", "key").complete([{"role": "user", "content": "hi"}]) == "ok"
    assert len(calls) == 2


async def test_provider_error_text_reaches_the_error_message():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "unsupported thinkingLevel for this model"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(LLMError, match="unsupported thinkingLevel"):
            await GeminiLLM(http, "m", "key").complete([{"role": "user", "content": "hi"}])


def test_effective_routing_is_described_for_the_startup_log(monkeypatch):
    _set(monkeypatch, gemini_api_key="k", gemini_model="gem-big", gemini_fast_model="gem-small",
         groq_api_key="g", fast_provider="gemini", generator_provider="gemini", groq_fast_model="g-fast")
    text = describe_llms(build_llms(None))
    assert "fast=gemini:gem-small (fallback groq:g-fast)" in text
    assert "generator=gemini:gem-big" in text
    _set(monkeypatch, fast_provider="groq")
    assert "fast=groq:g-fast" in describe_llms(build_llms(None))


async def test_billing_problem_is_a_config_error_that_still_falls_back(caplog):
    def gemini_handler(request):
        return httpx.Response(402, json={"error": {"message": "Your prepayment credits are depleted"}})

    def groq_handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "from groq"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler)) as gem_http, \
            httpx.AsyncClient(transport=httpx.MockTransport(groq_handler)) as groq_http:
        with pytest.raises(LLMConfigError, match="credits are depleted"):
            await GeminiLLM(gem_http, "m", "key").complete([{"role": "user", "content": "hi"}])
        llm = FallbackLLM(GeminiLLM(gem_http, "m", "key"), GroqLLM(groq_http, "g", "key"), "grader")
        with caplog.at_level("WARNING"):
            assert await llm.complete([{"role": "user", "content": "hi"}]) == "from groq"
    errors = [r for r in caplog.records if r.levelname == "ERROR" and "grader" in r.getMessage()]
    assert errors, "a billing failure must be logged at ERROR level"


def _service_account(tmp_path, project="proj-1"):
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    info = {"client_email": f"sa@{project}.iam.gserviceaccount.com", "private_key": pem,
            "token_uri": "https://oauth2.googleapis.com/token", "project_id": project}
    path = tmp_path / "sa.json"
    path.write_text(json.dumps(info), encoding="utf-8")
    return path, info


def test_vertex_provider_uses_the_service_account_and_the_json_project(monkeypatch, tmp_path):
    path, _ = _service_account(tmp_path)
    _set(monkeypatch, vertex_credentials_file=str(path), vertex_project="", vertex_location="global",
         gemini_model="gem-big", gemini_fast_model="gem-small", groq_api_key="g", gemini_api_key="",
         fast_provider="vertex", grader_provider="", generator_provider="vertex")
    s = build_llms(None)
    assert isinstance(s.fast.primary, VertexLLM) and s.fast.primary.project == "proj-1"
    text = describe_llms(s)
    assert "fast=vertex:gem-small" in text and "generator=vertex:gem-big" in text


def test_missing_vertex_credentials_fall_back_to_groq(monkeypatch):
    _set(monkeypatch, vertex_credentials_file="/does/not/exist.json", gemini_model="gem-big",
         groq_api_key="g", fast_provider="vertex", generator_provider="vertex")
    s = build_llms(None)
    assert isinstance(s.fast, GroqLLM) and isinstance(s.generator, GroqLLM)


@pytest.mark.parametrize("location,host", [("global", "aiplatform.googleapis.com"),
                                           ("us-central1", "us-central1-aiplatform.googleapis.com")])
async def test_vertex_request_url_and_bearer_token(tmp_path, location, host):
    _, info = _service_account(tmp_path)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        seen["url"], seen["auth"] = request.url, request.headers.get("authorization")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        llm = VertexLLM(http, "gem-small", ServiceAccountTokens(http, info), "proj-1", location)
        assert await llm.complete([{"role": "user", "content": "hi"}]) == "OK"
    assert seen["url"].host == host
    assert seen["url"].path == (f"/v1/projects/proj-1/locations/{location}"
                                "/publishers/google/models/gem-small:generateContent")
    assert seen["auth"] == "Bearer tok"


async def test_vertex_authentication_failure_is_a_config_error(tmp_path):
    _, info = _service_account(tmp_path)

    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Invalid JWT Signature."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        llm = VertexLLM(http, "m", ServiceAccountTokens(http, info), "proj-1")
        with pytest.raises(LLMConfigError, match="Invalid JWT"):
            await llm.complete([{"role": "user", "content": "hi"}])