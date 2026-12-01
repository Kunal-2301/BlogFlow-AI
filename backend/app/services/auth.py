from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, Unauthorized
from app.database.base import new_id, utcnow
from app.models import User, UserPreferences, UserSession
from app.security.passwords import hash_password, validate_password_strength, verify_password
from app.security.tokens import create_access_token, hash_refresh_token, new_refresh_token


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def register(db: AsyncSession, email: str, password: str, display_name: str) -> User:
    validate_password_strength(password)
    email = email.lower()
    if (await db.execute(select(User.id).where(User.email == email))).first():
        raise Conflict("Email already registered", code="email_taken")
    # Self-registration always yields role=user. Admins are created via scripts/create_admin.py.
    user = User(email=email, password_hash=hash_password(password), display_name=display_name, role="user")
    db.add(user)
    await db.flush()
    db.add(UserPreferences(user_id=user.id))
    await db.flush()
    return user


async def _issue(db: AsyncSession, user: User, family_id: str | None = None) -> tuple[str, str]:
    raw, hashed = new_refresh_token()
    db.add(UserSession(user_id=user.id, family_id=family_id or new_id(), token_hash=hashed,
                       expires_at=utcnow() + timedelta(days=get_settings().refresh_token_days)))
    await db.flush()
    return create_access_token(user.id, user.role), raw


async def login(db: AsyncSession, email: str, password: str) -> tuple[User, str, str]:
    user = (await db.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
    # Always run a verification to keep timing roughly constant for unknown emails.
    ok = verify_password(password, user.password_hash if user else hash_password("x" * 12))
    if not user or not ok or not user.is_active:
        raise Unauthorized("Invalid email or password", )
    access, refresh = await _issue(db, user)
    return user, access, refresh


async def refresh(db: AsyncSession, raw_token: str) -> tuple[User, str, str]:
    row = (await db.execute(select(UserSession).where(UserSession.token_hash == hash_refresh_token(raw_token))
                            )).scalar_one_or_none()
    if not row or row.revoked_at:
        raise Unauthorized("Invalid refresh token")
    if row.used_at:  # reuse of a rotated token => theft suspected: revoke whole family
        await db.execute(update(UserSession).where(UserSession.family_id == row.family_id)
                         .values(revoked_at=utcnow()))
        await db.commit()
        raise Unauthorized("Refresh token reuse detected; please log in again", )
    if _aware(row.expires_at) < utcnow():
        raise Unauthorized("Refresh token expired")
    user = await db.get(User, row.user_id)
    if not user or not user.is_active:
        raise Unauthorized("User disabled")
    row.used_at = utcnow()
    access, new_raw = await _issue(db, user, row.family_id)
    return user, access, new_raw


async def logout(db: AsyncSession, raw_token: str) -> None:
    row = (await db.execute(select(UserSession).where(UserSession.token_hash == hash_refresh_token(raw_token))
                            )).scalar_one_or_none()
    if row:
        await db.execute(update(UserSession).where(UserSession.family_id == row.family_id)
                         .values(revoked_at=utcnow()))


__all__ = ["register", "login", "refresh", "logout", "AppError"]
