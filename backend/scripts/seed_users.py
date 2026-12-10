"""Seed demo users (development only).   python -m scripts.seed_users"""
import asyncio
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.demo import DEMO_USERS
from app.core.security import hash_password
from app.db.models import Role, User
from app.db.session import SessionLocal, engine


async def main() -> None:
    if not settings.is_dev:
        sys.exit("Refusing to seed demo users when APP_ENV != development")
    if len(settings.demo_password) < 8:
        sys.exit("Set DEMO_PASSWORD (>= 8 chars) in .env first")

    async with SessionLocal() as db:
        roles = {r.name: r for r in (await db.execute(select(Role))).scalars().all()}
        if not roles:
            sys.exit("No roles found; run `python -m scripts.init_db` first")
        for u in DEMO_USERS:
            existing = (await db.execute(select(User).where(User.email == u["email"]))).scalar_one_or_none()
            if existing:
                print("exists:", u["email"])
                continue
            db.add(User(
                email=u["email"], full_name=u["full_name"],
                hashed_password=hash_password(settings.demo_password),
                roles=[roles[r] for r in u["roles"]],
            ))
            print("created:", u["email"], u["roles"])
        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
