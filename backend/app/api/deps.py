import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.roles import RoleName
from app.core.security import decode_access_token
from app.db.models import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    email: str
    full_name: str
    roles: frozenset[str]

    @property
    def is_admin(self) -> bool:
        return RoleName.ADMIN.value in self.roles


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """Roles are re-read from the database on every request, never trusted from the token,
    so a role change or deactivation takes effect immediately."""
    if creds is None:
        raise _unauthorized()
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _unauthorized("Invalid or expired token")

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Invalid or expired token")

    current = CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        roles=frozenset(r.name for r in user.roles),
    )
    # FastAPI keeps this session open until the whole response is sent. For a streaming chat that is
    # ~30 s, so every in-flight chat would pin one pooled connection and a handful of users would
    # exhaust the pool. Release the connection now; the session object stays reusable for routes
    # that still need it.
    await db.close()
    return current


def require_roles(*allowed: RoleName | str):
    """Dependency factory. Admin always passes; otherwise the user needs at least one of `allowed`."""
    allowed_set = frozenset(str(a.value if isinstance(a, RoleName) else a) for a in allowed)

    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.is_admin or (user.roles & allowed_set):
            return user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")

    return checker
