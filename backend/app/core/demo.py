"""Dev-only demo accounts (seeded by scripts/seed_users.py)."""

DEMO_USERS = [
    {"email": "admin@example.com", "full_name": "Alice Admin", "roles": ["admin"]},
    {"email": "hr@example.com", "full_name": "Hannah HR", "roles": ["hr"]},
    {"email": "eng@example.com", "full_name": "Evan Engineer", "roles": ["engineering"]},
    {"email": "employee@example.com", "full_name": "Emma Employee", "roles": ["employee"]},
]
DEMO_EMAILS = {u["email"] for u in DEMO_USERS}
