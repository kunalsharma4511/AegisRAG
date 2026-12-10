"""Ensure the four roles exist (idempotent). Schema comes from Alembic: `alembic upgrade head`.
   python -m scripts.init_db"""
import asyncio

from sqlalchemy import select

from app.core.roles import ALL_ROLES
from app.db.models import Role
from app.db.session import SessionLocal, engine


async def main() -> None:
    async with SessionLocal() as db:
        existing = set((await db.execute(select(Role.name))).scalars().all())
        db.add_all(Role(name=n) for n in ALL_ROLES if n not in existing)
        await db.commit()
    await engine.dispose()
    print("Roles ready:", ", ".join(ALL_ROLES))


if __name__ == "__main__":
    asyncio.run(main())
