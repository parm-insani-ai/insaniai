"""Password hashing, access tokens, refresh tokens, and RBAC dependencies."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.core.db import get_db
from insani_api.models import User, UserRole

_hasher = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "org": str(user.organization_id),
        "role": user.role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(seconds=settings.access_token_ttl_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def new_refresh_token() -> tuple[str, str]:
    """Returns (raw token for the client, sha256 hash for the database)."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str


async def current_principal(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> Principal:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            creds.credentials, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
        if payload.get("type") != "access":
            raise unauthorized
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized

    # The role and active flag are read from the database on every request so
    # that deactivation and role changes take effect immediately.
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise unauthorized
    return Principal(user.id, user.organization_id, user.role)


# Roles allowed to change data. `read_only` can only use GET endpoints.
WRITE_ROLES = {
    UserRole.ADMIN.value,
    UserRole.OPERATOR.value,
    UserRole.BUSINESS_DEV.value,
    UserRole.PROCUREMENT.value,
}
# Roles allowed to approve consequential external actions.
APPROVER_ROLES = {UserRole.ADMIN.value, UserRole.OPERATOR.value}
ADMIN_ROLES = {UserRole.ADMIN.value}


def require_roles(allowed: set[str]):
    async def _dep(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return principal

    return _dep


require_writer = require_roles(WRITE_ROLES)
require_approver = require_roles(APPROVER_ROLES)
require_admin = require_roles(ADMIN_ROLES)
