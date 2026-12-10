import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent.runner import run_chat
from app.api.deps import CurrentUser, get_current_user
from app.core.config import settings
from app.services.chat_history import SessionAccessError

router = APIRouter(prefix="/chat", tags=["chat"])

SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=settings.max_query_chars)
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)


class SessionOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


async def rate_limited_user(request: Request, user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    limiter = request.app.state.deps.limiter
    if limiter is not None:
        try:
            allowed, retry_after = await limiter.check(str(user.id))
        except Exception:  # noqa: BLE001  Redis trouble must not lock everyone out
            return user
        if not allowed:
            raise HTTPException(429, "Too many requests, please slow down",
                                headers={"Retry-After": str(retry_after)})
    return user


async def _prepare(request: Request, user: CurrentUser, body: ChatRequest) -> str:
    """Resolve the session id and make sure it is not someone else's (answer 404, never 403)."""
    session_id = body.session_id or uuid.uuid4().hex
    try:
        await request.app.state.deps.history.assert_access(str(user.id), session_id)
    except SessionAccessError:
        raise HTTPException(404, "Session not found")
    return session_id


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _events(request: Request, user: CurrentUser, body: ChatRequest, session_id: str):
    return run_chat(request.app.state.deps, request.app.state.graph, user_id=str(user.id),
                    roles=sorted(user.roles), message=body.message.strip(), session_id=session_id)


@router.post("/stream")
async def chat_stream(body: ChatRequest, request: Request, user: CurrentUser = Depends(rate_limited_user)):
    """Server-Sent Events over POST (read with fetch + ReadableStream; EventSource cannot POST)."""
    session_id = await _prepare(request, user, body)

    async def gen():
        yield _sse("meta", {"session_id": session_id})
        async for ev in _events(request, user, body, session_id):
            if await request.is_disconnected():
                break
            yield _sse(ev["type"], ev)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("")
async def chat(body: ChatRequest, request: Request, user: CurrentUser = Depends(rate_limited_user)):
    """Non-streaming variant (same pipeline): handy for curl/PowerShell testing."""
    session_id = await _prepare(request, user, body)
    steps, tokens, citations, done = [], [], [], {}
    async for ev in _events(request, user, body, session_id):
        t = ev["type"]
        if t == "step" and ev["status"] == "done":
            steps.append({"step": ev["step"], "label": ev["label"], "ms": ev.get("ms")})
        elif t == "token":
            tokens.append(ev["text"])
        elif t == "citations":
            citations = ev["citations"]
        elif t == "error":
            raise HTTPException(500, ev["message"])
        elif t == "done":
            done = ev
    return {"session_id": session_id, "answer": "".join(tokens), "citations": citations,
            "outcome": done.get("outcome"), "ms": done.get("ms"), "steps": steps}


# ---- history ----------------------------------------------------------------------------------

@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(request: Request, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
                        user: CurrentUser = Depends(get_current_user)):
    return await request.app.state.deps.history.list_sessions(str(user.id), limit, offset)


@router.get("/sessions/{session_id}")
async def get_session(request: Request, session_id: str = Path(pattern=SESSION_ID_PATTERN),
                      user: CurrentUser = Depends(get_current_user)):
    """Messages are re-checked against the user's CURRENT access: answers that cite a document the
    user can no longer read come back hidden (`redacted: true`)."""
    data = await request.app.state.deps.history.get_messages(str(user.id), session_id, sorted(user.roles))
    if data is None:
        raise HTTPException(404, "Session not found")
    return data


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(request: Request, session_id: str = Path(pattern=SESSION_ID_PATTERN),
                         user: CurrentUser = Depends(get_current_user)):
    if not await request.app.state.deps.history.delete_session(str(user.id), session_id):
        raise HTTPException(404, "Session not found")


@router.delete("/sessions", status_code=204)
async def delete_all_sessions(request: Request, user: CurrentUser = Depends(get_current_user)):
    await request.app.state.deps.history.delete_all(str(user.id))
