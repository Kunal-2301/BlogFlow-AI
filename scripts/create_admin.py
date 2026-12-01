#!/usr/bin/env python
"""Create or promote an admin user:  cd backend && uv run python ../scripts/create_admin.py you@example.com 'StrongPassw0rd'"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import select  # noqa: E402

from app.database.session import session_factory  # noqa: E402
from app.models import User, UserPreferences  # noqa: E402
from app.security.passwords import hash_password, validate_password_strength  # noqa: E402


async def main(email: str, password: str) -> None:
    validate_password_strength(password)
    async with session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
        if u:
            u.role, u.password_hash = "admin", hash_password(password)
        else:
            u = User(email=email.lower(), password_hash=hash_password(password), role="admin", display_name="Admin")
            db.add(u)
            await db.flush()
            db.add(UserPreferences(user_id=u.id))
        await db.commit()
    print(f"admin ready: {email}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2]))
