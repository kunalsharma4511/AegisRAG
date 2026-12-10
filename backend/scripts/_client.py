"""Minimal async client for the chat API, shared by the load test and the evaluation harness."""
import json
import time

import httpx

DEMO_ACCOUNTS = {
    "admin": "admin@example.com",
    "hr": "hr@example.com",
    "engineering": "eng@example.com",
    "employee": "employee@example.com",
}


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0))


async def login(client: httpx.AsyncClient, base: str, email: str, password: str | None = None) -> str:
    """password=None uses the passwordless demo login (works only when the API runs with APP_ENV=development)."""
    if password is None:
        r = await client.post(f"{base}/auth/demo-login", json={"email": email})
    else:
        r = await client.post(f"{base}/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


async def chat_stream(client: httpx.AsyncClient, base: str, token: str, message: str,
                      session_id: str | None = None) -> dict:
    """Ask one question through the streaming endpoint and time it."""
    t0 = time.perf_counter()
    out = {"status": None, "outcome": None, "answer": "", "citations": [], "error": None, "degraded": [], "steps": {},
           "retry_after": None, "t_first_step": None, "t_first_token": None, "t_total": None}
    body = {"message": message}
    if session_id:
        body["session_id"] = session_id
    try:
        async with client.stream("POST", f"{base}/chat/stream", json=body,
                                 headers={"authorization": f"Bearer {token}"}) as r:
            out["status"] = r.status_code
            if r.status_code != 200:
                await r.aread()
                out["error"] = f"HTTP {r.status_code}"
                out["retry_after"] = r.headers.get("retry-after")
                out["t_total"] = time.perf_counter() - t0
                return out
            event = None
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:].strip())
                    now = time.perf_counter() - t0
                    if event == "step" and out["t_first_step"] is None:
                        out["t_first_step"] = now
                    if event == "step" and data.get("status") == "done" and data.get("ms") is not None:
                        out["steps"][data["step"]] = out["steps"].get(data["step"], 0) + data["ms"] / 1000
                    elif event == "token":
                        if out["t_first_token"] is None:
                            out["t_first_token"] = now
                        out["answer"] += data["text"]
                    elif event == "citations":
                        out["citations"] = data["citations"]
                    elif event == "done":
                        out["outcome"] = data["outcome"]
                        out["degraded"] = data.get("degraded", [])
                    elif event == "error":
                        out["error"], out["outcome"] = data["message"], "error"
    except httpx.HTTPError as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        out["outcome"] = "error"
    out["t_total"] = time.perf_counter() - t0
    return out
