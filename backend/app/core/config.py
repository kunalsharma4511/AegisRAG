from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE = Path(__file__).resolve().parents[2] / ".env"   # backend/.env, whatever the working directory


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    cors_origins: str = "http://localhost:3000"

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    database_url: str
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_timeout: int = 30           # seconds to wait for a free connection before giving up (-> 503)

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "enterprise_docs"
    dense_dim: int = 384

    demo_password: str = ""

    # --- ingestion (Phase 3) ---
    redis_url: str = "redis://localhost:6379/0"
    upload_dir: str = "./data/uploads"
    max_upload_mb: int = 25
    ingest_concurrency: int = 2
    docling_ocr: bool = False
    chunk_target_tokens: int = 400
    chunk_overlap_tokens: int = 50
    dense_model: str = "BAAI/bge-small-en-v1.5"
    sparse_model: str = "Qdrant/bm25"
    embed_batch_size: int = 32
    spacy_model: str = "en_core_web_sm"
    pii_entities: str = "PERSON,EMAIL_ADDRESS,PHONE_NUMBER,CREDIT_CARD,US_SSN,IBAN_CODE"   # TAGGED at ingestion
    pii_mask_entities: str = "EMAIL_ADDRESS,PHONE_NUMBER,CREDIT_CARD,US_SSN,IBAN_CODE"      # MASKED in queries/context/answers
    pii_score_threshold: float = 0.5

    # --- production hardening (Phase 5) ---
    trust_proxy: bool = False              # true ONLY when the API is reachable solely through your own proxy
    chat_retention_days: int = 90          # delete chat sessions idle this long; 0 = keep forever
    login_attempts_per_minute: int = 10    # per email, and per IP when a trusted client IP is known

    # --- agent / LLMs (Phase 4) ---
    groq_api_key: str = ""
    groq_fast_model: str = "openai/gpt-oss-20b"
    groq_synth_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: str = "low"     # for reasoning models (gpt-oss: low|medium|high); empty = omit
    gemini_api_key: str = ""
    gemini_model: str = ""                 # set from AI Studio; empty = use Groq for generation
    generator_provider: str = "gemini"     # gemini | groq (gemini falls back to groq if unset/failing)

    vertex_credentials_file: str = ""      # path to the service-account JSON (keep it OUTSIDE the code tree)
    vertex_project: str = ""               # empty = project_id from the JSON
    vertex_location: str = "global"        # "global" or a region such as us-central1
    fast_provider: str = "groq"            # who answers router / rewrite / retry calls: groq | gemini
    grader_provider: str = ""              # relevance grading; empty = same as fast_provider
    gemini_fast_model: str = ""            # model for the quick steps; empty = GEMINI_MODEL
    gemini_thinking_level: str = ""        # Gemini 3: minimal | low | medium | high (quick steps only)
    gemini_thinking_budget: int = -1       # Gemini 2.5: tokens, 0 = off, -1 = leave to the model
    gemini_output_headroom: int = 1024     # thinking tokens count against maxOutputTokens: leave room
    groq_grader_model: str = ""            # optional separate model for grading: free-tier limits are PER MODEL
    llm_retries: int = 3                   # extra attempts after a 429/5xx from a provider
    llm_retry_cap_seconds: int = 10        # longest Retry-After we are willing to wait
    grader_skip_score: float = 0.0         # >0: skip the LLM grader when the top rerank score reaches this
    grader_chars: int = 700                # characters of each chunk shown to the grader

    retrieve_top_k: int = 20
    rerank_top_n: int = 5
    rerank_model: str = "ms-marco-MiniLM-L-12-v2"
    rerank_cache_dir: str = "./data/flashrank"

    prompt_injection_threshold: float = 0.9
    banned_topics: str = ""                # comma list for LLM Guard BanTopics; empty = disabled
    scope_description: str = (
        "company policies, HR, benefits and leave, engineering practices and runbooks, "
        "IT support, offices, and general workplace questions"
    )
    max_query_chars: int = 2000

    rate_limit_per_minute: int = 20
    semantic_cache_enabled: bool = True
    semantic_cache_threshold: float = 0.92
    semantic_cache_ttl_seconds: int = 3600
    semantic_cache_max_entries: int = 200
    history_messages: int = 6
    session_ttl_seconds: int = 7200

    mask_context_for_llm: bool = True      # redact PII in chunks BEFORE they go to Groq/Gemini
    mask_citation_snippets: bool = True    # redact PII in snippets shown in the citation drawer
    inference_workers: int = 2             # bounded threads for guard/embed/rerank/presidio

    observability_backend: str = "none"    # langfuse | none
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    @field_validator("jwt_secret")
    @classmethod
    def _secret_long_enough(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        return v

    @field_validator("database_url")
    @classmethod
    def _asyncpg_scheme(cls, v: str) -> str:
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v[len(prefix):]
        return v

    @property
    def is_dev(self) -> bool:
        return self.app_env == "development"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def pii_entity_list(self) -> list[str]:
        return [e.strip() for e in self.pii_entities.split(",") if e.strip()]

    @property
    def banned_topic_list(self) -> list[str]:
        return [t.strip() for t in self.banned_topics.split(",") if t.strip()]

    @property
    def pii_mask_entity_list(self) -> list[str]:
        return [e.strip() for e in self.pii_mask_entities.split(",") if e.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


settings = Settings()