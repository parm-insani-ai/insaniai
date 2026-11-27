"""Operator authentication. There is no public signup (ADR 005).

`/bootstrap` creates the first organization and admin and only works while
the system has no users. After that, admins create users via /v1/users.
"""


import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.core.db import get_db
from insani_api.core.security import (
    Principal,
    create_access_token,
    current_principal,
    hash_password,
    hash_token,
    new_refresh_token,
    require_admin,
    verify_password,
)
from insani_api.models import AuditLog, Organization, RefreshToken, User, UserRole
from insani_api.schemas.api import (
    BootstrapRequest,
    LoginRequest,
    RefreshRequest,
    TokenResponse,
    UserCreate,
    UserOut,
)
from insani_api.services import ingest_service

limiter = Limiter(key_func=get_remote_address, enabled=settings.rate_limit_enabled)
router = APIRouter(prefix="/v1", tags=["Auth"])

# A valid hash to verify against when the email is unknown, so login timing
# does not reveal which emails exist.
_DUMMY_HASH = hash_password("not-a-real-password")


async def _issue_tokens(db: AsyncSession, user: User, request: Request) -> TokenResponse:
    raw, digest = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=digest,
            device_info=request.headers.get("user-agent", "")[:255],
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return TokenResponse(
        access_token=create_access_token(user),
        refresh_token=raw,
        user=UserOut.model_validate(user),
    )


@router.get("/auth/status")
async def auth_status(db: AsyncSession = Depends(get_db)) -> dict[str, bool]:
    """Tells the login screen whether first-time setup is still open."""
    any_user = (await db.execute(select(User.id).limit(1))).scalar_one_or_none()
    return {"needs_bootstrap": any_user is None}


@router.post("/auth/bootstrap", response_model=TokenResponse, status_code=201)
@limiter.limit("5/minute")
async def bootstrap(request: Request, body: BootstrapRequest, db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(func.count(User.id)))).scalar_one() > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "System is already bootstrapped")
    slug = re.sub(r"[^a-z0-9]+", "-", body.organization_name.lower()).strip("-") or "org"
    org = Organization(name=body.organization_name, slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        organization_id=org.id,
        email=body.email.lower(),
        name=body.name,
        role=UserRole.ADMIN.value,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.flush()
    await ingest_service.ensure_categories(db)
    db.add(
        AuditLog(
            organization_id=org.id,
            actor_user_id=user.id,
            action="system.bootstrapped",
            entity_type="organization",
            entity_id=org.id,
        )
    )
    return await _issue_tokens(db, user, request)


@router.post("/auth/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = (
        await db.execute(select(User).where(User.email == body.email.lower()))
    ).scalar_one_or_none()
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    return await _issue_tokens(db, user, request)


@router.post("/auth/refresh", response_model=TokenResponse)
@limiter.limit("30/minute")
async def refresh(request: Request, body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    token = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(body.refresh_token))
        )
    ).scalar_one_or_none()
    if not token or token.is_revoked or token.expires_at < datetime.now(timezone.utc):
        raise invalid
    user = (await db.execute(select(User).where(User.id == token.user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise invalid
    token.is_revoked = True  # rotation: each refresh token is single use
    return await _issue_tokens(db, user, request)


@router.post("/auth/logout", status_code=204)
async def logout(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    token = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(body.refresh_token))
        )
    ).scalar_one_or_none()
    if token:
        token.is_revoked = True


@router.get("/auth/me", response_model=UserOut)
async def me(principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(User).where(User.id == principal.user_id))).scalar_one()


@router.get("/users", response_model=list[UserOut], tags=["Users"])
async def list_users(principal: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rows = await db.execute(
        select(User).where(User.organization_id == principal.organization_id).order_by(User.created_at)
    )
    return rows.scalars().all()


@router.post("/users", response_model=UserOut, status_code=201, tags=["Users"])
async def create_user(
    body: UserCreate,
    principal: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    exists = (
        await db.execute(select(User.id).where(User.email == body.email.lower()))
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already in use")
    user = User(
        organization_id=principal.organization_id,
        email=body.email.lower(),
        name=body.name,
        role=body.role,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.flush()
    db.add(
        AuditLog(
            organization_id=principal.organization_id,
            actor_user_id=principal.user_id,
            action="user.created",
            entity_type="user",
            entity_id=user.id,
            after_json={"role": body.role},
        )
    )
    return user
