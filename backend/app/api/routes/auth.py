import hashlib
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_current_user, require_roles
from app.core.config import settings
from app.core.demo import DEMO_EMAILS, DEMO_USERS
from app.core.net import client_ip
from app.core.roles import RoleName
from app.core.security import DUMMY_HASH, create_access_token, hash_password, verify_password
from app.db.models import AuditLog, Role, User
from app.db.session import get_db

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str
    password: str


class DemoLoginRequest(BaseModel):
    email: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class CreateUserRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=72)
    roles: list[RoleName] = Field(default=[RoleName.EMPLOYEE], min_length=1)


class SetRolesRequest(BaseModel):
    roles: list[RoleName] = Field(min_length=1)


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, full_name=user.full_name,
        roles=sorted(r.name for r in user.roles),
    )


def _token_for(user: User) -> TokenResponse:
    token, expires_in = create_access_token(str(user.id))
    return TokenResponse(access_token=token, expires_in=expires_in, user=_user_out(user))


def _client_ip(request: Request) -> str | None:
    return client_ip(request, settings.trust_proxy)


async def _throttle_login(request: Request, email: str) -> None:
    """Per-email always; per-IP only when a trusted client IP is known (never lump users together)."""
    limiter = request.app.state.deps.login_limiter
    if limiter is None:
        return
    idents = [f"login-email:{hashlib.sha256(email.encode()).hexdigest()[:16]}"]
    ip = client_ip(request, settings.trust_proxy, fallback_to_socket=not settings.trust_proxy)
    if ip:
        idents.append(f"login-ip:{ip}")
    try:
        for ident in idents:
            allowed, retry_after = await limiter.check(ident)
            if not allowed:
                raise HTTPException(429, "Too many login attempts, please wait a moment",
                                    headers={"Retry-After": str(retry_after)})
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001  Redis trouble must not lock everyone out
        log.warning("login throttle unavailable", exc_info=True)


async def _roles_by_name(db: AsyncSession, names: list[RoleName]) -> list[Role]:
    wanted = sorted({n.value for n in names})
    rows = (await db.execute(select(Role).where(Role.name.in_(wanted)))).scalars().all()
    if len(rows) != len(wanted):
        raise HTTPException(500, "Roles are not seeded; run `python -m scripts.init_db`")
    return list(rows)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    await _throttle_login(request, email)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    password_ok = verify_password(body.password, user.hashed_password if user else DUMMY_HASH)

    if not (user and password_ok and user.is_active):
        db.add(AuditLog(action="login_failed", detail={"email": email}, ip=_client_ip(request)))
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    db.add(AuditLog(user_id=user.id, action="login", ip=_client_ip(request)))
    await db.commit()
    return _token_for(user)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser = Depends(get_current_user)):
    return UserOut(id=user.id, email=user.email, full_name=user.full_name, roles=sorted(user.roles))


# ---- Dev-only demo account switcher ---------------------------------------------------------

@router.get("/demo-accounts")
async def demo_accounts():
    if not settings.is_dev:
        raise HTTPException(404, "Not found")
    return DEMO_USERS


@router.post("/demo-login", response_model=TokenResponse)
async def demo_login(body: DemoLoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Passwordless login for seeded demo users. 404s outside APP_ENV=development."""
    email = body.email.strip().lower()
    if not settings.is_dev or email not in DEMO_EMAILS:
        raise HTTPException(404, "Not found")
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        raise HTTPException(404, "Demo user not seeded; run `python -m scripts.seed_users`")
    db.add(AuditLog(user_id=user.id, action="demo_login", ip=_client_ip(request)))
    await db.commit()
    return _token_for(user)


# ---- Admin user management ------------------------------------------------------------------

@router.get("/users", response_model=list[UserOut])
async def list_users(
    _: CurrentUser = Depends(require_roles(RoleName.ADMIN)), db: AsyncSession = Depends(get_db)
):
    users = (await db.execute(select(User).order_by(User.email))).scalars().all()
    return [_user_out(u) for u in users]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: CreateUserRequest,
    request: Request,
    admin: CurrentUser = Depends(require_roles(RoleName.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    user = User(
        email=body.email.lower(),
        full_name=body.full_name,
        hashed_password=hash_password(body.password),
        roles=await _roles_by_name(db, body.roles),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    db.add(AuditLog(
        user_id=admin.id, action="user_created", resource_type="user", resource_id=str(user.id),
        detail={"email": user.email, "roles": [r.value for r in body.roles]}, ip=_client_ip(request),
    ))
    await db.commit()
    return _user_out(user)


@router.put("/users/{user_id}/roles", response_model=UserOut)
async def set_user_roles(
    user_id: uuid.UUID,
    body: SetRolesRequest,
    request: Request,
    admin: CurrentUser = Depends(require_roles(RoleName.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.id == admin.id and RoleName.ADMIN not in body.roles:
        raise HTTPException(400, "You cannot remove your own admin role")
    before = sorted(r.name for r in user.roles)
    user.roles = await _roles_by_name(db, body.roles)
    db.add(AuditLog(
        user_id=admin.id, action="roles_changed", resource_type="user", resource_id=str(user.id),
        detail={"before": before, "after": sorted(r.value for r in body.roles)}, ip=_client_ip(request),
    ))
    await db.commit()
    return _user_out(user)
