"""Google service-account authentication without the google-auth package (async, uses our httpx client).

Flow: sign a short-lived JWT with the service account's private key (RS256), exchange it at Google's
token endpoint for an OAuth access token (valid ~1 hour), cache it, refresh a minute before expiry.
The private key stays in memory; it is never logged.
"""
import asyncio
import json
import time

import jwt  # PyJWT[crypto]

SCOPE = "https://www.googleapis.com/auth/cloud-platform"
GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"


class TokenError(Exception):
    pass


class ServiceAccountTokens:
    def __init__(self, http, info: dict):
        for key in ("client_email", "private_key", "token_uri"):
            if not info.get(key):
                raise ValueError(f"service-account JSON is missing '{key}'")
        self.http = http
        self.info = info
        self._token: str | None = None
        self._expires = 0.0
        self._lock = asyncio.Lock()

    @classmethod
    def from_file(cls, http, path: str) -> "ServiceAccountTokens":
        with open(path, encoding="utf-8") as f:
            return cls(http, json.load(f))

    @property
    def project_id(self) -> str | None:
        return self.info.get("project_id")

    def assertion(self, now: int) -> str:
        claims = {"iss": self.info["client_email"], "scope": SCOPE, "aud": self.info["token_uri"],
                  "iat": now, "exp": now + 3600}
        return jwt.encode(claims, self.info["private_key"], algorithm="RS256")

    async def get(self) -> str:
        async with self._lock:
            now = time.time()
            if self._token and now < self._expires - 60:
                return self._token
            r = await self.http.post(self.info["token_uri"],
                                     data={"grant_type": GRANT, "assertion": self.assertion(int(now))})
            if r.status_code != 200:
                try:
                    detail = r.json().get("error_description") or r.json().get("error") or ""
                except Exception:  # noqa: BLE001
                    detail = ""
                raise TokenError(f"token request failed: HTTP {r.status_code} {str(detail)[:200]}".strip())
            data = r.json()
            self._token = data["access_token"]
            self._expires = now + int(data.get("expires_in", 3600))
            return self._token
