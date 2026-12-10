"""A streaming chat must not pin a database connection: authentication closes the session."""
import uuid
from types import SimpleNamespace

from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import get_current_user
from app.core.security import create_access_token


class FakeSession:
    def __init__(self, user):
        self.user = user
        self.closed = False

    async def get(self, model, key):
        return self.user

    async def close(self):
        self.closed = True


async def test_authentication_releases_the_database_connection():
    uid = uuid.uuid4()
    user = SimpleNamespace(id=uid, email="a@example.com", full_name="A", is_active=True,
                           roles=[SimpleNamespace(name="employee")])
    session = FakeSession(user)
    token, _ = create_access_token(str(uid))
    current = await get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), session)
    assert session.closed is True
    assert current.roles == frozenset({"employee"}) and current.email == "a@example.com"
