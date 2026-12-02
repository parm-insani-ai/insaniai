"""Operator authentication. There is no public signup (ADR 005).

`/bootstrap` creates the first organization and admin and only works while
the system has no users. After that, admins create users via /v1/users.
"""


import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import func, select, update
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
    UserUpdate,
    PasswordChange,
    PasswordReset,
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
    now = datetime.now(timezone.utc)
    if user and user.locked_until and user.locked_until > now:
        # Same answer as a wrong password, so a locked account is not revealed to a guesser.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if not user or not ok or not user.is_active:
        if user and user.is_active:
            user.failed_logins += 1
            if user.failed_logins >= settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
                user.failed_logins = 0
                db.add(AuditLog(organization_id=user.organization_id, action="user.locked", entity_type="user",
                                entity_id=user.id, note=f"{settings.login_max_failures} wrong passwords in a row"))
            await db.commit()  # the count must survive the 401 below
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    user.failed_logins, user.locked_until = 0, None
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


@router.patch("/users/{user_id}", response_model=UserOut, tags=["Users"])
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    principal: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if user_id == principal.user_id:
        # Prevents an organization from locking itself out.
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot change your own role or status")
    user = (
        await db.execute(
            select(User).where(User.id == user_id, User.organization_id == principal.organization_id)
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    before = {k: getattr(user, k) for k in changes}
    for k, v in changes.items():
        setattr(user, k, v)
    if changes.get("is_active") is False:
        await db.execute(
            update(RefreshToken).where(RefreshToken.user_id == user.id).values(is_revoked=True)
        )
    db.add(
        AuditLog(
            organization_id=principal.organization_id,
            actor_user_id=principal.user_id,
            action="user.updated",
            entity_type="user",
            entity_id=user.id,
            before_json=before,
            after_json=changes,
        )
    )
    await db.flush()
    await db.refresh(user)
    return user


async def _revoke_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id).values(is_revoked=True))


@router.post("/auth/change-password", status_code=204)
@limiter.limit("10/minute")
async def change_password(
    request: Request, body: PasswordChange, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    """Change your own password. Signs out every other session."""
    user = (await db.execute(select(User).where(User.id == principal.user_id))).scalar_one()
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is wrong")
    user.password_hash = hash_password(body.new_password)
    await _revoke_sessions(db, user.id)
    db.add(AuditLog(organization_id=principal.organization_id, actor_user_id=user.id, action="user.password_changed",
                    entity_type="user", entity_id=user.id))


@router.post("/users/{user_id}/reset-password", status_code=204, tags=["Users"])
async def reset_password(
    user_id: uuid.UUID, body: PasswordReset, principal: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    """An admin sets a new password for someone else, unlocks them and signs them out everywhere."""
    user = (
        await db.execute(select(User).where(User.id == user_id, User.organization_id == principal.organization_id))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    user.password_hash = hash_password(body.new_password)
    user.failed_logins, user.locked_until = 0, None
    await _revoke_sessions(db, user.id)
    db.add(AuditLog(organization_id=principal.organization_id, actor_user_id=principal.user_id, action="user.password_reset",
                    entity_type="user", entity_id=user.id))
