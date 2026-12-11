"""Create a user. In production there are no demo accounts, so this creates the first admin.

    python -m scripts.create_user --email you@company.com --name "Your Name" --roles admin
    ./dc.sh exec api python -m scripts.create_user --email ... --name ... --roles hr,employee   (on the server)
    add --reset-password to change the password of an existing user

The password is typed at a prompt (not echoed), so it never lands in shell history or logs.
Roles: admin, hr, engineering, employee (comma separated).
"""
import argparse
import asyncio
import getpass
import re
import sys

from sqlalchemy import select

from app.core.roles import ALL_ROLES
from app.core.security import hash_password
from app.db.models import AuditLog, Role, User
from app.db.session import SessionLocal, engine

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def check_email(email: str) -> str | None:
    return None if EMAIL_RE.match(email) else "that does not look like an email address"


def check_password(password: str) -> str | None:
    if len(password) < 12:
        return "use at least 12 characters"
    if len(password.encode("utf-8")) > 72:
        return "at most 72 bytes (a bcrypt limit)"
    if password.lower() == password or password.upper() == password or not any(c.isdigit() for c in password):
        return "mix upper and lower case letters and include a digit"
    return None


def ask_password() -> str:
    for _ in range(3):
        p1 = getpass.getpass("Password: ")
        problem = check_password(p1)
        if problem:
            print(f"  {problem}")
            continue
        if getpass.getpass("Repeat password: ") != p1:
            print("  the two entries differ")
            continue
        return p1
    sys.exit("too many attempts")


async def main(args) -> int:
    email = args.email.strip().lower()
    if (problem := check_email(email)):
        print(f"error: {problem}")
        return 1
    roles = sorted({r.strip() for r in args.roles.split(",") if r.strip()})
    unknown = [r for r in roles if r not in ALL_ROLES]
    if not roles or unknown:
        print(f"error: roles must be a comma-separated subset of {', '.join(ALL_ROLES)} (got: {args.roles})")
        return 1

    async with SessionLocal() as db:
        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing and not args.reset_password:
            print(f"error: {email} already exists (use --reset-password to change the password)")
            return 1
        password = ask_password()
        if existing:
            existing.hashed_password = hash_password(password)
            db.add(AuditLog(action="password_reset_cli", resource_type="user", resource_id=str(existing.id),
                            detail={"email": email}))
            await db.commit()
            print(f"password updated for {email}")
            return 0
        found = {r.name: r for r in (await db.execute(select(Role))).scalars().all()}
        if not found:
            print("error: no roles in the database: run the migrations first (alembic upgrade head)")
            return 1
        user = User(email=email, full_name=args.name.strip() or email, hashed_password=hash_password(password),
                    roles=[found[r] for r in roles])
        db.add(user)
        await db.flush()
        db.add(AuditLog(action="user_created_cli", resource_type="user", resource_id=str(user.id),
                        detail={"email": email, "roles": roles}))
        await db.commit()
        print(f"created {email} with roles: {', '.join(roles)}")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--name", default="")
    ap.add_argument("--roles", default="admin")
    ap.add_argument("--reset-password", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args())))
