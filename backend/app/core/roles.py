from enum import StrEnum
from typing import Iterable


class RoleName(StrEnum):
    ADMIN = "admin"
    HR = "hr"
    ENGINEERING = "engineering"
    EMPLOYEE = "employee"


ALL_ROLES: tuple[str, ...] = tuple(r.value for r in RoleName)


def valid_roles(roles: Iterable[str]) -> list[str]:
    """Drop anything that is not a known role; sorted + de-duplicated."""
    return sorted({r for r in roles if r in ALL_ROLES})


def normalize_allowed_roles(roles: Iterable[str]) -> list[str]:
    """Roles stored on a document/Qdrant point.

    Admin is always appended so the retrieval filter can stay uniform
    (a `must` MatchAny on the caller's roles, never bypassed) while admins
    still see everything. Unknown roles raise instead of being silently dropped.
    """
    roles = list(roles)
    unknown = [r for r in roles if r not in ALL_ROLES]
    if unknown:
        raise ValueError(f"Unknown roles: {unknown}")
    return sorted({*roles, RoleName.ADMIN.value})
