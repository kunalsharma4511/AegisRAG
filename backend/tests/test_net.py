from types import SimpleNamespace

from app.core.net import client_ip


def req(xff=None, host="172.18.0.5"):
    headers = {"x-forwarded-for": xff} if xff else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host))


def test_untrusted_proxy_ignores_a_forged_header():
    assert client_ip(req("6.6.6.6"), trust_proxy=False) == "172.18.0.5"


def test_trusted_proxy_uses_first_forwarded_hop():
    assert client_ip(req("203.0.113.9, 10.0.0.2"), trust_proxy=True) == "203.0.113.9"


def test_trusted_proxy_without_header_falls_back_or_returns_none_for_rate_limiting():
    assert client_ip(req(), trust_proxy=True) == "172.18.0.5"
    assert client_ip(req(), trust_proxy=True, fallback_to_socket=False) is None


def test_no_client_at_all():
    assert client_ip(SimpleNamespace(headers={}, client=None), trust_proxy=False) is None
