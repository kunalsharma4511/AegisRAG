from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # inputs (roles are injected by the API from the verified user, never by an LLM)
    query: str
    history: list[dict]
    user_roles: list[str]
    # guardrails
    blocked: bool
    block_reason: str | None
    masked_query: str
    pii_in_query: list[str]
    pii_in_output: list[str]
    # cache
    cache_embedding: list[float] | None
    cache_hit: bool
    # routing / retrieval
    intent: str
    standalone_query: str
    sub_queries: list[str]
    attempt: int
    chunks: list[dict[str, Any]]
    relevant: list[dict[str, Any]]
    sufficient: bool
    # result
    answer: str
    citations: list[dict[str, Any]]
    degraded: list[str]   # LLM steps that failed and were skipped (router, transform, grader, retry)
    outcome: str          # blocked | cache_hit | out_of_scope | clarify | declined | answered | error
    timings: dict[str, int]
